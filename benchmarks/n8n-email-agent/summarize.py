"""Summarise results.jsonl into a markdown table (one row per provider set / task / mode).

python summarize.py                      # results.jsonl
python summarize.py before.jsonl after.jsonl   # side by side
"""

import collections
import json
import sys


def load(path: str) -> dict:
    groups = collections.defaultdict(list)
    for line in open(path):
        if line.strip():
            r = json.loads(line)
            groups[(r["set"], r["task"], r["mode"])].append(r)
    return groups


def stats(runs: list[dict]) -> dict:
    costs = [r["cost_usd"] for r in runs if r.get("cost_usd") is not None]
    models = collections.Counter(s.get("model") or "error" for r in runs for s in r["steps"])
    return {
        "pass": sum(r["grade"]["pass"] for r in runs),
        "n": len(runs),
        "cost": sum(costs) / max(len(costs), 1),
        "secs": sum(r["wall_s"] for r in runs) / len(runs),
        "reroutes": sum(any("reroute" in x for x in r.get("flux_log", [])) for r in runs),
        "models": ", ".join(m for m, _ in models.most_common(2)),
    }


def main() -> None:
    paths = sys.argv[1:] or ["results.jsonl"]
    data = [load(p) for p in paths]
    keys = sorted(set().union(*data))
    if len(data) == 1:
        print("| set / task / mode | correct | $ per run | s per run | runs with a reroute | models |")
        print("|---|---|---|---|---|---|")
        for k in keys:
            s = stats(data[0][k])
            print(
                f"| {' / '.join(k)} | {s['pass']}/{s['n']} | {s['cost']:.4f} | {s['secs']:.1f} | {s['reroutes']} | {s['models']} |"
            )
    else:
        b, a = data[0], data[1]
        print(
            "| set / task / mode | correct (before → after) | $ per run | s per run | runs with a reroute | models after |"
        )
        print("|---|---|---|---|---|---|")
        for k in keys:
            sb, sa = stats(b[k]), stats(a[k])
            print(
                f"| {' / '.join(k)} | {sb['pass']}/{sb['n']} → {sa['pass']}/{sa['n']} | {sb['cost']:.4f} → {sa['cost']:.4f} "
                f"| {sb['secs']:.1f} → {sa['secs']:.1f} | {sb['reroutes']} → {sa['reroutes']} | {sa['models']} |"
            )
    for i, d in enumerate(data):
        total = sum(r["grade"]["pass"] for runs in d.values() for r in runs)
        n = sum(len(runs) for runs in d.values())
        print(
            f"\n{'before' if len(data) > 1 and i == 0 else 'after' if len(data) > 1 else 'total'}: {total}/{n} correct"
        )


if __name__ == "__main__":
    main()
