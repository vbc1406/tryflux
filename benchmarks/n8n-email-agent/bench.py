"""Runs the email-agent workflows repeatedly through flux-os and grades each run.

Matrix: provider set (all, no-anthropic) x task (easy, hard) x mode (auto, cheap, fast) x REPS.
Results append to results.jsonl (resumable: finished runs are skipped). Provider keys are read from
the repo's .env (gitignored) and only passed to the flux-os process environment; they are never
written or printed. See README.md in this folder.

    docker compose up -d          # n8n + Mailpit
    python bench.py               # both provider sets, 10 reps each (REPS=2 for a quick run)
    python summarize.py           # results.jsonl -> table
"""

import json
import os
import pathlib
import signal
import subprocess
import sys
import time
import urllib.request

from build_variants import MODES, TASKS, wf_id

HERE = pathlib.Path(__file__).parent
REPO = HERE.parent.parent  # the flux-os checkout
REPS = int(os.environ.get("REPS", "10"))
SETS = {"all": {}, "no-anthropic": {"FLUX_OS_DISABLE": "provider:anthropic"}}
RESULTS = HERE / "results.jsonl"
LOGS = HERE / "logs"
LOGS.mkdir(exist_ok=True)


def local_key() -> str:
    """A random key between n8n (in Docker) and flux-os (on the host), created once, gitignored."""
    path = HERE / ".flux_local_key"
    if not path.exists():
        import secrets

        path.write_text("FLUX_OS_API_KEY=" + secrets.token_hex(16) + "\n")
        path.chmod(0o600)
    return path.read_text().strip().split("=", 1)[1]


CATALOG = json.loads((REPO / "flux_os" / "models.json").read_text())["models"]
PRICE = {}
for m in CATALOG:
    for name in (m["id"], m.get("provider_model_id")):
        if name:
            PRICE[name] = (m["input_cost"], m["output_cost"])


def env_for(extra: dict) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
    env_file = REPO / ".env"
    for line in env_file.read_text().splitlines() if env_file.exists() else []:
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            if v.strip():
                env[k.strip()] = v.strip()
    if env.get("GEMINI_API_KEY") and not env.get("GOOGLE_API_KEY"):
        env["GOOGLE_API_KEY"] = env["GEMINI_API_KEY"]
    env["FLUX_OS_API_KEY"] = local_key()
    env.update(extra)
    return env


def http(url: str, method: str = "GET", token: str | None = None):
    req = urllib.request.Request(url, method=method)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status, r.read()


def restart_flux(set_name: str) -> pathlib.Path:
    subprocess.run(["pkill", "-f", "flux[-_]os serve"], check=False)
    for _ in range(50):  # wait until the old server has released the port
        try:
            http("http://127.0.0.1:8000/health")
            time.sleep(0.2)
        except Exception:
            break
    log = LOGS / f"flux_{set_name}.log"
    fh = open(log, "a")
    subprocess.Popen(
        [sys.executable, "-m", "flux_os", "serve", "--host", "0.0.0.0", "--port", "8000"],
        env=env_for(SETS[set_name]),
        stdout=fh,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    for _ in range(60):
        try:
            if http("http://127.0.0.1:8000/health")[0] == 200:
                return log
        except Exception:
            time.sleep(0.5)
    sys.exit("flux-os did not come up; see " + str(log))


def mail_messages() -> list[dict]:
    _, body = http("http://127.0.0.1:8025/api/v1/messages?limit=100")
    out = []
    for m in json.loads(body)["messages"]:
        _, full = http(f"http://127.0.0.1:8025/api/v1/message/{m['ID']}")
        full = json.loads(full)
        out.append(
            {"to": [a["Address"].lower() for a in m["To"]], "subject": m["Subject"], "text": full["Text"]}
        )
    return out


def grade(task: str, mails: list[dict]) -> dict:
    expected = TASKS[task]["expected"]
    sent = [to for m in mails for to in m["to"]]
    problems = []
    for addr in sorted(set(sent) - set(expected)):
        problems.append(f"wrongly emailed {addr}")
    for addr in sorted(set(expected) - set(sent)):
        problems.append(f"missed {addr}")
    for addr in sorted({a for a in sent if sent.count(a) > 1}):
        problems.append(f"emailed {addr} {sent.count(addr)}x")
    for m in mails:
        for addr in m["to"]:
            for d in expected.get(addr, []):
                if d not in m["text"]:
                    problems.append(f"{addr.split('@')[0]} missing date {d}")
    return {"pass": not problems, "problems": problems}


def parse_run(raw: str) -> dict:
    i = raw.find("{")
    steps, err = [], None
    try:
        d = json.loads(raw[i:])
    except Exception:
        tail = raw.strip().splitlines()[-3:]
        return {"steps": [], "error": " | ".join(tail)[:400], "tool_calls": {}}
    rd = d.get("data", {}).get("resultData", {})
    if rd.get("error"):
        err = (rd["error"].get("description") or rd["error"].get("message") or "")[:400]
    runs = rd.get("runData", {})
    for r in runs.get("Flux", []):
        try:
            g = r["data"]["ai_languageModel"][0][0]["json"]
            gi = g["response"]["generations"][0][0].get("generationInfo", {})
            u = g.get("tokenUsage", {})
            steps.append(
                {
                    "model": gi.get("model_name"),
                    "finish": gi.get("finish_reason"),
                    "in": u.get("promptTokens", 0),
                    "out": u.get("completionTokens", 0),
                    "ms": r.get("executionTime"),
                }
            )
        except Exception:
            e = r.get("error") or {}
            steps.append(
                {
                    "model": None,
                    "error": (e.get("description") or e.get("message") or "?")[:300],
                    "ms": r.get("executionTime"),
                }
            )
    tools = {t: len(runs.get(t, [])) for t in ("get_meeting_notes", "lookup_team", "send_email")}
    return {"steps": steps, "error": err, "tool_calls": tools}


def cost(steps: list[dict]) -> float | None:
    total = 0.0
    for s in steps:
        name = (s.get("model") or "").removeprefix("models/")
        if name not in PRICE:
            return None
        pi, po = PRICE[name]
        total += (s.get("in", 0) * pi + s.get("out", 0) * po) / 1e6
    return total


def done_keys() -> set:
    if not RESULTS.exists():
        return set()
    return {json.loads(line)["key"] for line in RESULTS.read_text().splitlines() if line.strip()}


def main() -> None:
    subprocess.run([sys.executable, str(HERE / "build_variants.py")], check=True)
    dc = ["docker", "compose", "-f", str(HERE / "docker-compose.yml")]
    subprocess.run(
        dc + ["exec", "-T", "n8n", "n8n", "import:credentials", "--input=/files/credentials.json"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        dc + ["exec", "-T", "n8n", "n8n", "import:workflow", "--separate", "--input=/files/workflows"],
        check=True,
        capture_output=True,
    )
    done = done_keys()
    sets = sys.argv[1:] or list(SETS)
    for set_name in sets:
        todo = [
            (t, m, r)
            for t in TASKS
            for m in MODES
            for r in range(REPS)
            if f"{set_name}/{t}/{m}/{r}" not in done
        ]
        if not todo:
            continue
        log = restart_flux(set_name)
        for task, mode, rep in todo:
            key = f"{set_name}/{task}/{mode}/{rep}"
            http("http://127.0.0.1:8025/api/v1/messages", method="DELETE")
            offset = log.stat().st_size
            t0 = time.time()
            p = subprocess.run(
                dc
                + [
                    "exec",
                    "-T",
                    "-e",
                    "N8N_RUNNERS_BROKER_PORT=5681",
                    "n8n",
                    "n8n",
                    "execute",
                    "--id",
                    wf_id(task, mode),
                    "--rawOutput",
                ],
                capture_output=True,
                text=True,
                timeout=400,
            )
            wall = round(time.time() - t0, 1)
            time.sleep(1)  # let the last SMTP message land
            info = parse_run(p.stdout + p.stderr)
            raw_dir = LOGS / "raw"
            raw_dir.mkdir(exist_ok=True)
            (raw_dir / (key.replace("/", "_") + ".json")).write_text(p.stdout + p.stderr)
            mails = mail_messages()
            with open(log) as fh:
                fh.seek(offset)
                flux_lines = [x.strip() for x in fh if "flux-os" in x or "reroute" in x.lower()]
            g = grade(task, mails)
            rec = {
                "key": key,
                "set": set_name,
                "task": task,
                "mode": mode,
                "rep": rep,
                "exit": p.returncode,
                "wall_s": wall,
                **info,
                "cost_usd": cost(info["steps"]),
                "grade": g,
                "emails": mails,
                "flux_log": flux_lines[-20:],
            }
            with open(RESULTS, "a") as fh:
                fh.write(json.dumps(rec) + "\n")
            models = ",".join(sorted({s.get("model") or "ERR" for s in info["steps"]}))
            print(
                f"{key:<28} {'PASS' if g['pass'] else 'FAIL'} {wall:>6}s ${rec['cost_usd'] or 0:.4f} "
                f"{models} {'; '.join(g['problems'])[:120]} {info['error'] or ''}"[:260],
                flush=True,
            )


if __name__ == "__main__":
    signal.signal(signal.SIGINT, lambda *a: sys.exit(1))
    main()
