# Human Archive Outreach Agent

Give it an **industry** and a **city**. It finds real businesses there, checks every fact against the page it came from, finds the person who can say yes (plus a backup), ranks them, and writes a 50-row Google Sheet with an Evidence tab. With `--send` it also sends the first email and LinkedIn message and the follow-ups. In safe mode, which is the default, those go **to your own test contacts**.

> **No invented names.** Every person, number and claim in the sheet carries a source URL and an exact quote. A rule-based checker (no AI) confirms that quote is really on that page. A person is marked *verified* only when two different kinds of source name them, for example the company register plus LinkedIn. Anything that fails the check is dropped, not guessed.

## What you need (capability tiers)

| Tier | Needs | You get |
|---|---|---|
| **0** | `ANTHROPIC_API_KEY` *or* `GEMINI_API_KEY`, plus `GOOGLE_PLACES_API_KEY` (and optionally a Google service-account JSON for the Sheet) | A checked, ranked 50-row list with an Evidence tab, as a Google Sheet or CSV |
| **0+** (optional) | `SERPER_API_KEY` | Better contact finding (LinkedIn via Google search, job-ad signals) |
| **1** | Gmail OAuth (`credentials.json`) + `TEST_EMAIL` | Email send + follow-ups |
| **2** | `UNIPILE_API_KEY` + `UNIPILE_DSN` + `UNIPILE_ACCOUNT_ID` + `TEST_LINKEDIN_URL` | LinkedIn invite + DM |
| **A** | `WASENDER_API_KEY` (separate number) + `TEST_PHONE` + ffmpeg + `--voice-note` | An AI voice note on WhatsApp to **your own** phone |
| **B** | `CALLFLOW_API_KEY` + `CALLFLOW_CAMPAIGN_ID` + `TEST_PHONE` + `--handoff callflow` | A day-2 AI phone call to **your own** phone |

`bdagent doctor` shows which tiers work with the keys you have, and exactly how to get each missing one.

## How to run it, step by step

You need **Python 3.12 or newer** and **git**. Keys are never in this repository: you put your own in a local `.env` file, which git ignores.

### 1. Get the code and install

**Windows (PowerShell)**
```powershell
git clone https://github.com/Rishika004/Human-archive-AssignmentBD.git
cd Human-archive-AssignmentBD
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[ui]"
copy .env.example .env
```
If PowerShell blocks `Activate.ps1`, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.

**macOS / Linux**
```bash
git clone https://github.com/Rishika004/Human-archive-AssignmentBD.git
cd Human-archive-AssignmentBD
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e ".[ui]"
cp .env.example .env
```

### 2. Add the minimum keys (Tier 0)

Open `.env` in any editor and fill in:

| Key | Where to get it | Cost |
|---|---|---|
| `GEMINI_API_KEY` (or `ANTHROPIC_API_KEY`) | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) (or [console.anthropic.com](https://console.anthropic.com/settings/keys)) | Gemini has a free tier |
| `GOOGLE_PLACES_API_KEY` | Google Cloud Console: create a project, enable **Places API (New)**, then APIs & Services > Credentials > Create API key | Monthly free credit |
| `SERPER_API_KEY` (recommended) | [serper.dev](https://serper.dev) | 2,500 free searches |

Also set `SENDER_NAME` and `SENDER_ORG` to your own name and organisation.

### 3. Check the setup

```bash
bdagent doctor
```
It lists every capability as ready or missing, with the exact variable to add and where to get it.

### 4. Run it

**From the web screen** (easiest):
```bash
bdagent ui
```
This opens `http://localhost:8501`. Type an industry and one or more cities, press **Start search** and watch the progress. Then:
- **Prospects** shows the ranked list; pick a business to see every fact with its source link and quote.
- **Outreach** shows each first email and LinkedIn note in an editable box. Approve the ones you want, then press **Send approved messages**.
- **Summary** shows the counts, cost and what was sent.

**From the command line:**
```bash
bdagent run --industry "Repair and Servicing" --city "Delhi NCR,Hyderabad"
```
The run prints its **run id** first. A full run for two cities takes about 10 to 15 minutes. If it stops (quota, network), continue with `bdagent run --resume <run_id>`.

### 5. Find the results

Everything is written to `output/<run_id>/`:

| File | What is in it |
|---|---|
| `top_50.csv` | The ranked list with every column from the brief |
| `evidence.csv` | Every fact with its source URL and the exact quote |
| `needs_review.csv` | Businesses with no named decision-maker yet |
| `rejected.csv` | Businesses dropped, with the reason |
| `outreach_log.csv` | Every drafted and sent message |

Import the CSVs into Google Sheets (File > Import), or set up the optional service account below so the agent publishes the Sheet itself.

### 6. Optional: publish straight to Google Sheets

1. In Google Cloud Console, enable the **Google Sheets API** and **Google Drive API**.
2. IAM & Admin > Service accounts > Create; then Keys > Add key > JSON. Save it in the project folder as `service_account.json`.
3. In `.env` set `GOOGLE_SERVICE_ACCOUNT_FILE=service_account.json` and `SHEET_SHARE_EMAIL=` your Google account.
4. If creating a sheet fails with a storage-quota error, make an empty sheet yourself, share it (Editor) with the service account's email, and put its id in `GOOGLE_SHEET_ID`.

### 7. Optional: turn on sending (safe mode)

Safe mode is always on in the web screen: **every message goes to your own test contacts**, never to the businesses. Fill these in `.env` first:
```
TEST_EMAIL=          your own inbox (use a different one from the Gmail you send from, so replies are detected)
TEST_LINKEDIN_URL=   your own or a friend's LinkedIn profile URL
```

**Email (Gmail API):**
1. In Google Cloud Console, enable the **Gmail API**.
2. APIs & Services > OAuth consent screen: choose External and add your Gmail as a test user.
3. Credentials > Create credentials > OAuth client ID > **Desktop app**. Download the JSON as `credentials.json` into the project folder.
4. The first send opens a browser to sign in to Gmail; this creates `token.json`. Both files stay local and are git-ignored.

**LinkedIn (Unipile):**
1. Sign up at [unipile.com](https://www.unipile.com) and connect your LinkedIn account in the dashboard.
2. Copy the API key to `UNIPILE_API_KEY`, the DSN (for example `api8.unipile.com:13851`) to `UNIPILE_DSN`, and the connected account's id to `UNIPILE_ACCOUNT_ID`.

Then send from the web screen (Outreach tab), or from the command line:
```bash
bdagent run --industry "Repair and Servicing" --city "Hyderabad" --send
bdagent followup        # once a day: checks replies and sends the follow-ups that are due
```

### 8. Run the tests

```bash
pip install -e ".[dev]"
pytest
```

## Run a new industry (the Monday test)

```bash
bdagent run --industry "diagnostic labs" --city "Pune"
```
If there is no `profiles/diagnostic-labs.yaml`, the agent writes one. It contains the sub-types, Google Maps search phrases, localities per city, decision-maker titles, the hands-on tasks to film and the words to avoid. The agent prints a summary and **stops** so you can read and edit the file. Then run the same command again with `--yes` to search. Two profiles ship with the repo: `repair-and-servicing` (hand-written) and `diagnostic-labs`.

`bdagent profile --industry "dental labs"` only writes and shows the profile.

## How it works

```
profile → discover → enrich → contacts → verify → rank → sheet → draft → (review → send) → followup
```
| Stage | What happens |
|---|---|
| discover | Google Places Text Search for each locality and search phrase. Branches of a chain are merged (same phone, domain or name) and counted as sites. |
| enrich | Reads the business's own site (home + about/contact/team pages). The LLM may only return facts with an exact quote from those pages. Facts pointing at pages we did not fetch are thrown away. Staff size comes from job ads, then the site, then a per-sub-type default, and the method is shown in the sheet. |
| contacts | People from the website, company directors from the MCA register (via Zauba Corp pages, best effort), and LinkedIn profiles via Google search (Serper). IndiaMART and Justdial are not read: IndiaMART's terms forbid automated retrieval of its listings. Emails are used only when printed on the business's own site (the quote must be on the saved page): the person's address, else the general inbox. Emails are never guessed. Phone numbers come from the Google Maps listing. |
| verify | No AI. Each quote must fuzzy-match (≥ 90) the cached page. A person needs their name inside the quote. A person is verified with two kinds of source, single-source with one, and dropped with none. Businesses without a named person go to **Needs review**, not into the top 50. |
| rank | No AI. A transparent score: sites 0.30, skill 0.25, size 0.20, fast-yes 0.15, contactability 0.10, minus penalties. The breakdown is kept for each row. Priority: High = top 15 with a verified contact, Medium = next 20, Low = the rest. |
| emails (optional) | With `HUNTER_API_KEY`: for ranked rows whose contact has no personal email, best rank first (up to `hunter_max_lookups`, 15), Hunter is asked only for emails it **found** on web pages. An email is kept only if Hunter's name matches the contact and the agent sees the address on one of those pages itself. Free plan: 50 emails a month; when credits run out the agent just stops looking. |
| draft | Email (≤ 5 lines, no links, opt-out line), LinkedIn note (≤ 300 chars), DM and follow-ups, written from **checked facts only**. |

**Speed.** Eight businesses are handled at the same time (`workers` in `config.yaml`), because most of the time is spent waiting on websites and APIs. Candidates are checked best-first (a website, then most reviews) in rounds of `batch_size` (40), and checking stops as soon as enough rows are verified, so the rest of the pool costs nothing. Each site gives the home page plus at most 3 team/about/contact pages. The LLM runs with low thinking (`BDAGENT_GEMINI_THINKING`, default `low`), and the "why" sentence is written in the same call as the drafts.

Every stage skips work already done. If anything stops a run (quota, network), the error names the stage, the business, the URL and the exact command to continue:
```
bdagent run --resume <run_id>
```

## Sending (safe by default)

```bash
bdagent run --industry "Repair and Servicing" --city "Hyderabad" --send
```
After ranking you review each business's first messages in the terminal (`[a]pprove / [e]dit / [s]kip`), or use `--auto-approve`. **Every message goes to `TEST_EMAIL` / `TEST_LINKEDIN_URL`**, and the real address is logged in the Outreach log tab. Use a `TEST_EMAIL` inbox different from the Gmail account you send from, so replies are detected.

- Caps per day: 30 emails, 15 LinkedIn invites, 40 LinkedIn messages (`config.yaml`), with random 20–90 s gaps.
- If the LinkedIn test contact is already a connection, the day-0 invite note is sent as a DM.
- Suppression: bounced addresses are never mailed again; `bdagent suppress <email|url|phone>` adds anyone who asks to stop.

**Follow-ups:** day 0 email + invite → day 2 AI call (Extra B) → day 3 email bump → day 6 LinkedIn DM → day 10 last email. Any reply, bounce, opt-out or call outcome stops that business.
```bash
bdagent followup                    # check replies, stop finished sequences, send what is due
bdagent followup --simulate-days 3  # demo: pretend 3 days have passed
```
Schedule it with cron / Task Scheduler (`bdagent followup` once a day). No n8n or Zapier needed.

**`--live`** sends to the real businesses. It is refused unless every `TEST_*` value is set, and you must type `SEND TO REAL BUSINESSES`. Read [COMPLIANCE.md](COMPLIANCE.md) first.

## Extra A — WhatsApp AI voice note (`--voice-note`)

```bash
bdagent run --industry "Repair and Servicing" --city "Hyderabad" --send --voice-note
```
- Only for contacts **verified by two sources**, so a wrong name is never read aloud. At most 3 per run.
- The first sentence is fixed in code: *"Namaste {name} ji, yeh ek AI voice note hai {SENDER_NAME} ki taraf se, {SENDER_ORG} ke liye."* The note also says workers are filmed only with their own consent. It is 60 words at most.
- Speech uses `edge-tts` (`pip install -e ".[voice]"`) and is converted with ffmpeg to OGG/Opus, saved to `output/<run>/voice/`. It is sent through WaSender **only to `TEST_PHONE`**, followed by a short text with "reply STOP". This extra **refuses `--live`**.
- One-time setup: connect a **separate** WhatsApp number (not your personal or business number) in WaSender and put its key in `WASENDER_API_KEY`.

## Extra B — CallFlow AI call (`--handoff callflow`)

```bash
bdagent run --industry "Repair and Servicing" --city "Hyderabad" --send --handoff callflow
bdagent followup --simulate-days 2
```
On day 2, High and Medium businesses that have not replied are pushed to a CallFlow voice campaign through CallFlow's public API (`POST /v1/campaigns/{id}/leads`, idempotency key `<business_id>-callflow-1`). The phone number is always rewritten to `TEST_PHONE` in safe mode. `followup` polls `GET /v1/leads/{id}/result` and logs the outcome and any callback time.

One-time setup: a **separate demo workspace** in CallFlow, an API key (`CALLFLOW_API_KEY`), and a RUNNING voice campaign (`CALLFLOW_CAMPAIGN_ID`). Its script must open by saying it is an AI calling for `SENDER_ORG`, explain the 1–2 day paid recording, and ask for a callback time. `CALLFLOW_BASE_URL` defaults to `https://api.callflow.ai`.

## Replay a run without keys (`--offline`)

Every web page, search result and LLM answer from a run is cached in SQLite. Export a finished run, then replay it with no keys and no network:
```bash
bdagent export --run <run_id> --out samples/my-run
bdagent run --industry "Repair and Servicing" --city "Hyderabad" --offline --cache-file samples/my-run/cache.json
```

## Numbers for the write-up

```bash
bdagent stats                 # run time, API calls, cost at paid rates (free tiers: usually $0), counts
bdagent stats --pull-checks   # also reads "Checked by you" / "Edited by hand" from the Sheet:
                              # right first time / fixed / removed
```

## All settings (`.env`)

| Variable | What it is |
|---|---|
| `ANTHROPIC_API_KEY` / `GEMINI_API_KEY` | One LLM key. Claude is used if set, else Gemini. |
| `GOOGLE_PLACES_API_KEY` | Google Places API (New). |
| `GOOGLE_SERVICE_ACCOUNT_FILE` | Service-account JSON for publishing the Sheet (Sheets + Drive APIs enabled). |
| `SHEET_SHARE_EMAIL` | Your Google account; the Sheet is shared with it. |
| `GOOGLE_SHEET_ID` | Optional existing sheet to write into. |
| `SERPER_API_KEY` | Google search (LinkedIn people, job ads). Optional. |
| `GMAIL_CREDENTIALS_FILE` / `GMAIL_TOKEN_FILE` | Gmail OAuth client file and the token created at first login. |
| `UNIPILE_API_KEY` / `UNIPILE_DSN` / `UNIPILE_ACCOUNT_ID` | LinkedIn through Unipile. |
| `WASENDER_API_KEY` | Extra A, separate WhatsApp number. |
| `CALLFLOW_API_KEY` / `CALLFLOW_BASE_URL` / `CALLFLOW_CAMPAIGN_ID` | Extra B. |
| `TEST_EMAIL` / `TEST_LINKEDIN_URL` / `TEST_PHONE` | Where every message goes in safe mode. |
| `SENDER_NAME` / `SENDER_ORG` | Who the messages are from. Never claim an organisation you are not authorised to speak for. |
| `DB_PATH` | The SQLite file (default `bdagent.db`). |

Tuning lives in `config.yaml`: daily caps, follow-up days, candidate pool (200), workers (8), batch size (40), verifier threshold (90) and prices for cost estimates. Model names can be overridden with `BDAGENT_CLAUDE_MODEL` / `BDAGENT_GEMINI_MODEL`.

## Free tier vs billed tier

The agent runs on free API tiers, but they limit how big one run can be. Measured on a real run (Repair and Servicing, Hyderabad):

- About **1 in 10 candidates** ends with a checked decision-maker, because small shops rarely name their owner online. So 50 rows need a pool of about 500.
- Each candidate costs about **0.5 LLM calls** (only those with a website), plus about **2 per final row** (the "why" text and drafts). That's about 350 LLM calls and 1,000 Serper searches for 50 rows.

| | Free tier | Billed tier |
|---|---|---|
| LLM (Gemini) | Capped per project **and per model**, and the limits change; see [aistudio.google.com/rate-limit](https://aistudio.google.com/rate-limit). Measured on a new key (Dec 2026): `gemini-3.5-flash` allowed only **20 requests a day**, which is why the default is `gemini-3.5-flash-lite`, which has its own, larger allowance. When a daily limit is hit the agent stops at once and names another model to try; busy-hour "503 high demand" errors are retried. | Much higher limits; a 50-row run finishes in one go |
| Serper | 2,500 searches in total | Pay as you go |
| Hunter (optional) | 50 emails a month (1 credit per email found; none if nothing is found) | Paid plans |
| Google Places | Monthly free credit | Same credit, then pay as you go |

**Fitting a demo inside the free tier**

```bash
# both brief cities, ~20 rows: about 200 candidates, ~140 LLM calls
bdagent run --industry "Repair and Servicing" --city "Delhi NCR,Hyderabad" --target 20 --pool 200
```
- Set `llm_requests_per_minute` in `config.yaml` a little below the per-minute limit on your rate-limit page (for example 8 if it says 10). The agent then spaces out its LLM calls instead of hitting 429 errors.
- If the daily limit runs out, the run stops with `bdagent run --resume <run_id>`. Run that the next day; work already done is kept. Gemini's daily limit resets at midnight Pacific time.
- On a billed key, drop `--target`/`--pool` (defaults: 50 rows, pool 200 per run, raise with `--pool 500`) and set `llm_requests_per_minute: 0`.

## Troubleshooting

Start with `bdagent doctor`. Common cases:
- **"Google Places quota exceeded"**: wait or raise the quota, then `bdagent run --resume <run_id>`.
- **Few contacts found**: add `SERPER_API_KEY`. Small shops often list no owner online; they land in *Needs review* rather than getting a guessed name.
- **Sheet not published**: the CSVs are complete. Fix the service account (or set `GOOGLE_SHEET_ID`) and resume.
- **LinkedIn DM refused**: LinkedIn only allows first messages to connections. The invite goes first, and the DM is sent on day 6 once connected.

Tests: `pip install -e ".[dev]" && pytest`.
