# BD Agent — Design (v2)

**Date:** 2026-12-04
**For:** Human Archive BD Intern Assessment — industry **Repair & Servicing**, cities **Delhi NCR, Hyderabad**
**Approach:** standalone open-source Python agent (cut-down Option 3) + two optional extras (`--voice-note`, `--handoff callflow`)
**Builder:** Claude (code); the candidate owns keys, the hand-check of 50 rows, the demo recording and the final write-up.
**Decided via:** design conversation + a 4-role local council (saved at `.claude/council-cache/local-council-1796368353.md`).

---

## 1. Intent

Human Archive will rerun this agent for other industries and cities. Their two stated tests:
1. *"If we gave your agent to someone else on Monday morning, could they run it for a new industry without asking you a single question?"*
2. *"One invented name hurts more than ten missing ones."*

So the agent is judged first on **how easily a stranger can run it** and **how checkable every fact is**, and only then on reach. The design wins on those two, and stands out by **proving** them (a recorded fresh-clone rerun on a second industry, an Evidence tab, honest stats) rather than by adding channels. The WhatsApp voice note and the CallFlow AI call are bonuses that show channel creativity without becoming dependencies.

## 2. Goals, non-goals, anti-goals

**Goals**
- `industry + city` → a checked, ranked 50-row Google Sheet with an Evidence tab, using **2 keys** (an LLM key + Google Places key) plus a Google service account for the Sheet.
- Send the first email (Gmail) and LinkedIn DM (Unipile), and follow up, to the operator's own test contacts by default.
- A new industry needs no code change: the agent writes an editable profile and stops for review.
- `bdagent doctor` tells a new operator exactly what is missing and how to get it.
- `bdagent stats` produces the write-up's numbers.
- Two optional extras, each one file behind one flag, skipped cleanly when their keys are absent.

**Non-goals**
- No web UI, no CRM, no inbox, no multi-user.
- No changes to CallFlow's code.
- No Justdial scraping, no self-hosted SMTP probing, no Playwright LinkedIn fallback, no MP4 rendering, no sheet-edit sync-back.
- No sending to real businesses during the assessment.
- Not built in n8n / Zapier / Make (see §11).

**Anti-goals (failure even if it "works")**
- Any invented company or person in the sheet or spoken in a voice note.
- An accidental message to a real business (by the candidate or by a grader rerunning it).
- A grader stuck at setup.
- The extras eating the time meant for the core and the 50-row check.

## 3. Constraints

- 5 calendar days. Claude builds (~6–8 h of build work); the candidate's time goes to keys (~1–2 h), the 50-row hand check (~2–4 h), the demo and the write-up.
- India; Delhi NCR + Hyderabad.
- Brief ground rule: outreach only to the candidate's own (or a friend's) email/LinkedIn/phone.
- Keys never committed.
- Sending limits (vendor-reported): LinkedIn ≤ 15 invites/day on an established account; email: SPF/DKIM via Gmail, low volume, plain text.
- WhatsApp: the official API can't send a voice note as a cold first message; unofficial gateways can but break WhatsApp's terms.
- India rules to name in the write-up: DPDP Act 2023 (main duties from ~May 2027), TRAI commercial-communication rules for promotional/AI calls.

## 4. Approaches considered

| # | Approach | Verdict |
|---|---|---|
| 1 | Everything inside CallFlow as an Outreach tab | **Rejected (council 4/4):** graders can't own or rerun it; exposes a multi-tenant system and private code; 2–3 days |
| 2 | Separate agent; CallFlow sends WhatsApp/call/email (needs a CallFlow change) | **Rejected:** two systems to understand; changes a live product for a demo |
| 3 | **Cut-down standalone agent + optional extras; CallFlow only via its existing `/v1` API** | **Chosen** |

## 5. Capability tiers (the README opens with this)

| Tier | Needs | You get |
|---|---|---|
| **0** | `ANTHROPIC_API_KEY` *or* `GEMINI_API_KEY`, `GOOGLE_PLACES_API_KEY`, Google service-account JSON | Checked, ranked 50-row Sheet + Evidence tab + CSV |
| **0+** (optional) | `SERPER_API_KEY` | Better contact finding (LinkedIn via Google search, job-ad signals) |
| **1** | Gmail OAuth (`credentials.json`) + `TEST_EMAIL` | Email send + follow-ups |
| **2** | `UNIPILE_API_KEY` + `UNIPILE_ACCOUNT_ID` + `TEST_LINKEDIN_URL` | LinkedIn invite + DM |
| **A** | `WASENDER_API_KEY` (separate number) + `TEST_PHONE` + `--voice-note` | AI voice note on WhatsApp to your own phone |
| **B** | `CALLFLOW_API_KEY` + `CALLFLOW_CAMPAIGN_ID` + `TEST_PHONE` + `--handoff callflow` | Day-2 AI call to your own phone |

Without Serper the agent still runs: contact finding uses the website and MCA pages only, and says so in `doctor`.

## 6. Commands (kept to what a stranger needs)

```
bdagent doctor                                   # what's configured, what's missing, how to get it
bdagent run  --industry "repair and servicing" --city "Hyderabad" [--target 50]
             [--send] [--voice-note] [--handoff callflow] [--live]
bdagent followup [--simulate-days N]             # send what's due, detect replies, stop sequences
bdagent stats [--run ID]                         # run time, API calls, cost, right/fixed/removed
bdagent profile --industry "dental labs"         # write a profile, print a summary, stop for review
```
`run` without `--send` stops after the Sheet. `--live` (real recipients) needs a typed confirmation and is **refused** if any `TEST_*` value is missing — it never falls through to real recipients by accident. Internally the pipeline has stages that resume from SQLite, but they are not separate commands.

## 7. Pipeline

```
profile → discover → enrich → contacts → verify → rank → sheet ──► (with --send) draft → review → send → followup
                                                                         │
                                                       extras: voice note (A), CallFlow call (B)
```

### 7.0 Industry profile
- `profiles/<slug>.yaml`, LLM-written on first use of an industry, then **printed as a summary and paused for review** (`--yes` to skip).
- Contents: sub-types + weights; 25–40 search query templates; localities per city; hands-on tasks per sub-type; decision-maker titles by business size; positive/negative keywords; message angle; language per city for the voice note.
- Shipped: `repair-and-servicing.yaml` (hand-reviewed) and one second sample (e.g. `diagnostic-labs.yaml`) so a new operator can see what good looks like.

### 7.1 Discover
- **Google Places API (New) Text Search** over profile queries × localities. Keep place ID, name, address, phone, website, rating, review count, types.
- **Chain detection:** same brand/domain at ≥ 2 place IDs → `num_sites`; plus a "locations / store locator" page found during enrich.
- Dedupe by place ID → phone → domain → fuzzy name + locality.
- Drop by negative keywords and non-matching place types.
- Target pool: ~150–250 candidates for 50 final rows.
- Optional paid swap-in noted in README: Apify Maps actor (not built).

### 7.2 Enrich
- Fetch home / about / contact / team / locations pages with httpx (no browser). Store every page's text in a `pages` cache (URL, fetch time, text) — the verifier reads this.
- LLM **extracts only from cached text** into `{value, source_url, quote}` fields: services → hands-on tasks; branches; team-size clues; founder/owner names and titles; emails; phones; legal company name (footer / policies).
- **Signals (with Serper):** job ads (`site:naukri.com "<company>" technician`), new branch. Used in score and worker estimate.
- **Worker estimate** = sites × per-site technicians (job ads → page evidence → sub-type default), with the method string stored.

### 7.3 Contacts (fallback chain)
1. **MCA filings** via public Zauba Corp / Tofler pages, looked up by legal company name → directors. Best effort: if the site blocks direct fetches, use Serper results for `site:zaubacorp.com "<company>"` and fetch only the matching page; if both fail, move to the next source.
2. Website team/about page names.
3. **LinkedIn via Google search** (Serper): `site:linkedin.com/in "<company>" (founder OR owner OR director OR operations)`. No LinkedIn login for search.
4. Google Maps owner-reply name.
- Primary = most senior title in the profile list; backup = next person.
- **Email:** address on the site → pattern guess (`first@`, `first.last@`) kept only if the domain has MX records → otherwise generic `info@`/`contact@`, marked generic. (Hunter as optional paid step, not required.)

### 7.4 Verify (rule-based gate — the core of test #2)
- Every extracted field's `quote` must appear (normalised, rapidfuzz partial ratio ≥ 90) in the cached text of its `source_url`, else the field is dropped.
- Business is real if it has a Places ID, or a working website naming it and its city.
- Person confidence: **verified** (name in ≥ 2 independent sources, e.g. MCA + LinkedIn, website + LinkedIn), **single-source** (kept, flagged), else dropped.
- LinkedIn URL must resolve and its page title must contain the name.
- Row status: `verified`, `needs_review`, `rejected` (+ reason). Only `verified`/`single-source` rows can enter the top 50.

### 7.5 Rank
Weights live in the profile; defaults:
```
score = 0.30·sites(log) + 0.25·hands-on skill + 0.20·size (reviews / worker estimate)
      + 0.15·fast-yes (owner-run, verified decision-maker) + 0.10·contactability
      − penalties (negative keywords, single-source contact)
```
Priority: High = top 15 with a verified contact; Medium = next 20; Low = rest. "Why this company" is written by the LLM from the score breakdown and verified facts only.

### 7.6 Sheet
gspread + service account, one spreadsheet per run (shared to `SHEET_SHARE_EMAIL`):
- **Top 50** — the brief's columns in its order: Rank, Company name + website, Type of business, City and number of sites, Approx. hands-on workers (+ method), Hands-on work we could record, Why this company, Person to contact, Backup contact, Source, First channel, Opening email / DM, Priority, Checked by you (default "No"), Edited by hand (default "No").
- **Evidence** — every field: value, source URL, quote, fetched at.
- **Needs review** and **Rejected** (with reasons).
- **Outreach log** — every send, follow-up, reply, extra.
- Also `output/<run>/top50.csv` and `run.log`.

### 7.7 Draft and review (with `--send`)
- First channel: verified personal email → Email; else verified LinkedIn → LinkedIn; else phone (→ voice note if extra A is on). Chains with a verified senior contact get email + LinkedIn.
- LLM writes: email (~5 lines, plain text, no links, opt-out line) and LinkedIn invite note (≤ 300 chars) + DM, from verified facts and the profile's angle. Sender organisation comes from `SENDER_ORG` (default a neutral placeholder) so it never claims to speak for a company that hasn't authorised it.
- `review`: terminal walk-through (approve / edit / skip); `--auto-approve` skips it.

### 7.8 Send
- **Safe mode (default):** every recipient is rewritten to `TEST_EMAIL` / `TEST_LINKEDIN_URL` / `TEST_PHONE`; both the real target and the actual recipient are logged.
- **Email:** Gmail API, operator's account, ≤ 30/day, random gaps.
- **LinkedIn:** Unipile API — invite with note; DM once connected. ≤ 15 invites/day, ≤ 40 messages/day, working hours, random gaps.
- **Suppression list** across runs: bounces, opt-outs, "not interested".

### 7.9 Follow-up
| Day | Action |
|---|---|
| 0 | Email + LinkedIn invite (and voice note if A is on) |
| 2 | CallFlow AI call if B is on and no reply |
| 3 | Email bump in the same thread |
| 6 | LinkedIn DM if accepted |
| 10 | Final email, then stop |

Stop on any reply on any channel, bounce, opt-out, LinkedIn decline, CallFlow disposition, or after the last step. `followup` is run daily (cron / Task Scheduler / manual); `--simulate-days N` moves the clock for the demo.

## 8. Extra A — `--voice-note`

- **Only for contacts whose name is verified by 2 sources** (a wrong name read aloud is worse than a wrong cell).
- **Script** (LLM, ≤ 60 words, verified facts only, language from the profile): **first sentence discloses AI** — e.g. *"Namaste {name} ji, yeh ek AI voice note hai {SENDER_NAME} ki taraf se, {SENDER_ORG} ke liye."* Then the ask in plain words, the "paid for recorded hours, work continues as normal, workers filmed only with their consent" line, and one clear ask (reply).
- **Speech:** `edge-tts` (free; hi-IN, te-IN, en-IN voices). One engine only.
- **Encode:** ffmpeg → OGG/Opus mono (the only format WhatsApp shows as a voice-note bubble). Saved to `output/<run>/voice/<id>.ogg` for review.
- **Send:** WaSender API on a **separate number, not CallFlow's**, only ever to `TEST_PHONE` (hard-coded lock: this extra refuses `--live`), audio sent as a voice note, then a 1–2 line text with a summary and "reply STOP".
- **Hosting the audio:** WaSender needs a direct public URL (Google Drive share links are not direct, so not used). Order: WaSender's own media upload if its API offers one (builder checks) → an S3-compatible bucket from `.env` (Cloudflare R2 free tier suggested), with an unguessable key.
- **Write-up:** explains the production route — official WhatsApp API with a video-header template, then the real voice note inside the 24-hour window after a reply — and why the demo uses the unofficial gateway only to the candidate's own phone.

## 9. Extra B — `--handoff callflow`

- **No CallFlow code changes.** Uses the existing public API: `POST /v1/campaigns/{id}/leads` (with `idempotencyKey = "<business_id>-callflow-1"`) and `GET /v1/leads/{leadId}/result`.
- **Separate demo workspace** in CallFlow with its own API key; nothing mixes with paying customers; purge after grading.
- One-time manual setup (documented): a RUNNING voice campaign whose Hindi/English script explains the deployment, asks for a callback time, and starts with AI disclosure.
- Triggered at day 2 for High/Medium leads with no reply; phone always rewritten to `TEST_PHONE`.
- `followup` polls the result and writes disposition + extracted callback time to the Outreach log.
- Write-up notes TRAI rules: real use needs a registered telemarketing route and a do-not-disturb check (a `dnd_check` stub exists and returns "unknown").
- If the keys are missing, `doctor` shows it and the step is skipped with one log line.

## 10. The stand-out proof

1. **`bdagent doctor`** — a table of every capability: configured or not, the exact missing env var, and a link to get it.
2. **`bdagent stats`** — run time, API calls and estimated cost per run, rows right first time / fixed / removed (fed by the candidate marking "Checked by you" / "Edited by hand" and a `stats --pull-checks` read of those two columns).
3. **A finished sample run committed** in `samples/repair-hyderabad/` (CSV, Evidence export, run log, one sample `.ogg`) so graders can see the output without running anything.
4. **`--offline` mode** replays the sample's cached pages so the pipeline runs with zero keys.
5. **Recorded fresh-clone rerun:** a short screen recording (or a section of the demo) of a clean clone following only the README, running Tier 0 for a second industry and city (e.g. diagnostic labs, Pune) — the graders' Monday test, done.
6. **Errors that say what to do:** every failure names the stage, the business, the URL, and the command to retry.

## 11. Do we need n8n / Zapier / Make? — No

- **Rerunnability:** a Python repo is one `git clone` + `pip install`; n8n needs a server and imported credentials; Zapier/Make are paid accounts the graders would have to recreate.
- **The hard parts are code-shaped:** the quote-in-page verifier, dedupe, scoring and the MCA/LinkedIn fallback chain are loops and string matching that are clumsy and hard to test as no-code nodes.
- **Cost:** Zapier/Make charge per task; a 250-candidate run with several lookups each burns through free tiers.
- **Scheduling** (the one thing they're good at) is covered by a cron / Task Scheduler line or a GitHub Actions schedule for `bdagent followup`.
- Optional later idea, not built: an n8n workflow that calls `bdagent run` via a webhook, for non-technical teammates.

## 12. Data model (SQLite, one file)

`runs`, `businesses` (incl. score breakdown, status, reject reason), `evidence` (field, value, source_url, quote, verified), `pages` (url, fetched_at, text), `contacts` (role, name, title, linkedin, email + status, phone, confidence, sources), `messages` (channel, step, draft, approved, sent_at, real_recipient, actual_recipient, external_id), `events` (sent/reply/bounce/accept/optout/voice_note/callflow_result), `suppression`.

## 13. Project shape

```
bd-agent/
  README.md          # tiers table first; 5-minute Tier 0; "run a new industry"; extras
  COMPLIANCE.md      # each channel: terms/regulatory status, safe default, production route
  .env.example       # every key, commented with where to get it
  config.yaml        # caps, follow-up days, defaults
  profiles/  repair-and-servicing.yaml  diagnostic-labs.yaml
  samples/   repair-hyderabad/...
  bdagent/
    cli.py  doctor.py  stats.py  pipeline.py  db.py  models.py  llm.py
    profile.py discover.py enrich.py contacts.py verify.py rank.py sheet.py
    draft.py review.py followup.py safety.py
    sources/  places.py search.py mca.py web.py email_finder.py
    send/     gmail.py unipile.py
    extras/   voice_note.py callflow.py
  notebooks/tier0_colab.ipynb   # Tier 0 only (discovery → sheet), tested
  tests/     verify, dedupe, scoring, follow-up stop rules, safe-mode lock, profile parsing
```
Stack: Python 3.12, typer, httpx, pydantic, sqlite3, rapidfuzz, gspread, google-api-python-client, anthropic / google-genai, edge-tts (extra A), ffmpeg (extra A only).

## 14. Demo video plan (≤ 2 min)

- 0:00–0:15 — `bdagent doctor`, then `bdagent run … --send` (sped up).
- 0:15–0:45 — the Sheet: Top 50, one row's Evidence links clicked through.
- 0:45–1:20 — `review` approve → email lands in own inbox → LinkedIn DM arrives on own/friend account. *(the brief's required part)*
- 1:20–1:40 — bonus: voice note plays on own WhatsApp; `followup --simulate-days 2` → CallFlow call rings own phone.
- 1:40–2:00 — fresh-clone rerun on a second industry/city producing a sheet.

## 15. Calls made by the designer (check these)

- LLM: Claude if its key is set, else Gemini.
- LinkedIn: Unipile only.
- Email: Gmail API on the operator's account; no custom sending domain.
- Voice: edge-tts only; audio hosted via WaSender upload or an R2/S3 bucket.
- Second sample profile: diagnostic labs; second rerun city: Pune.
- Follow-up days 0 / 2 / 3 / 6 / 10.
- Candidate pool 150–250.

## 16. Left to the builder

Locality lists, fuzzy thresholds, retry/backoff, prompt wording, Colab notebook layout, exact `doctor` table format.
