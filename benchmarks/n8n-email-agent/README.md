# n8n email-agent benchmark

A real agent workflow run through flux-os against live providers, many times, and graded automatically.

An n8n **AI Agent** gets three tools: `get_meeting_notes`, `lookup_team` and `send_email`. Every model
call goes through flux-os (`flux-auto`, `flux-cheap` or `flux-fast`). Every email lands in a local
[Mailpit](https://github.com/axllent/mailpit) inbox, so nothing leaves your machine. The grader checks
who was emailed, that nobody was emailed twice, and that each email has the right due dates.

- **easy**: four people and plain action items.
- **hard**: six people with traps. Two people are called Priya. One action item is reassigned at the end of
  the meeting. One person is not on the team. One due date has to be worked out ("three business days
  before the pilot start").

Expected result for **hard**: emails to Priya Nataraj (2026-12-03), Meera (2026-12-05) and Lukas (2026-12-07),
and to nobody else.

## Run it

Needs Docker, Python 3.10+ with flux-os installed (`pip install -e ../..` from this folder), and provider
keys in the repo's `.env` (gitignored), for example `ANTHROPIC_API_KEY=...`.

```bash
docker compose up -d          # n8n on localhost:5678, Mailpit on localhost:8025
python bench.py               # provider sets "all" and "no-anthropic", 2 tasks x 3 modes x 10 reps
REPS=2 python bench.py all    # a quick run
python summarize.py           # results.jsonl -> markdown table
```

`bench.py` starts flux-os itself on port 8000. It reads keys only from `.env` and passes them only to that
process. n8n reaches flux-os with a random local key, written to `.flux_local_key` (gitignored). The full run
is 120 agent runs and cost under $1 on 2026-11-29.

## Results

[`results/2026-11-29-before-after.md`](results/2026-11-29-before-after.md) compares flux-os before and after
the agent-workflow fixes in 0.3.0. Out of 120 runs, correct results went from 82 to 101 and reroutes from 66
to 0. On the hard task, auto and fast went from 1-7/10 to 10/10.

Caveat: on the hard task, `flux-cheap` fell to 0-1/10. Cheap mode picks the cheapest tool-capable model
(`gpt-6-luna`), which falls for the duplicate-name trap. Use `auto` for agents that send or change things.
