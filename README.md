<div align="center">

# Page Agent

**A self-hosted AI assistant for your Facebook Page.**
It answers Messenger messages and Page comments in your voice, hides spam, drafts posts,
and hands the hard conversations to you.

[Features](#features) · [Screenshots](#screenshots) · [How it works](#how-it-works) · [Quick start](#quick-start) · [Deploy](#deploy) · [Security](#security-and-privacy) · [Licence](#licence)

![Overview dashboard](docs/screenshots/overview.jpg)

</div>

---

## Why

A Facebook Page gets the same questions every day: price, delivery, opening hours, "is this available?".
Page Agent answers them from facts you write once, in the way you write. When it isn't sure, it doesn't
guess. Anything sensitive (refunds, complaints, legal threats, plans, money) is passed to you with a
draft you can send in one click.

It runs on your own server, with your own Meta app and your choice of AI provider.

## Features

### Conversations
- **Messenger and comment replies**: one AI decision per event (reply, hide, escalate or ignore). The model only picks the action; the code carries it out.
- **Three agent modes**: *Auto-reply*, *Review first* (every reply waits for your approval) and *Dry run* (decides, never sends).
- **Spam hiding**: spam and scam comments are hidden, not deleted, so you can undo it.
- **Escalation with a draft**: messages the agent shouldn't answer go to the Inbox, marked *Needs you*, with a suggested reply.
- **Human-like timing**: "seen" and "typing…", always within 30 seconds of the message arriving.
- **Voice notes and images** (optional): transcribed or described before the agent replies. Only the text is kept; the media itself is never stored.
- **Group threads** and an optional **Instagram** connector (DMs and comment replies).

### Sounds like you
- **Training**: pick a scope (*Personal account*, *Business, full conversation* or *Business, questions only*), describe the personality, and add your own rules.
- **Your voice**: every reply you send or rewrite becomes a style example. Past chats can be imported, and a style profile is learned from them.
- **Per-relationship tone**: examples are matched to who is writing (customer, friend, family, partner).
- **Learns from your edits**: topics you keep rewriting switch to "always ask you".

### Memory
- **People**: a profile for everyone who messaged or commented, with a summary, your notes, tags, relationship, and a pause button (8 h / 24 h).
- **Memory 2.0** (optional): structured facts with real dates ("kal interview" becomes an actual date), corrections that replace old facts, and follow-ups that become drafts when they are due.
- **Proactive suggestions**: birthdays, promises and long silences turn into draft messages. Nothing is sent automatically.

### Quality control
- **Knowledge-only answers**: facts (prices, hours, policies) come only from your Knowledge page. *Find gaps* lists the questions it couldn't answer.
- **Self-check critic** (optional): it checks a reply before sending, catching repeated questions, the wrong register (tui / tumi / apni), commitments and contradictions. Then it revises the reply once or holds it for you.
- **Shadow mode**: compares what the agent proposed with what you actually sent.
- **Evals**: about 69 conversation scenarios to score a model before you switch to it (`python -m evals.run`).

### Page management
- **Studio**: the assistant writes three post drafts from a short brief. Nothing is published until you approve it. Posts can be scheduled.
- **Plans**: state a goal ("clear the inbox before the sale starts"). The agent drafts the steps, and you run, edit or skip each one.
- **Page**: recent posts and their comments, with reply and hide actions.
- **Insights**: how the assistant and you are doing, a daily summary, and Knowledge suggestions from questions it could not answer.
- **Telegram approvals** (optional): approve, edit or discard drafts from your phone.

### Operations
- Real-time dashboard (Server-Sent Events), searchable Activity log, `Ctrl K` command palette, dark and light themes.
- Health checks for the token, webhook subscription and AI provider, with a one-click re-check.
- Built-in privacy policy, terms and data-deletion pages, plus the Meta deletion callback, which Meta needs before an app can go live.
- Automatic message retention (30 days by default) and per-person export / forget.

## Screenshots

All screenshots come from a local demo with an invented shop and invented customers.

| | |
|---|---|
| **Inbox**: escalations and drafts waiting for you<br>![Inbox](docs/screenshots/inbox.jpg) | **Activity**: every message and comment, with the agent's decision<br>![Activity](docs/screenshots/activity.jpg) |
| **People**: what the assistant remembers about each person<br>![People](docs/screenshots/people.jpg) | **Studio**: posts written in your voice, published only on approval<br>![Studio](docs/screenshots/studio.jpg) |
| **Plans**: goals broken into steps you run yourself<br>![Plans](docs/screenshots/plans.jpg) | **Training**: scope, personality, rules and voice<br>![Training](docs/screenshots/training.jpg) |
| **Knowledge**: the only source of facts the agent may use<br>![Knowledge](docs/screenshots/knowledge.jpg) | **Sign-in**: single admin account, optional two-factor authentication<br>![Login](docs/screenshots/login.jpg) |

## How it works

```
Messenger / comment
        │
        ▼
Meta webhook ──▶ /webhook ── signature check, 200 at once, de-duplicate
                    │
                    ▼  background job
            context: Knowledge + Training + voice examples + memory of this person
                    │
                    ▼
            AI provider ──▶ decision: reply | hide | escalate | ignore
                    │
                    ▼
            optional self-check ──▶ revise once, or hold for you
                    │
        ┌───────────┴────────────┐
        ▼                        ▼
  Graph API (send / hide)   Inbox + Telegram (needs you)
        │
        ▼
  dashboard updates live (SSE)
```

| Layer | Technology |
|---|---|
| Backend | Python, FastAPI, SQLAlchemy 2, Alembic |
| Database | PostgreSQL (production, `pgvector/pgvector:pg18` image) or SQLite (local) |
| Dashboard | React 19, TypeScript, Vite, Tailwind CSS 4 |
| AI providers | Anthropic (Claude), Mistral, or any OpenAI-compatible API (OpenAI, OpenRouter, Groq, Ollama, …) |
| Messaging | Meta Graph API (Messenger, Page feed, Insights), optional Instagram and Telegram |
| Deploy | Docker Compose, GitHub Actions, HTTPS through Caddy or an existing reverse proxy |

## Repository layout

| Path | What it holds |
|---|---|
| [fb_agent/](fb_agent/) | Backend: webhook, agent, memory, critic, Studio, planner, Telegram bot, tests and evals. See [fb_agent/README.md](fb_agent/README.md) for the full technical reference. |
| [web/](web/) | React dashboard, built into `web/dist` and served by the backend |
| [meta/](meta/) | Meta app setup and App Review guide ([META_SETUP.md](meta/META_SETUP.md)) |
| [DEPLOY.md](DEPLOY.md) | VPS deployment with Docker, HTTPS and GitHub Actions |
| [ROADMAP.md](ROADMAP.md) | Multimodal input, Memory 2.0, self-check and evals |
| `Dockerfile`, `docker-compose.yml`, `Caddyfile` | Container build and production stack |

## Quick start

You need Python 3, Node.js (LTS) and a Meta app with a Facebook Page. Start in dry-run mode: the agent
decides but sends nothing.

```bash
git clone https://github.com/tamiz-uddin/fb-page-agent.git
cd fb-page-agent/fb_agent

python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env              # fill in Meta values; keep DRY_RUN=true
.venv/bin/python auth.py hash     # paste the printed ADMIN_PASSWORD_HASH line into .env

cd ../web && npm ci && npm run build
cd ../fb_agent && .venv/bin/uvicorn app:app --port 8000
```

Open http://localhost:8000 and sign in. Set `COOKIE_SECURE=false` in `.env` while you use plain `http://`.

Then:
1. **Settings → AI model**: choose a provider and add its key.
2. **Knowledge**: write your Page's facts. For a business Page, start from `knowledge.business.example.md`.
3. **Training**: pick the scope and personality.
4. **Playground**: try messages without sending anything.
5. Expose the server over HTTPS (for example with ngrok), point the Meta webhook at `https://<host>/webhook`, and run `python setup_page.py` to subscribe the Page.
6. When the decisions look right, set `DRY_RUN=false`.

The full list of environment variables is in [fb_agent/.env.example](fb_agent/.env.example).

## Deploy

Production runs as two containers (app and PostgreSQL) behind HTTPS. [DEPLOY.md](DEPLOY.md) covers DNS,
the `.env` file, the reverse-proxy settings, first start, updates, backups, and the GitHub Actions
workflow that tests, builds and deploys on demand.

```bash
docker compose up -d --build
docker compose exec app python setup_page.py   # subscribe the Page to webhook fields
```

### Going live on Facebook

Until Meta approves the app, it can only reply to people with a role on the app (admins, developers,
testers). To answer the public, the app needs Business Verification and App Review for
`pages_messaging` and the related Page permissions. [meta/META_SETUP.md](meta/META_SETUP.md) walks through
every step: permissions, test instructions, screencasts and data-handling answers.

## Security and privacy

- Webhook requests without a valid `X-Hub-Signature-256` are rejected.
- One admin account with a hashed password and optional TOTP two-factor authentication. Five failed sign-ins lock that IP out for 15 minutes.
- Secrets stay in `.env` (never committed). The Page token is sent in request bodies, never in URLs.
- Logs record IDs and decisions, not message text.
- Messages are deleted after the retention period. Each person can be exported or forgotten from the People page, and Meta's data-deletion callback is supported.
- Message text is sent to the AI provider you choose. Check where that provider stores and processes data before you use it.
- The agent never claims to be human when someone sincerely asks, never invents prices or policies, and never decides refunds.

The built-in privacy policy and terms are a starting point, not legal advice. Have them checked for your country.

## Tests

```bash
cd fb_agent
.venv/bin/python -m pytest -q        # offline tests, no real AI or Facebook calls
.venv/bin/python -m evals.run --fake # check the eval harness offline
```

CI runs the backend tests and the dashboard build on every deploy.

## Licence

[MIT](LICENSE) © 2026 Tamiz Uddin
