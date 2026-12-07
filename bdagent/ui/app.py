"""bdagent screen. Start it with `bdagent ui`. Safe mode only: nothing here can reach a real business."""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import streamlit as st
import yaml

from bdagent.db import Store
from bdagent.pipeline import StageError
from bdagent.review import set_approval
from bdagent.settings import Settings, load_config
from bdagent.stats import compute_stats
from bdagent.ui import actions, data

# What each pipeline stage means to someone reading the screen.
STAGE_NAMES = {"discover": "Finding businesses", "enrich": "Reading their websites",
               "contacts": "Finding decision-makers", "verify": "Checking every fact", "rank": "Ranking",
               "draft": "Writing first messages"}
FIELD_NAMES = {"person": "Person", "listing": "Google Maps listing", "service": "Service offered",
               "legal_name": "Registered name", "email": "Email", "phone": "Phone", "sites": "Locations",
               "workers": "Team size", "signal": "Signal"}

st.set_page_config(page_title="BD Agent · Prospect research", layout="wide")
st.markdown("""
<style>
  @import url('https://fonts.googleapis.com/css2?family=Source+Serif+4:opsz,wght@8..60,500;8..60,600&display=swap');
  h1, h2, h3, [data-testid="stSidebar"] h2 {font-family: "Source Serif 4", Georgia, serif !important;}
  [data-testid="stHeader"] {background: transparent;}
  footer, [data-testid="stStatusWidget"] {visibility: hidden;}
  .block-container {padding-top: 2.2rem; max-width: 1240px;}
  h1 {letter-spacing: -0.01em; color: #14213D;}
  h2, h3 {color: #14213D;}
  [data-testid="stMetricValue"] {font-variant-numeric: tabular-nums; color: #14213D;}
  [data-testid="stMetricLabel"] p {color: #5A6472;}
  .stTabs [data-baseweb="tab"] p {font-size: 0.98rem; font-weight: 500;}
  .bd-sub {color: #5A6472; margin-top: -0.6rem; margin-bottom: 1.4rem;}
  .bd-state {font-size: 0.85rem; color: #5A6472;}
  .bd-ok {color: #1E6B52;}
  .bd-warn {color: #8A5A00;}
</style>
""", unsafe_allow_html=True)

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
    """Run the agent here, showing each stage as it finishes."""
    cells = {name: st.empty() for name in data.STAGES}
    for name, cell in cells.items():
        cell.markdown(f"<span class='bd-state'>Waiting</span> &nbsp; {STAGE_NAMES.get(name, name)}",
                      unsafe_allow_html=True)
    with st.expander("Activity log"):
        log_box = st.empty()
    lines: list[str] = []

    def on_stage(name: str, status: str, info: dict) -> None:
        if name not in cells:
            return
        state = {"done": f"<span class='bd-ok'>Done</span> in {info.get('seconds', 0):.0f} s",
                 "error": "<span class='bd-warn'>Stopped</span>"}.get(status, "<b>Working</b>")
        cells[name].markdown(f"{state} &nbsp; {STAGE_NAMES.get(name, name)}", unsafe_allow_html=True)

    def echo(*args, **_kw) -> None:
        lines.append(" ".join(str(a) for a in args))
        log_box.code("\n".join(lines[-12:]), language=None)

    try:
        run = actions.start_run(industry, cities, target, pool, settings, config, store, resume=resume,
                                on_stage=on_stage, echo=echo)
    except StageError as exc:
        st.error(str(exc))
        if exc.retry_cmd:
            st.session_state["failed_run"] = exc.retry_cmd.split()[-1]
        return
    if run is None:
        st.info("This is a new industry. Its search profile was written to the profiles folder; "
                "review it, then start the search again.")
        return
    st.session_state.pop("failed_run", None)
    st.session_state["pending_run"] = run.id
    st.success("Search finished. The ranked list is in Prospects.")
    st.rerun()


# ---------------- sidebar ----------------
with st.sidebar:
    st.markdown("## BD Agent")
    st.caption("Finds the businesses worth contacting, the person who decides, and the evidence for both.")
    choices = data.run_choices(store)
    labels = dict(choices)
    if "pending_run" in st.session_state:
        st.session_state["run"] = st.session_state.pop("pending_run")
    run_id = st.selectbox("Search", list(labels), format_func=labels.get, key="run") if choices else None
    st.divider()
    st.caption("Safe mode. Messages are sent only to the test inbox and test LinkedIn profile, "
               "never to the businesses listed.")

run = store.get_run(run_id) if run_id else None
if run:
    st.title(run.industry)
    st.markdown(f"<p class='bd-sub'>{run.city}. Search started {run.started_at:%d %B %Y, %H:%M}.</p>",
                unsafe_allow_html=True)
else:
    st.title("Prospect research")
    st.markdown("<p class='bd-sub'>Choose an industry and a city to build a checked, ranked list.</p>",
                unsafe_allow_html=True)
tab_results, tab_outreach, tab_stats, tab_run = st.tabs(["Prospects", "Outreach", "Summary", "New search"])

# ---------------- New search ----------------
with tab_run:
    c1, c2 = st.columns(2)
    known = industries()
    industry = c1.selectbox("Industry", known, key="industry")
    new_industry = c1.text_input("Another industry", key="new_industry",
                                 help="The agent first writes a search profile for it for you to review.")
    cities = c2.multiselect("Cities", ["Delhi NCR", "Hyderabad", "Pune", "Bengaluru", "Mumbai"],
                            default=["Delhi NCR", "Hyderabad"], key="cities")
    target = c2.number_input("Businesses in the final list", 1, 50, 10, key="target")
    with st.expander("Advanced"):
        pool = st.number_input("Businesses to screen", 20, 1000, 200, step=20, key="pool",
                               help="About ten are screened for every one that makes the list.")
    if st.button("Start search", type="primary", key="start", disabled=not cities):
        run_with_progress(new_industry.strip() or industry, cities, int(target), int(pool))
    if failed := st.session_state.get("failed_run"):
        if st.button("Continue the stopped search", key="resume_run"):
            run_with_progress(industry, cities, int(target), int(pool), resume=failed)

# ---------------- Prospects ----------------
with tab_results:
    if not run:
        st.info("No runs yet. Start one under New search.")
    else:
        rows = data.result_rows(store, run.id)
        if not rows:
            st.warning("No ranked rows yet for this search. It stopped before ranking, for example at a daily "
                       "service limit.")
            if st.button("Continue this search", key="resume_results"):
                run_with_progress(run.industry, [c.strip() for c in run.city.split(",")], 10, config.candidate_pool,
                                  resume=run.id)
        else:
            table = pd.DataFrame(rows).drop(columns=["business_id", "why"])
            table.columns = [c.capitalize() for c in table.columns]
            st.dataframe(table, hide_index=True, width="stretch", height=420, column_config={
                "Rank": st.column_config.NumberColumn(width="small"),
                "Priority": st.column_config.TextColumn(width="small"),
                "Business": st.column_config.TextColumn(width="large"),
                "Type": st.column_config.TextColumn("Type of business"),
                "Contact": st.column_config.TextColumn("Decision-maker"),
                "Sources": st.column_config.NumberColumn("Sources for the name", width="small"),
            })
            st.subheader("Evidence")
            names = {r["business"]: r for r in rows}
            pick = st.selectbox("Business", list(names), key="evidence_for")
            r = names[pick]
            who = f"{r['contact']}, {r['title'] or 'decision-maker'}" if r["contact"] else "No decision-maker found"
            badge = ("<span class='bd-ok'>named by two kinds of source</span>" if r["sources"] >= 2
                     else "<span class='bd-warn'>name from 1 source</span>")
            st.markdown(f"**{pick}**, {r['city']}  \n{r['type'] or 'Type not confirmed'}. {who} ({badge}).",
                        unsafe_allow_html=True)
            if r["why"]:
                st.markdown(f"*{r['why']}*")
            for e in data.evidence_rows(store, r["business_id"]):
                field = FIELD_NAMES.get(e["field"], e["field"].replace("_", " ").capitalize())
                mark = ("<span class='bd-ok'>found on the page</span>" if e["checked"]
                        else "<span class='bd-warn'>not found on the page</span>")
                link = f"[{e['source_url']}]({e['source_url']})" if e["source_url"].startswith("http") \
                    else e["source_url"]
                st.markdown(f"- **{field}**: “{e['quote']}”  \n  {link}, {mark}", unsafe_allow_html=True)
        for status, title in (("needs_review", "Held for review"), ("rejected", "Screened out")):
            other = data.other_rows(store, run.id, status)
            with st.expander(f"{title} ({len(other)})"):
                if other:
                    st.dataframe(pd.DataFrame(other).rename(columns=str.capitalize), hide_index=True,
                                 width="stretch")

# ---------------- Outreach ----------------
with tab_outreach:
    if not run:
        st.info("No runs yet. Start one under New search.")
    else:
        groups = data.outreach(store, run.id)
        blockers = data.send_blockers(settings)
        if blockers:
            st.warning("Sending is off until the test contacts are set: " + ", ".join(blockers) + " in .env.")
        if not groups:
            st.info("No messages have been written for this search yet.")
        else:
            st.caption("Read each first message, edit the email if needed, then approve it. "
                       "Only approved messages are sent.")
        for g in groups:
            with st.container(border=True):
                label = "" if g["sources"] >= 2 else " (name from 1 source)"
                state = "Sent" if g["sent"] else ("Approved" if g["approved"] else "Awaiting approval")
                head, badge = st.columns([5, 1])
                head.markdown(f"**{g['business']}**  \nTo {g['contact']}{label}")
                badge.markdown(f"<p class='bd-state' style='text-align:right'>{state}</p>", unsafe_allow_html=True)
                body = st.text_area(f"Email. Subject: {g['email_subject'] or '(none)'}", g["email_body"] or "",
                                    key=f"email_{g['business_id']}", height=150, disabled=g["sent"])
                if g["linkedin_note"]:
                    st.markdown(f"**LinkedIn connection note**  \n{g['linkedin_note']}")
                if g["linkedin_dm"]:
                    st.markdown(f"**LinkedIn message, day 6**  \n{g['linkedin_dm']}")
                if not g["sent"]:
                    a, s, _ = st.columns([1, 1, 4])
                    if a.button("Approve", key=f"approve_{g['business_id']}", type="primary"):
                        edited = body if body != (g["email_body"] or "") else None
                        set_approval(store, run.id, g["business_id"], True, email_body=edited)
                        st.rerun()
                    if s.button("Skip", key=f"skip_{g['business_id']}"):
                        set_approval(store, run.id, g["business_id"], False)
                        st.rerun()
        st.divider()
        if st.button("Send approved messages", type="primary", key="send", disabled=bool(blockers)):
            with st.spinner("Sending to the test contacts…"):
                counts = actions.send(store, run, settings, config, echo=lambda *a, **k: None)
            sent = ", ".join(f"{n} {ch.replace('_', ' ')}" for ch, n in counts.items() if n) or "nothing due"
            st.success(f"Sent to the test contacts: {sent}.")
        st.caption("Emails go to the test inbox and LinkedIn messages to the test profile.")
        with st.expander("Voice note and follow-ups"):
            vblock = data.voice_blockers(settings)
            if st.button("Send AI voice note to the test phone", key="voice", disabled=bool(vblock)):
                with st.spinner("Writing, recording and sending the voice note…"):
                    n = actions.voice_notes(store, run, settings, config, echo=lambda *a, **k: None)
                st.success(f"Voice notes sent to the test phone: {n}.")
            if vblock:
                st.caption("The voice note needs " + ", ".join(vblock) + ".")
            days = st.number_input("Days to fast-forward", 1, 10, 3, key="days",
                                   help="Shows which follow-ups would be sent after this many days.")
            if st.button("Run follow-ups", key="followup", disabled=bool(blockers)):
                with st.spinner("Checking replies and sending what is due…"):
                    counts = actions.follow_up(store, run, settings, config, int(days), echo=lambda *a, **k: None)
                st.success(f"Follow-ups: {counts}")

# ---------------- Summary ----------------
with tab_stats:
    if not run:
        st.info("No runs yet. Start one under New search.")
    else:
        s = compute_stats(run, store, None, config.prices)
        m = st.columns(5)
        m[0].metric("Time taken", f"{s['run_minutes']} min")
        m[1].metric("Businesses ranked", s["top50"])
        m[2].metric("Facts checked", s["verified"])
        m[3].metric("Screened out", s["rejected"])
        m[4].metric("Cost at paid rates", f"${s['cost_usd']}",
                    help="Calls and tokens this search used, priced at the services' list prices. Not a bill.")
        st.caption("On the free tiers used here (Gemini, Serper sign-up searches, Google Maps monthly allowance) "
                   "the actual charge is usually $0.")
        if s["sent_by_channel"]:
            st.markdown("**Messages sent:** " + ", ".join(f"{n} {ch.replace('_', ' ')}"
                                                        for ch, n in s["sent_by_channel"].items()))
        with st.expander("Technical details"):
            secs = {STAGE_NAMES.get(k.removeprefix("seconds_"), k.removeprefix("seconds_")): v
                    for k, v in run.counters.items() if k.startswith("seconds_")}
            if secs:
                st.markdown("**Seconds per stage**")
                st.bar_chart(pd.Series(secs), color="#14213D")
            c = run.counters
            st.caption(f"Google Places calls: {int(c.get('places_calls', 0))}. Web searches: "
                       f"{int(c.get('serper_calls', 0))}. Pages read: {int(c.get('pages_fetched', 0))}. "
                       f"AI tokens in/out: {int(c.get('llm_input_tokens', 0))}/{int(c.get('llm_output_tokens', 0))}.")
