"""In-process usage ledger behind the local dashboard.

Every routed request is recorded once: the model that answered (or that the request died on), token
counts, cost at catalog list prices, latency, and every failed attempt along the way. Events live in
memory (bounded). Set ``FLUX_OS_USAGE_FILE`` to also append them to a JSONL file and reload it on start,
so month-to-date spend survives a restart. Nothing else is written to disk.

Costs use the catalog's list prices (USD per 1M tokens). Cached-input discounts, batch pricing and
reasoning-token surcharges are not applied, so treat the numbers as an estimate, not an invoice.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from datetime import datetime, timedelta
from typing import Any

MAX_EVENTS = 50_000
HEALTH_WINDOW = 20  # last N calls per provider shown as its health strip


def _start_of_day(ts: float) -> float:
    d = datetime.fromtimestamp(ts)
    return d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def _start_of_month(ts: float) -> float:
    d = datetime.fromtimestamp(ts)
    return d.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()


class UsageLog:
    def __init__(self, path: str | None = None, max_events: int = MAX_EVENTS) -> None:
        self.path = path if path is not None else (os.environ.get("FLUX_OS_USAGE_FILE") or None)
        self.events: deque[dict[str, Any]] = deque(maxlen=max_events)
        self.lock = threading.Lock()
        self.started = time.time()
        if self.path and os.path.exists(self.path):
            self._load()

    def _load(self) -> None:
        assert self.path
        with open(self.path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict) and isinstance(event.get("ts"), (int, float)):
                    self.events.append(event)

    def record(self, event: dict[str, Any]) -> None:
        event.setdefault("ts", time.time())
        with self.lock:
            self.events.append(event)
            if self.path:
                try:
                    with open(self.path, "a", encoding="utf-8") as fh:
                        fh.write(json.dumps(event, separators=(",", ":")) + "\n")
                except OSError:
                    pass  # the dashboard must never break a request

    # ── read side ────────────────────────────────────────────────────────────
    def summary(self, now: float | None = None, days: int = 14) -> dict[str, Any]:
        now = now or time.time()
        today, month = _start_of_day(now), _start_of_month(now)
        with self.lock:
            events = list(self.events)

        def blank() -> dict[str, Any]:
            return {"spend": 0.0, "requests": 0, "errors": 0, "input_tokens": 0, "output_tokens": 0}

        totals = {"month": blank(), "today": blank()}
        totals["month"]["reroutes"] = totals["today"]["reroutes"] = 0
        providers: dict[str, dict[str, Any]] = {}
        models: dict[str, dict[str, Any]] = {}
        day_keys = [
            (datetime.fromtimestamp(today) - timedelta(days=i)).strftime("%Y-%m-%d")
            for i in range(days - 1, -1, -1)
        ]
        daily: dict[str, dict[str, float]] = {k: {} for k in day_keys}
        health: dict[str, list[dict[str, Any]]] = {}
        failures: list[dict[str, Any]] = []

        for e in events:
            ts = e["ts"]
            for a in e.get("attempts") or []:
                prov = a.get("provider") or "?"
                ok = a.get("status") == 200
                health.setdefault(prov, []).append({"ts": ts, "ok": ok, "status": a.get("status")})
                if not ok:
                    failures.append(
                        {
                            "ts": ts,
                            "model": a.get("model"),
                            "provider": prov,
                            "status": a.get("status"),
                            "error": a.get("error") or "",
                            "recovered": bool(e.get("ok")),
                        }
                    )
            if ts < month:
                continue
            windows = [totals["month"]] + ([totals["today"]] if ts >= today else [])
            cost = float(e.get("cost_usd") or 0)
            for w in windows:
                w["requests"] += 1
                w["spend"] += cost
                w["input_tokens"] += int(e.get("input_tokens") or 0)
                w["output_tokens"] += int(e.get("output_tokens") or 0)
                if not e.get("ok"):
                    w["errors"] += 1
                elif len(e.get("attempts") or []) > 1:
                    w["reroutes"] += 1
            prov, model = e.get("provider"), e.get("model")
            if prov:
                p = providers.setdefault(prov, blank())
                p["requests"] += 1
                p["spend"] += cost
                p["input_tokens"] += int(e.get("input_tokens") or 0)
                p["output_tokens"] += int(e.get("output_tokens") or 0)
                if not e.get("ok"):
                    p["errors"] += 1
            if model:
                m = models.setdefault(model, {**blank(), "provider": prov, "latency_total": 0.0})
                m["requests"] += 1
                m["spend"] += cost
                m["input_tokens"] += int(e.get("input_tokens") or 0)
                m["output_tokens"] += int(e.get("output_tokens") or 0)
                m["latency_total"] += float(e.get("latency_ms") or 0)
                if not e.get("ok"):
                    m["errors"] += 1
            day = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
            if day in daily and prov and cost:
                daily[day][prov] = daily[day].get(prov, 0.0) + cost

        for m in models.values():
            m["avg_latency_ms"] = round(m.pop("latency_total") / m["requests"]) if m["requests"] else 0
        for w in totals.values():
            w["spend"] = round(w["spend"], 6)
        elapsed_days = max((now - month) / 86400, 1 / 24)
        next_month = (datetime.fromtimestamp(month) + timedelta(days=32)).replace(day=1).timestamp()
        month_days = (next_month - month) / 86400
        recent = sorted(events, key=lambda e: e["ts"], reverse=True)[:50]
        return {
            "now": now,
            "since": events[0]["ts"] if events else self.started,
            "persisted": bool(self.path),
            "totals": totals,
            "projected_month_spend": round(totals["month"]["spend"] / elapsed_days * month_days, 4),
            "providers": providers,
            "models": dict(sorted(models.items(), key=lambda kv: -kv[1]["spend"])),
            "daily": [{"day": d, "by_provider": daily[d]} for d in day_keys],
            "health": {p: h[-HEALTH_WINDOW:] for p, h in health.items()},
            "failures": sorted(failures, key=lambda f: f["ts"], reverse=True)[:40],
            "recent": recent,
        }
