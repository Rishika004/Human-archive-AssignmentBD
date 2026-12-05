"""bdagent screen. Start it with `bdagent ui`. Safe mode only: nothing here can reach a real business."""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import streamlit as st
import yaml

from bdagent.db import Store
from bdagent.doctor import doctor as doctor_rows
from bdagent.pipeline import StageError
from bdagent.review import set_approval
from bdagent.settings import Settings, load_config
from bdagent.stats import compute_stats
from bdagent.ui import actions, data

ICON = {"start": "⏳", "progress": "⏳", "done": "✅", "error": "❌"}

st.set_page_config(page_title="bdagent", page_icon="🔎", layout="wide")
settings = Settings()
config = load_config()
store = Store(os.environ.get("BDAGENT_DB") or settings.db_path)


def industries() -> list[str]:
    out = []
    for f in sorted(Path("profiles").glob("*.yaml")):
        try:
            out.append(yaml.safe_load(f.read_text(encoding="utf-8"))["industry"])
        except Exception:  # noqa: BLE001 - a broken profile file should not break the screen
            continue
    return out or ["Repair and Servicing"]


def run_with_progress(industry: str, cities: list[str], target: int, pool: int, resume: str | None = None) -> None:
    """Run the agent here, lighting up each stage as it finishes."""
    cols = st.columns(len(data.STAGES))
    cells = {name: col.empty() for name, col in zip(data.STAGES, cols)}
    for name, cell in cells.items():
        cell.markdown(f"⚪ **{name}**")
    log_box = st.empty()
    lines: list[str] = []

    def on_stage(name: str, status: str, info: dict) -> None:
        if name in cells:
            extra = f" · {info['seconds']:.0f} s" if status == "done" else ""
            cells[name].markdown(f"{ICON.get(status, '⏳')} **{name}**{extra}")

    def echo(*args, **_kw) -> None:
        lines.append(" ".join(str(a) for a in args))
        log_box.code("\n".join(lines[-12:]))

    try:
        run = actions.start_run(industry, cities, target, pool, settings, config, store, resume=resume,
                                on_stage=on_stage, echo=echo)
    except StageError as exc:
        st.error(str(exc))
        if exc.retry_cmd:
            st.session_state["failed_run"] = exc.retry_cmd.split()[-1]
        return
    if run is None:
        st.info("A new industry profile was written to profiles/. Read it, then press Start again to search.")
        return
    st.session_state.pop("failed_run", None)
    st.session_state["pending_run"] = run.id
    st.success(f"Run {run.id} finished. Open the Results tab.")
    st.rerun()


# ---------------- sidebar ----------------
with st.sidebar:
    st.title("bdagent")
    st.caption("Industry + city in → checked, ranked businesses out.")
    st.markdown("**Safe mode** · every message goes to your own test contacts")
    st.markdown(f"- Email → `{settings.test_email or 'not set'}`\n"
                f"- LinkedIn → `{settings.test_linkedin_url or 'not set'}`\n"
                f"- WhatsApp → `{settings.test_phone or 'not set'}`")
    st.divider()
    st.markdown("**What your keys allow**")
    for tier, cap, ok, _fix in doctor_rows(settings):
        st.markdown(f"{'✅' if ok else '⚪'} {tier} · {cap}")
    st.divider()
    choices = data.run_choices(store)
    labels = dict(choices)
    if "pending_run" in st.session_state:
        st.session_state["run"] = st.session_state.pop("pending_run")
    run_id = st.selectbox("Open a run", list(labels), format_func=labels.get, key="run") if choices else None

run = store.get_run(run_id) if run_id else None
tab_run, tab_results, tab_outreach, tab_stats = st.tabs(["Run", "Results", "Outreach", "Stats"])

# ---------------- Run ----------------
with tab_run:
    st.subheader("Find businesses")
    c1, c2 = st.columns(2)
    known = industries()
    industry = c1.selectbox("Industry", known, key="industry")
    new_industry = c1.text_input("…or a new industry (the agent writes its profile first)", key="new_industry")
    cities = c2.multiselect("Cities", ["Delhi NCR", "Hyderabad", "Pune", "Bengaluru", "Mumbai"],
                            default=["Delhi NCR", "Hyderabad"], key="cities")
    target = c2.number_input("Rows in the list", 1, 50, 10, key="target")
    pool = c2.number_input("Candidates to search", 20, 1000, 200, step=20, key="pool")
    if st.button("Start", type="primary", key="start", disabled=not cities):
        run_with_progress(new_industry.strip() or industry, cities, int(target), int(pool))
    if failed := st.session_state.get("failed_run"):
        if st.button(f"Resume run {failed}", key="resume_run"):
            run_with_progress(industry, cities, int(target), int(pool), resume=failed)

# ---------------- Results ----------------
with tab_results:
    if not run:
        st.info("No runs yet — start one in the Run tab.")
    else:
        rows = data.result_rows(store, run.id)
        if not rows:
            st.warning("No ranked rows yet for this run. It may have stopped early (for example a daily API limit).")
            if st.button("Resume this run", key="resume_results"):
                run_with_progress(run.industry, [c.strip() for c in run.city.split(",")], 10, config.candidate_pool,
                                  resume=run.id)
        else:
            table = pd.DataFrame(rows).drop(columns=["business_id"])
            table.columns = [c.capitalize() for c in table.columns]
            st.dataframe(table, hide_index=True, width="stretch")
            names = {r["business"]: r for r in rows}
            pick = st.selectbox("Show the evidence for", list(names), key="evidence_for")
            r = names[pick]
            who = f"{r['contact']} ({r['title'] or 'decision-maker'})" if r["contact"] else "no contact"
            badge = "named by 2+ kinds of source" if r["sources"] >= 2 else "name from 1 source"
            st.markdown(f"**{pick}** · {r['city']} · {r['type'] or 'type unknown'} · {who} · {badge}")
            st.caption(r["why"] or "")
            for e in data.evidence_rows(store, r["business_id"]):
                mark = "✅ checked on the page" if e["checked"] else "❌ not found on the page"
                link = f"[source]({e['source_url']})" if e["source_url"].startswith("http") else e["source_url"]
                st.markdown(f"- **{e['field']}**: {e['value']} — “{e['quote']}” · {link} · {mark}")
        for status, title in (("needs_review", "Needs review"), ("rejected", "Rejected")):
            other = data.other_rows(store, run.id, status)
            with st.expander(f"{title} ({len(other)})"):
                if other:
                    st.dataframe(pd.DataFrame(other), hide_index=True, width="stretch")

# ---------------- Outreach ----------------
with tab_outreach:
    if not run:
        st.info("No runs yet — start one in the Run tab.")
    else:
        groups = data.outreach(store, run.id)
        blockers = data.send_blockers(settings)
        if blockers:
            st.warning("To send, set " + ", ".join(blockers) + " in .env (your own test contacts).")
        if not groups:
            st.info("No drafts for this run yet.")
        for g in groups:
            with st.container(border=True):
                label = "" if g["sources"] >= 2 else " · name from 1 source"
                state = "Sent" if g["sent"] else ("Approved" if g["approved"] else "Waiting for you")
                st.markdown(f"**{g['business']}** → {g['contact']}{label} · *{state}*")
                body = st.text_area(f"Email: {g['email_subject'] or ''}", g["email_body"] or "",
                                    key=f"email_{g['business_id']}", height=140, disabled=g["sent"])
                st.caption(f"LinkedIn note: {g['linkedin_note'] or '-'}")
                st.caption(f"LinkedIn DM (day 6): {g['linkedin_dm'] or '-'}")
                if not g["sent"]:
                    a, s = st.columns(2)
                    if a.button("Approve", key=f"approve_{g['business_id']}"):
                        edited = body if body != (g["email_body"] or "") else None
                        set_approval(store, run.id, g["business_id"], True, email_body=edited)
                        st.rerun()
                    if s.button("Skip", key=f"skip_{g['business_id']}"):
                        set_approval(store, run.id, g["business_id"], False)
                        st.rerun()
        st.divider()
        c1, c2, c3 = st.columns(3)
        if c1.button("Send approved (safe mode)", type="primary", key="send", disabled=bool(blockers)):
            with st.spinner("Sending to your test contacts…"):
                counts = actions.send(store, run, settings, config, echo=lambda *a, **k: None)
            st.success(f"Sent to your test contacts: {counts}")
        vblock = data.voice_blockers(settings)
        if c2.button("Send AI voice note (to TEST_PHONE)", key="voice", disabled=bool(vblock)):
            with st.spinner("Writing, speaking and sending the voice note…"):
                n = actions.voice_notes(store, run, settings, config, echo=lambda *a, **k: None)
            st.success(f"Voice notes sent to your phone: {n}")
        if vblock:
            c2.caption("Voice note needs: " + ", ".join(vblock))
        days = c3.number_input("Pretend days have passed", 1, 10, 3, key="days")
        if c3.button("Simulate follow-up", key="followup", disabled=bool(blockers)):
            with st.spinner("Checking replies and sending what is due…"):
                counts = actions.follow_up(store, run, settings, config, int(days), echo=lambda *a, **k: None)
            st.success(f"Follow-up: {counts}")

# ---------------- Stats ----------------
with tab_stats:
    if not run:
        st.info("No runs yet — start one in the Run tab.")
    else:
        s = compute_stats(run, store, None, config.prices)
        m = st.columns(5)
        m[0].metric("Run time", f"{s['run_minutes']} min")
        m[1].metric("Ranked rows", s["top50"])
        m[2].metric("Verified", s["verified"])
        m[3].metric("Rejected", s["rejected"])
        m[4].metric("Cost at paid rates", f"${s['cost_usd']}",
                    help="Calls and tokens this run used × list prices in bdagent/stats.py. Not read from any bill.")
        st.caption("Cost is what this run would cost on paid plans. On free tiers (Gemini free key, Serper sign-up "
                   "searches, Google Maps monthly free calls) the actual charge is usually $0.")
        secs = {k.removeprefix("seconds_"): v for k, v in run.counters.items() if k.startswith("seconds_")}
        if secs:
            st.markdown("**Seconds per stage**")
            st.bar_chart(pd.Series(secs))
        c = run.counters
        st.caption(f"Google Places calls: {int(c.get('places_calls', 0))} · searches: {int(c.get('serper_calls', 0))}"
                   f" · pages read: {int(c.get('pages_fetched', 0))} · AI tokens in/out: "
                   f"{int(c.get('llm_input_tokens', 0))}/{int(c.get('llm_output_tokens', 0))}")
        if s["sent_by_channel"]:
            st.caption(f"Sent: {s['sent_by_channel']}")
