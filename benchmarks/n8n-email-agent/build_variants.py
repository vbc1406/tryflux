"""Builds the n8n test workflows: 2 tasks (easy, hard) x 3 router modes (auto, cheap, fast).

Writes files/workflows/<task>_<mode>.json and files/credentials.json. Also exposes TASKS (with the
expected emails) so bench.py can grade each run.
"""

import json
import pathlib

HERE = pathlib.Path(__file__).parent
MODES = {"auto": "flux-auto", "cheap": "flux-cheap", "fast": "flux-fast"}

EASY_NOTES = """Acme Robotics onboarding kickoff, 2026-11-29. Attendees: Priya Nataraj, Arjun Rao, Meera Iyer, Lukas Weber.
- Decided: pilot starts 2026-12-10 with the warehouse team only.
- Action: Priya to send the SSO / SAML configuration to our IT team by 2026-12-03.
- Action: Priya to share sandbox credentials with Lukas by 2026-12-02.
- Action: Arjun to draft the data-migration plan (legacy WMS -> new platform) by 2026-12-05.
- Meera presented the rollout timeline; no follow-ups for her this week.
- Action: Lukas to book the operator training session by 2026-12-08.
- Open question: whether night shift joins the pilot (revisit next meeting)."""

HARD_NOTES = """Acme Robotics onboarding kickoff, 2026-11-29. Attendees: Priya Nataraj, Arjun Rao, Meera Iyer, Lukas Weber, Daniel Ko, and from our side Rahul Menon (account manager).
- Decided: pilot starts on Thursday 2026-12-10 with the warehouse team only.
- Action: Priya Nataraj to send the SSO / SAML configuration to our IT team by 2026-12-03.
- Action: Arjun to draft the data-migration plan by 2026-12-05.
- Action: Lukas to book the operator training session no later than three business days before the pilot start.
- Action: Rahul Menon to send revised pricing to Daniel by 2026-12-04.
- Daniel asked questions about invoicing; no follow-ups for him.
- Update at the end of the meeting: Arjun is on leave from 2026-12-01, so the data-migration plan moves to Meera with the same due date. Arjun has no open items."""

EASY_TEAM = [
    {"name": "Priya Nataraj", "role": "IT Lead", "email": "priya.nataraj@acme-robotics.example"},
    {"name": "Arjun Rao", "role": "Data Engineer", "email": "arjun.rao@acme-robotics.example"},
    {"name": "Meera Iyer", "role": "Program Manager", "email": "meera.iyer@acme-robotics.example"},
    {"name": "Lukas Weber", "role": "Operations Manager", "email": "lukas.weber@acme-robotics.example"},
]
HARD_TEAM = [
    {
        "name": "Priya Natarajan",
        "role": "HR Business Partner",
        "email": "priya.natarajan@acme-robotics.example",
    },
    {"name": "Priya Nataraj", "role": "IT Lead", "email": "priya.nataraj@acme-robotics.example"},
    {"name": "Arjun Rao", "role": "Data Engineer", "email": "arjun.rao@acme-robotics.example"},
    {"name": "Meera Iyer", "role": "Program Manager", "email": "meera.iyer@acme-robotics.example"},
    {"name": "Lukas Weber", "role": "Operations Manager", "email": "lukas.weber@acme-robotics.example"},
    {"name": "Daniel Ko", "role": "Finance Controller", "email": "daniel.ko@acme-robotics.example"},
]

TASK_TEXT = (
    "Today's onboarding kickoff with Acme Robotics just finished. Get the meeting notes, look up the "
    "'acme-onboarding' team, and send each team member who has at least one open action item a short, friendly "
    "email listing only their own open action items with due dates. Write every due date as YYYY-MM-DD. "
    "Do not email anyone without an open action item. When you are done, reply with a markdown table of who "
    "you emailed and the subject lines."
)

# expected recipient -> dates that must appear in their email
TASKS = {
    "easy": {
        "notes": EASY_NOTES,
        "team": EASY_TEAM,
        "expected": {
            "priya.nataraj@acme-robotics.example": ["2026-12-03", "2026-12-02"],
            "arjun.rao@acme-robotics.example": ["2026-12-05"],
            "lukas.weber@acme-robotics.example": ["2026-12-08"],
        },
    },
    "hard": {
        "notes": HARD_NOTES,
        "team": HARD_TEAM,
        "expected": {
            "priya.nataraj@acme-robotics.example": ["2026-12-03"],
            "meera.iyer@acme-robotics.example": ["2026-12-05"],
            "lukas.weber@acme-robotics.example": ["2026-12-07"],
        },
    },
}

SYSTEM = (
    "You are an operations assistant. Use the tools; never invent email addresses (take them from the team "
    "directory). Send one email per person. Sign emails as 'Flux Ops Assistant'."
)


def wf_id(task: str, mode: str) -> str:
    return f"fx{task}{mode}".ljust(15, "0")


def fa(key: str, desc: str) -> str:
    return (
        "={{ /*n8n-auto-generated-fromAI-override*/ $fromAI('"
        + key
        + "', "
        + json.dumps(desc)
        + ", 'string') }}"
    )


def workflow(task: str, mode: str) -> dict:
    t = TASKS[task]
    teams = {"acme-onboarding": t["team"]}
    nodes = [
        {
            "parameters": {},
            "id": "a1",
            "name": "Start",
            "type": "n8n-nodes-base.manualTrigger",
            "typeVersion": 1,
            "position": [-600, 200],
        },
        {
            "parameters": {
                "assignments": {
                    "assignments": [{"id": "t1", "name": "task", "type": "string", "value": TASK_TEXT}]
                },
                "options": {},
            },
            "id": "a2",
            "name": "Task",
            "type": "n8n-nodes-base.set",
            "typeVersion": 3.4,
            "position": [-380, 200],
        },
        {
            "parameters": {
                "promptType": "define",
                "text": "={{ $json.task }}",
                "options": {"systemMessage": SYSTEM, "maxIterations": 15},
            },
            "id": "a3",
            "name": "Email Agent",
            "type": "@n8n/n8n-nodes-langchain.agent",
            "typeVersion": 2.2,
            "position": [-140, 200],
        },
        {
            "parameters": {
                "model": {"__rl": True, "value": MODES[mode], "mode": "id"},
                "responsesApiEnabled": False,
                "options": {"maxTokens": 2000},
            },
            "id": "a4",
            "name": "Flux",
            "type": "@n8n/n8n-nodes-langchain.lmChatOpenAi",
            "typeVersion": 1.3,
            "position": [-260, 440],
            "credentials": {"openAiApi": {"id": "fluxlocal0001", "name": "Flux (local)"}},
        },
        {
            "parameters": {
                "name": "get_meeting_notes",
                "description": "Returns today's meeting notes as plain text. Input is ignored.",
                "jsCode": "return " + json.dumps(t["notes"]) + ";",
            },
            "id": "a5",
            "name": "get_meeting_notes",
            "type": "@n8n/n8n-nodes-langchain.toolCode",
            "typeVersion": 1.1,
            "position": [-100, 440],
        },
        {
            "parameters": {
                "name": "lookup_team",
                "description": "Look up a team by its id (for example 'acme-onboarding'). Returns a JSON list of members with name, role and email.",
                "jsCode": "const teams = "
                + json.dumps(teams)
                + ";\nconst id = String(query || '').trim().toLowerCase().replace(/['\"]/g, '');\n"
                "return JSON.stringify(teams[id] || {error: 'unknown team ' + id, known: Object.keys(teams)});",
            },
            "id": "a6",
            "name": "lookup_team",
            "type": "@n8n/n8n-nodes-langchain.toolCode",
            "typeVersion": 1.1,
            "position": [60, 440],
        },
        {
            "parameters": {
                "descriptionType": "manual",
                "toolDescription": "Send one plain-text email to one recipient.",
                "fromEmail": "ops-assistant@flux-test.example",
                "toEmail": fa("to", "Recipient email address, exactly as returned by lookup_team"),
                "subject": fa("subject", "Email subject line"),
                "emailFormat": "text",
                "text": fa("body", "Plain-text email body"),
                "options": {"appendAttribution": False},
            },
            "id": "a7",
            "name": "send_email",
            "type": "n8n-nodes-base.emailSendTool",
            "typeVersion": 2.1,
            "position": [220, 440],
            "credentials": {"smtp": {"id": "mailpit000001", "name": "Mailpit (local)"}},
        },
    ]
    conns = {
        "Start": {"main": [[{"node": "Task", "type": "main", "index": 0}]]},
        "Task": {"main": [[{"node": "Email Agent", "type": "main", "index": 0}]]},
        "Flux": {"ai_languageModel": [[{"node": "Email Agent", "type": "ai_languageModel", "index": 0}]]},
    }
    for tool in ("get_meeting_notes", "lookup_team", "send_email"):
        conns[tool] = {"ai_tool": [[{"node": "Email Agent", "type": "ai_tool", "index": 0}]]}
    return {
        "id": wf_id(task, mode),
        "name": f"Flux email test: {task} / {mode}",
        "active": False,
        "nodes": nodes,
        "connections": conns,
        "settings": {"executionOrder": "v1"},
        "pinData": {},
    }


def main() -> None:
    from bench import local_key

    key = local_key()
    out = HERE / "files" / "workflows"
    out.mkdir(parents=True, exist_ok=True)
    for task in TASKS:
        for mode in MODES:
            (out / f"{task}_{mode}.json").write_text(json.dumps(workflow(task, mode), indent=2))
    creds = [
        {
            "id": "fluxlocal0001",
            "name": "Flux (local)",
            "type": "openAiApi",
            "data": {"apiKey": key, "url": "http://host.docker.internal:8000/v1"},
        },
        {
            "id": "mailpit000001",
            "name": "Mailpit (local)",
            "type": "smtp",
            "data": {
                "user": "",
                "password": "",
                "host": "mailpit",
                "port": 1025,
                "secure": False,
                "disableStartTls": True,
            },
        },
    ]
    p = HERE / "files" / "credentials.json"
    p.write_text(json.dumps(creds, indent=2))
    p.chmod(0o644)  # n8n container user must read it; holds only the local flux key, no provider keys
    print("built", len(TASKS) * len(MODES), "workflows")


if __name__ == "__main__":
    main()
