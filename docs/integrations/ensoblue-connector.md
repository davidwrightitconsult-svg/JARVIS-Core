# ENSOBlue connector

Jarvis can answer questions about ENSOBlue (the affiliate-marketing platform) and
propose actions in it. ENSOBlue runs on another server; Jarvis reaches it over HTTP
with a **scoped service token**.

## Safety model

| Layer | What it guarantees |
|---|---|
| ENSOBlue's service token | Can only read data, create **Draft** campaigns, run marketplace syncs and generate ad copy. Deleting, settings, account keys, activating campaigns: refused by ENSOBlue itself. Every call is in ENSOBlue's Settings → Activity. |
| Skill tiers (`jarvis/ensoblue/skills.py`) | READ skills run immediately. APPROVAL skills (create Draft campaign, marketplace sync, AI ad copy) are only **queued**. |
| Approval queue (`jarvis/ensoblue/pending.py`) | A queued action runs once, only when you approve it; unapproved ones expire after 24 h. |
| JARVIS API token | Asking, approving and rejecting are POSTs, so they need `JARVIS_API_TOKEN`. Reads also need it unless `ENSOBLUE_PROTECT_READS=false`. |
| Token budget | ENSOBlue questions use their own daily Claude token pool (`ENSOBLUE_DAILY_TOKEN_BUDGET`), never FRIDAY's. |
| Separation | `jarvis/ensoblue` imports nothing from trading, risk, market, quant, lab or Hermes; a test enforces this. |

## Setup

1. On the ENSOBlue server: `cd frontend && node scripts/create-service-token.mjs`, then
   `systemctl --user restart ensoblue-frontend`. The token is saved to
   `~/.config/ensoblue/jarvis-service-token`.
2. Copy it to this server's `.env` as `ENSOBLUE_API_TOKEN`, and set `ENSOBLUE_URL`
   (e.g. `http://ensoblue-host:3000`). Delete any copied token file afterwards.
3. Restart JARVIS. Check: `curl -H "Authorization: Bearer $JARVIS_API_TOKEN" http://127.0.0.1:8000/api/ensoblue/status`

## Using it

Command box (`POST /api/command`): `ensoblue how are my campaigns doing?`

API (all need `Authorization: Bearer $JARVIS_API_TOKEN`):

| Call | Does |
|---|---|
| `GET /api/ensoblue/status` | connection, ENSOBlue health, each marketplace's sync, pending approvals, token budget |
| `GET /api/ensoblue/skills` | what Jarvis can do, and which need approval |
| `GET /api/ensoblue/summary` | performance summary, no Claude cost |
| `POST /api/ensoblue/ask` `{"question": "..."}` | Claude answers using the skills |
| `GET /api/ensoblue/pending?status=pending` | proposed actions |
| `POST /api/ensoblue/pending/{id}/approve` / `reject` | decide |

## Skills

READ: `ensoblue_status`, `find_products`, `get_product`, `list_campaigns`, `get_campaign`,
`performance_summary`, `marketplace_breakdown` (which marketplace earns the most), `recent_activity`.
APPROVAL: `create_draft_campaign`, `run_marketplace_sync` (one marketplace or all; an approval queued under the old name `run_clickbank_sync` still runs, as a ClickBank sync), `generate_ad_copy` (always in
compliance mode; uses ENSOBlue's AI credits).
