"""`bdagent stats`: honest numbers for the write-up (cost, time, how many rows were right first time)."""
from __future__ import annotations

PRICES: dict[str, float] = {
    "places_call": 0.032, "serper_call": 0.001,
    "claude_in_per_m": 3.0, "claude_out_per_m": 15.0,
    "gemini_in_per_m": 0.30, "gemini_out_per_m": 2.50,
}


def compute_stats(run, store, checks: list | None, prices: dict | None = None) -> dict:
    p = {**PRICES, **(prices or {})}
    c = run.counters
    llm = "gemini" if c.get("llm_provider") == "gemini" else "claude"
    cost = (c.get("places_calls", 0) * p["places_call"] + c.get("serper_calls", 0) * p["serper_call"]
            + c.get("llm_input_tokens", 0) / 1e6 * p[f"{llm}_in_per_m"]
            + c.get("llm_output_tokens", 0) / 1e6 * p[f"{llm}_out_per_m"])
    seconds = sum(v for k, v in c.items() if k.startswith("seconds_"))
    biz = store.businesses(run.id)
    by = {s: sum(b.status == s for b in biz) for s in ("verified", "needs_review", "rejected")}
    ranked = {b.rank for b in biz if b.rank}
    sent: dict[str, int] = {}
    for m in store.messages(run.id):
        if m.sent_at:
            sent[m.channel] = sent.get(m.channel, 0) + 1
    replies = sum(e.type == "reply" for b in biz for e in store.events(b.id))
    out = {"run_minutes": round(seconds / 60, 1), "cost_usd": round(cost, 2), "candidates": len(biz), **by,
           "top50": len(ranked), "right_first_time": None, "fixed": None, "removed": by["rejected"],
           "sent_by_channel": sent, "replies": replies}
    if checks is not None:
        yes = lambda v: v.lower().startswith("y")  # noqa: E731
        out["right_first_time"] = sum(yes(ch) and not yes(ed) for _, ch, ed in checks)
        out["fixed"] = sum(yes(ed) for _, _, ed in checks)
        out["removed"] = by["rejected"] + len(ranked - {r for r, _, _ in checks})
    return out
