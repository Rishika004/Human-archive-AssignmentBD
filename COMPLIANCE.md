# Compliance notes

This is not legal advice. It records what the agent does by default and what a production rollout would need. The safe default for every channel is the same: **nothing reaches a real business unless you pass `--live` and type the confirmation**. In safe mode every message is rewritten to your own `TEST_*` contacts.

| Channel | Demo (safe mode) | Production route | Notes |
|---|---|---|---|
| **Email** (Gmail API) | Sent to `TEST_EMAIL`; real address logged only | Your own domain with SPF/DKIM/DMARC, warmed up; ≤ 30/day per inbox | Every first email ends with an opt-out line. Bounces are added to suppression and never mailed again. No tracking pixels, no links. |
| **LinkedIn** (Unipile) | Invite/DM to `TEST_LINKEDIN_URL` | Same, at human pace: ≤ 15 invites, ≤ 40 messages a day | Automating LinkedIn is against LinkedIn's User Agreement and can restrict the account. Use your own account, low volume, and a real person behind every reply. |
| **WhatsApp voice note** (Extra A) | WaSender, from a **separate** number, **only** to `TEST_PHONE`; `--live` always refused | **Official WhatsApp Business API** (e.g. through a BSP): an approved marketing template with a short video header for the first touch; the personalised voice note only inside the 24-hour window after the business replies | Unofficial gateways break WhatsApp's terms and get numbers banned, so they are used only for the demo to your own phone. The voice note's first sentence says it is an AI voice note and who it is from. It also says workers are filmed only with their own consent. |
| **AI phone call** (Extra B, CallFlow) | Separate demo workspace; phone rewritten to `TEST_PHONE` | A registered telemarketing route under **TRAI** rules (TCCCPR 2018: DLT registration, header/template, calling hours) and a DND/NCPR scrub before every call | `dnd_check()` is a stub that returns `"unknown"`, because there is no public DND API. Check numbers on your operator's DLT portal before any live call. The call script must open with AI disclosure. |

## Personal data (DPDP Act 2023)

- **What is collected:** business listings (Google Places), text of the business's own public web pages, names and titles of people with a business role from public sources (the business's website, LinkedIn search results, and **MCA** company-director records), business emails and phone numbers.
- **Basis:** MCA director data is public under a legal duty (DPDP s.3(c)(ii) excludes personal data made public under a legal obligation). Other names come from pages the person or business published themselves. Only role-related business contact data is kept; no personal social profiles, no home addresses.
- **Minimisation:** the agent stores only what goes into the sheet and its evidence (value, source URL, quote). Pages are cached to make verification and offline replay possible.
- **Accuracy:** no fact without a source and a quote that is checked against the page. Single-source names are labelled "(1 source)". Unverified people are dropped.
- **Retention:** delete `bdagent.db` and `output/` after the campaign (or after grading). Shared sample files contain only public business information.
- **Opt-out and suppression:** any reply stops all automated messages to that business. Bounced addresses go to the suppression list. Add any address or number that asks to stop to suppression before the next run.

## Identity

`SENDER_ORG` defaults to "Your Company". Messages never claim to come from an organisation you are not authorised to represent. Set `SENDER_NAME` and `SENDER_ORG` to your real name and organisation.

## Recording itself

Any filming at a business is done only with the business owner's agreement and **each worker's own consent**. Workers can say no without any effect on them. Customers' faces and personal data are kept out of frame.
