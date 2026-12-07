"""Outreach screen for Human Archive. Start it with `bdagent ui`.
Safe mode only: nothing here can reach a real business."""
from __future__ import annotations

import html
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

APP_NAME = "Outreach"
ORG_NAME = "Human Archive"

# What each pipeline stage means to someone reading the screen.
STAGE_NAMES = {"discover": "Finding businesses", "enrich": "Reading their websites",
               "contacts": "Finding decision-makers", "verify": "Checking every fact", "rank": "Ranking",
               "draft": "Writing first messages"}
FIELD_NAMES = {"person": "Person", "listing": "Google Maps listing", "service": "Service offered",
               "legal_name": "Registered name", "email": "Email", "phone": "Phone", "sites": "Locations",
               "workers": "Team size", "signal": "Signal"}

st.set_page_config(page_title=f"{APP_NAME} · {ORG_NAME}", layout="wide")

# CallFlow's "Porcelain & Trust" look: white cards, one trust blue, soft shadows, General Sans + Satoshi.
st.markdown("""
<style>
@import url('https://api.fontshare.com/v2/css?f[]=general-sans@500,600&f[]=satoshi@400,500,700&display=swap');
@import url('https://fonts.googleapis.com/css2?family=Playfair+Display:wght@500;600&family=Space+Grotesk:wght@500&display=swap');
:root {
  --blue: #2563EB; --blue-soft: #EFF4FF; --ink: #1A1C1E; --ink-2: #44474E; --muted: #72767F;
  --line: #E5E8F1; --alt: #F5F7FD;
  --shadow: 0 1px 3px rgba(15,23,42,.06), 0 4px 12px -4px rgba(15,23,42,.06);
}
/* Body font comes from .streamlit/config.toml. Never set font-family on spans or buttons here:
   Streamlit's icons are ligature text ("keyboard_arrow_right") and need their own font. */
[data-testid="stIconMaterial"] {font-family: 'Material Symbols Rounded' !important;}
h1, h2, h3, h4 {font-family: 'General Sans', 'Satoshi', sans-serif !important; color: var(--ink); letter-spacing: -0.015em;}
[data-testid="stHeader"] {background: transparent;}
footer, [data-testid="stStatusWidget"] {visibility: hidden;}
.block-container {padding-top: 1.6rem; max-width: 1200px;}
[data-testid="stAppViewContainer"] > .main, [data-testid="stMain"] {
  background: radial-gradient(960px 420px at 50% -8%, rgba(37,99,235,.08), transparent 60%), #FFFFFF;}

/* page header */
.oh-eyebrow {color: var(--blue); font-weight: 600; font-size: .9rem; margin: 0 0 .2rem;}
.oh-title {font-family: 'Playfair Display', Georgia, serif; font-weight: 600; font-size: 2.4rem; line-height: 1.1;
  color: var(--ink); margin: 0;}
.oh-sub {color: var(--muted); margin: .45rem 0 1.4rem;}

/* sidebar brand: a gradient mark beside the product name, on a soft blue wash */
.oh-brandbox {display: flex; align-items: center; gap: .8rem; padding: .95rem 1rem; margin: 0 0 1rem;
  border-radius: 16px; border: 1px solid #DCE7FE;
  background: linear-gradient(135deg, #EFF4FF 0%, #F5F3FF 100%); box-shadow: var(--shadow);}
.oh-mark {flex: none; width: 44px; height: 44px; border-radius: 12px; display: grid; place-items: center;
  background: linear-gradient(135deg, #2563EB 0%, #6366F1 100%); color: #FFFFFF;
  font-family: 'General Sans', sans-serif; font-weight: 600; font-size: 1.05rem; letter-spacing: .02em;
  box-shadow: 0 6px 16px -6px rgba(37,99,235,.55);}
.oh-brand {font-family: 'General Sans', sans-serif; font-weight: 600; color: var(--ink); margin: 0;
  letter-spacing: -0.02em;}
.oh-brand-org {color: #1D4ED8; font-weight: 500; margin: .1rem 0 0;}
.oh-note {background: var(--alt); border: 1px solid var(--line); border-radius: 12px; padding: .8rem .9rem;
  color: var(--ink-2); font-size: .86rem; line-height: 1.45;}

/* tabs as quiet pills */
.stTabs [data-baseweb="tab-list"] {gap: .35rem; border-bottom: 1px solid var(--line);}
.stTabs [data-baseweb="tab"] p {font-weight: 500; font-size: .96rem;}

/* cards */
[data-testid="stVerticalBlockBorderWrapper"] {border-radius: 16px !important; box-shadow: var(--shadow);
  background: #FFFFFF;}
.oh-card {background: #FFFFFF; border: 1px solid var(--line); border-radius: 14px; padding: .9rem 1.05rem;
  margin: .55rem 0; box-shadow: var(--shadow);}
.oh-card-head {display: flex; align-items: center; justify-content: space-between; gap: .6rem; margin-bottom: .45rem;}
.oh-card-title {font-family: 'General Sans', sans-serif; font-weight: 600; color: var(--ink); font-size: .95rem;}
.oh-card-meta {color: var(--muted); font-size: .84rem;}
.oh-body {white-space: pre-wrap; color: var(--ink-2); line-height: 1.55; font-size: .95rem; margin: 0;}
.oh-quote {border-left: 3px solid var(--blue); padding-left: .7rem; color: var(--ink-2); margin: .1rem 0 .45rem;}
.oh-biz {font-family: 'General Sans', sans-serif; font-weight: 600; font-size: 1.15rem; color: var(--ink); margin: 0;}

/* pills */
.oh-pill {display: inline-block; border-radius: 9999px; padding: .12rem .62rem; font-size: .78rem; font-weight: 500;
  white-space: nowrap;}
.oh-pill.blue {background: var(--blue-soft); color: #1A40AE;}
.oh-pill.green {background: #D1FAE5; color: #065F46;}
.oh-pill.amber {background: #FEF3C7; color: #92400E;}
.oh-pill.grey {background: #F2F3F5; color: #4D525B;}

/* metrics as stat tiles */
[data-testid="stMetric"] {background: #FFFFFF; border: 1px solid var(--line); border-radius: 16px; padding: .9rem 1rem;
  box-shadow: var(--shadow);}
[data-testid="stMetricValue"] {font-family: 'Space Grotesk', sans-serif; color: var(--ink);}
[data-testid="stMetricLabel"] p {color: var(--muted);}

/* Streamlit sets its own size on every <p>; ours must win. */
[data-testid="stMarkdownContainer"] p.oh-title {font-size: 2.4rem !important; line-height: 1.12 !important;}
[data-testid="stMarkdownContainer"] p.oh-brand {font-size: 1.5rem !important; line-height: 1.1 !important;}
[data-testid="stMarkdownContainer"] p.oh-biz {font-size: 1.15rem !important;}
[data-testid="stMarkdownContainer"] p.oh-eyebrow, [data-testid="stMarkdownContainer"] p.oh-brand-org {font-size: .92rem !important;}
[data-testid="stMarkdownContainer"] p.oh-card-meta, [data-testid="stMarkdownContainer"] span.oh-card-meta {font-size: .84rem !important;}
[data-testid="stMarkdownContainer"] p.oh-body {font-size: .95rem !important;}

/* inputs and buttons */
textarea {border-radius: 12px !important; line-height: 1.55 !important;}
.stButton button {border-radius: 10px; font-weight: 500; padding: .45rem 1.1rem;}
.stButton button[kind="primary"] {background: var(--blue); border-color: var(--blue);}
.stButton button[kind="primary"]:hover {background: #1D4ED8; border-color: #1D4ED8;}
[data-testid="stDataFrame"] {border: 1px solid var(--line); border-radius: 14px; overflow: hidden; box-shadow: var(--shadow);}
[data-testid="stExpander"] details {border-radius: 14px; border-color: var(--line);}
</style>
""", unsafe_allow_html=True)

settings = Settings()
config = load_config()
store = Store(os.environ.get("BDAGENT_DB") or settings.db_path)


def esc(text) -> str:
    return html.escape(str(text or ""))


def pill(text: str, tone: str = "grey") -> str:
    return f"<span class='oh-pill {tone}'>{esc(text)}</span>"


def card(title: str, body: str, meta: str = "", *, raw_body: bool = False) -> None:
    """A message or fact in its own box. Text is escaped unless raw_body is set for our own markup."""
    inner = body if raw_body else f"<p class='oh-body'>{esc(body)}</p>"
    st.markdown(f"<div class='oh-card'><div class='oh-card-head'><span class='oh-card-title'>{esc(title)}</span>"
                f"<span class='oh-card-meta'>{meta}</span></div>{inner}</div>", unsafe_allow_html=True)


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

    def show(name: str, state: str, tone: str) -> None:
        cells[name].markdown(f"<div class='oh-card' style='padding:.55rem .9rem;margin:.3rem 0'>"
                             f"<div class='oh-card-head' style='margin:0'><span>{esc(STAGE_NAMES.get(name, name))}"
                             f"</span>{pill(state, tone)}</div></div>", unsafe_allow_html=True)

    for name in cells:
        show(name, "Waiting", "grey")
    with st.expander("Activity log"):
        log_box = st.empty()
    lines: list[str] = []

    def on_stage(name: str, status: str, info: dict) -> None:
        if name not in cells:
            return
        if status == "done":
            show(name, f"Done in {info.get('seconds', 0):.0f} s", "green")
        elif status == "error":
            show(name, "Stopped", "amber")
        else:
            show(name, "Working", "blue")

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
    st.markdown(f"<div class='oh-brandbox'><div class='oh-mark'>HA</div><div><p class='oh-brand'>{APP_NAME}</p>"
                f"<p class='oh-brand-org'>{ORG_NAME}</p></div></div>", unsafe_allow_html=True)
    st.caption("Finds the businesses worth contacting, the person who decides, and the evidence for both.")
    choices = data.run_choices(store)
    labels = dict(choices)
    if "pending_run" in st.session_state:
        st.session_state["run"] = st.session_state.pop("pending_run")
    run_id = st.selectbox("Search", list(labels), format_func=labels.get, key="run") if choices else None
    st.markdown("<div class='oh-note'><b>Test mode is on</b><br>Messages go to the test inbox and test LinkedIn "
                "profile, so you see exactly what each business would receive.</div>", unsafe_allow_html=True)

run = store.get_run(run_id) if run_id else None
if run:
    head, sub = run.industry, f"{run.city}. Search started {run.started_at:%d %B %Y, %H:%M}."
else:
    head, sub = "Prospect research", "Choose an industry and a city to build a checked, ranked list."
st.markdown(f"<p class='oh-eyebrow'>{APP_NAME} · {ORG_NAME}</p><p class='oh-title'>{esc(head)}</p>"
            f"<p class='oh-sub'>{esc(sub)}</p>", unsafe_allow_html=True)
tab_run, tab_results, tab_outreach, tab_stats = st.tabs(["New search", "Prospects", "Outreach", "Summary"])

# ---------------- New search ----------------
with tab_run:
    with st.container(border=True):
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
        start = st.button("Start search", type="primary", key="start", disabled=not cities)
    if start:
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
            st.markdown("### Evidence")
            names = {r["business"]: r for r in rows}
            pick = st.selectbox("Business", list(names), key="evidence_for")
            r = names[pick]
            who = f"{r['contact']}, {r['title'] or 'decision-maker'}" if r["contact"] else "No decision-maker found"
            badge = (pill("Named by two kinds of source", "green") if r["sources"] >= 2
                     else pill("name from 1 source", "amber"))
            with st.container(border=True):
                st.markdown(f"<p class='oh-biz'>{esc(pick)}</p><p class='oh-card-meta'>{esc(r['city'])} · "
                            f"{esc(r['type'] or 'Type not confirmed')}</p><p style='margin:.5rem 0 .2rem'>"
                            f"{esc(who)} &nbsp; {badge}</p>", unsafe_allow_html=True)
                if r["why"]:
                    st.markdown(f"<p class='oh-quote'>{esc(r['why'])}</p>", unsafe_allow_html=True)
            for e in data.evidence_rows(store, r["business_id"]):
                field = FIELD_NAMES.get(e["field"], e["field"].replace("_", " ").capitalize())
                mark = pill("Found on the page", "green") if e["checked"] else pill("Not found on the page", "amber")
                url = e["source_url"]
                link = (f"<a href='{esc(url)}' target='_blank'>{esc(url)}</a>" if url.startswith("http")
                        else esc(url))
                card(field, f"<p class='oh-quote'>“{esc(e['quote'])}”</p><p class='oh-card-meta'>{link}</p>",
                     mark, raw_body=True)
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
                note = "" if g["sources"] >= 2 else " (name from 1 source)"
                state, tone = (("Sent", "green") if g["sent"] else ("Approved", "blue") if g["approved"]
                               else ("Awaiting approval", "amber"))
                st.markdown(f"<div class='oh-card-head'><div><p class='oh-biz'>{esc(g['business'])}</p>"
                            f"<p class='oh-card-meta'>To {esc(g['contact'])}{esc(note)}</p></div>"
                            f"{pill(state, tone)}</div>", unsafe_allow_html=True)
                body = st.text_area(f"Email · Subject: {g['email_subject'] or '(none)'}", g["email_body"] or "",
                                    key=f"email_{g['business_id']}", height=170, disabled=g["sent"])
                if g["linkedin_note"]:
                    card("LinkedIn connection note", g["linkedin_note"], pill("Day 0", "blue"))
                if g["linkedin_dm"]:
                    card("LinkedIn message", g["linkedin_dm"], pill("Day 6", "blue"))
                if not g["sent"]:
                    a, s, _ = st.columns([1, 1, 5])
                    if a.button("Approve", key=f"approve_{g['business_id']}", type="primary"):
                        edited = body if body != (g["email_body"] or "") else None
                        set_approval(store, run.id, g["business_id"], True, email_body=edited)
                        st.rerun()
                    if s.button("Skip", key=f"skip_{g['business_id']}"):
                        set_approval(store, run.id, g["business_id"], False)
                        st.rerun()
        with st.container(border=True):
            st.markdown("<p class='oh-card-title'>Send</p><p class='oh-card-meta'>Emails go to the test inbox and "
                        "LinkedIn messages to the test profile.</p>", unsafe_allow_html=True)
            if st.button("Send approved messages", type="primary", key="send", disabled=bool(blockers)):
                with st.spinner("Sending to the test contacts…"):
                    counts = actions.send(store, run, settings, config, echo=lambda *a, **k: None)
                sent = ", ".join(f"{n} {ch.replace('_', ' ')}" for ch, n in counts.items() if n) or "nothing due"
                st.success(f"Sent to the test contacts: {sent}.")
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
            card("Messages sent", ", ".join(f"{n} {ch.replace('_', ' ')}" for ch, n in s["sent_by_channel"].items()))
        with st.expander("Technical details"):
            secs = {STAGE_NAMES.get(k.removeprefix("seconds_"), k.removeprefix("seconds_")): v
                    for k, v in run.counters.items() if k.startswith("seconds_")}
            if secs:
                st.markdown("**Seconds per stage**")
                st.bar_chart(pd.Series(secs), color="#2563EB")
            c = run.counters
            st.caption(f"Google Places calls: {int(c.get('places_calls', 0))}. Web searches: "
                       f"{int(c.get('serper_calls', 0))}. Pages read: {int(c.get('pages_fetched', 0))}. "
                       f"AI tokens in/out: {int(c.get('llm_input_tokens', 0))}/{int(c.get('llm_output_tokens', 0))}.")
