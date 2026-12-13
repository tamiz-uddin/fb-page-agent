# Facebook Page Automation Agent

Answers Messenger messages and Page comments with Claude, hides spam comments,
and answers personal DMs by relationship and mood in Auto mode, and flags sensitive moments for the owner afterwards.

```
Facebook webhook ─▶ /webhook (signature check, 200 at once)
                      └─▶ background: Claude decides reply / hide / escalate / ignore
                                       └─▶ Graph API (skipped while DRY_RUN=true)
```

| File | Purpose |
|---|---|
| `app.py` | Webhook server (FastAPI): verification, signature check, event routing |
| `agent.py` | One LLM call per event (Claude or OpenAI-compatible), returns a structured decision |
| `fb_client.py` | Graph API calls: send message, reply to comment, hide comment |
| `knowledge.md` | Your Page's facts. The agent answers only from this |
| `config.py` / `.env.example` | Settings from environment variables |
| `test_app.py` | Offline tests (no real Claude or Facebook calls) |

## Setup

1. Install:
   ```bash
   python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
   ```
2. Pick the LLM in `.env`:
   - Claude: `LLM_PROVIDER=anthropic` and `ANTHROPIC_API_KEY` (or `ant auth login`).
   - Any OpenAI-compatible API (OpenAI, OpenRouter, Groq, Ollama, ...):
     `LLM_PROVIDER=openai`, `OPENAI_API_KEY`, `OPENAI_MODEL`, and
     `OPENAI_BASE_URL` (empty for OpenAI itself). If the provider rejects JSON
     mode, set `OPENAI_JSON_MODE=false`; the reply is still validated.
   Messages and comments from your Page are sent to whichever provider you pick,
   so check where it stores and processes data.
3. `cp .env.example .env` and fill in the values (App secret, a verify token
   you choose, Page access token, Page ID). Keep `DRY_RUN=true` at first.
4. Fill in `knowledge.md`.
5. Run the server and expose it over HTTPS (for local testing, ngrok):
   ```bash
   .venv/bin/uvicorn app:app --port 8000
   ngrok http 8000
   ```
6. In the Meta app: Use cases > Messenger > Messenger API Settings >
   Configure webhooks. Callback URL `https://<ngrok-host>/webhook`, Verify token
   = `FB_VERIFY_TOKEN`. Then subscribe the Page to the `messages` and `feed`
   fields.
7. Send a message or comment from an account that has a role on the app. Check
   the log for the decision. When the decisions look right, set `DRY_RUN=false`.

## Behaviour and safety

- Requests without a valid `X-Hub-Signature-256` are rejected.
- Retries from Meta are de-duplicated (in memory; resets on restart).
- The Page's own comments and Messenger echoes are ignored, so it never replies to itself.
- The model only picks one of four actions; the code carries them out. Hide is
  reversible (it does not delete).
- Logs record ids and decisions, not message text.
- Any Claude error, refusal or unclear case becomes `escalate`.
- The Page access token is sent in the POST body, never in a URL.

## Personal mode (act as you, not as a business)

Set **scope = "Personal account"** on the Training page. The agent then writes
as you, to friends, family and your partner: casual, in your own style, never
like an assistant. Plans, money, arguments, bad news and "is this really
you?" always come to you. Three things make it sound like you:

1. **About you** (`knowledge.md`, read as `<about_the_owner>`): who you are,
   the people in your life and what to call them, your rules. Never invented.
2. **Your voice**: import past chats on the Training page ("Import past chats":
   one message per line, `them:` / `me:`, or a JSON list) and/or reply to a few
   messages yourself — every reply you send becomes a style example. "Learn now"
   rebuilds the style profile from them (also automatic every 10 new replies).
   There is also a built-in **pretraining pack** (`pretraining.md`, editable on the
   Training page): relationship playbooks (friend, girlfriend, bhai/bon, elders,
   colleagues), Bangla/Banglish/English matching, light-flirt boundaries and
   conversation-craft guidance. It is sent with every personal-mode message;
   your voice profile and examples decide the exact wording.
3. **Per-person memory**: after each DM exchange the agent refreshes what it
   remembers about that person (edit/delete on the People page).

A business Page instead? Keep scope "conversation"/"business" and copy
`knowledge.business.example.md` over `knowledge.md`.

## Advanced features

- **Auto-reply guarantee** (personal DMs): in **Auto** mode every genuine
  message gets a sent reply, based on the stored relationship and the mood
  of the message, which changes dynamically — partner questions about sex,
  marriage, feelings or the future get a warm, intimate answer (playful or
  serious matching their mood; marriage/future affectionate and
  non-committal, flagged for you afterwards, never a promise), a close
  friend's very personal question gets banter/honest teasing or supportive
  listening by mood, family/elder sensitive questions get a respectful
  warm answer, and an unknown person's sensitive question gets a polite
  light bridge. No ignore, no escalate, no deflection ("needs you" / "ei
  bepare kotha bolte parbo na"): trust rules (including topics learned from
  your edits), low confidence, the hourly limit and a self-check hold no
  longer block a personal DM in Auto mode (the self-check may still revise
  once; the best version sends), and a provider refusal/error retries once
  then sends a deterministic relation/mood-aware reply. The old **Always
  reply** switch (Settings > Assistant, or `ALWAYS_REPLY_ENABLED=true`) is
  now redundant in Auto mode; it only extends the same guarantee into
  **Review-first** mode (send without waiting for approval there too).
  Still respected, because you set them: per-person pause and Dry run
  (which previews the guaranteed reply but never sends). Spam/scam is
  still not answered, and comments/business scopes keep professional
  escalation. Hard boundaries stay: sexual/flirty matching only with a
  person stored as your partner **and** marked adult (18+) in People
  notes/tags, matching their level (otherwise a warm non-sexual answer;
  never minors, never non-consensual), money/plans/commitments get a
  non-committal reply + follow-up flag for you (never a promise), crisis
  gets a caring reply encouraging real help, illegal requests are
  deflected, and it never claims to be human. Try it in the Playground,
  which previews the Auto guarantee.
- **Per-person pause**: People page > Pause 8h/24h — that person's messages become
  your drafts until you resume (stored as `contacts.paused_until`).
- **Reply timing** (Settings > Reply timing): a human-like read/think/type
  delay with "seen" and "typing...", hard-capped at **30 seconds** from the
  message arriving — decision time counts against the cap, legacy settings
  above 30 s are clamped at runtime, and sleep hours no longer hold an
  auto-reply back (they only defer proactive follow-up drafts).
- **Learns from your edits**: topics you keep rewriting automatically switch to
  "always ask you" (`autonomy.learn_from_edits`, runs after each of your replies).
  A learned topic still cannot hold a personal DM in Auto mode (see the
  Auto-reply guarantee); it applies in Review-first with Always reply off,
  and to comments/business.
- **Follow-up tracker**: `GET /api/followups` + an Overview card — holding replies
  where you still owe someone an answer.
- **Proactive suggestions**: `GET /api/proactive` scans remembered facts (birthdays,
  promises, long silence) and drafts messages; accepting one creates a draft in
  the Inbox — nothing is ever sent automatically.
- **Memory 2.0** (optional, off by default; Settings > Assistant > Memory 2.0):
  facts become structured (kind, the date they are about, a follow-up due time,
  confidence, lifecycle) — "20 tarikh exam" and "kal interview" resolve to real
  dates in `AGENT_TIMEZONE`, corrections supersede the old fact, and due
  promises/open loops become follow-up **drafts** in the Inbox (hourly check;
  paused people and sleep hours defer; never auto-sent). The prompt gets the
  facts most relevant to the incoming message plus nicknames/jokes and loops
  due within a week; low-confidence facts are never asserted; messages that
  reference the past ("ager bar bolchili…") recall matching old exchanges.
  People page groups facts by kind with edit/dismiss/delete. Off = today's
  simple memory, unchanged. See `ROADMAP.md` Phase 2.
- **Shadow mode**: `GET /api/shadow` + Overview card — dry-run proposals vs what you
  actually sent (the proposal is kept on the event as `draft`).
  `GET /api/shadow/export` turns owner-edited and critic-revised pairs into
  candidate eval scenarios for review (roadmap 3.4).
- **Self-check critic** (optional, off by default; Settings > Assistant >
  Self-check before sending): before a reply auto-sends (personal DMs by
  default; scope and daily checking-model cap configurable, `CRITIC_*` in
  .env as fallback), free deterministic checks catch repeated questions,
  tui/tumi/apni register slips, length/question-count problems,
  assistant-speak, plan/money commitments and contradictions with Memory
  2.0 facts. Flagged or medium-confidence drafts get one LLM check that may
  revise once (original kept as `draft`, "Revised by critic" badge in
  Activity) or hold the reply for you; commitments always wait for you and
  are never revised-and-sent. Verdict/flag codes are stored on the event
  (migration `0015`, no message content); Overview shows the 24 h catch
  rate. Off = today's behaviour, unchanged. See `ROADMAP.md` Phase 3.
- **Per-relationship voice**: voice examples are matched to the sender's marked
  relationship (partner/family/friend/...) so tone fits the person.
- **Non-text messages**: voice notes, images, stickers become `[voice message]` etc.
  placeholders and get a natural reaction instead of silence.
- **Voice/image understanding** (optional, off by default; Settings > AI > Voice & images):
  voice notes are transcribed via an OpenAI-compatible `/audio/transcriptions` endpoint
  (own key/model, `TRANSCRIBE_*` in .env) and images described by the chat model if it is
  vision-capable, before the agent replies. With Mistral as the chat provider, the
  **Use Mistral for both** button sets Voxtral (`voxtral-mini-latest`) transcription reusing
  your saved Mistral key (never sent to any other host) and image understanding via your
  Mistral chat model (Magistral/Mistral Small/Pixtral are vision-capable). Only the transcript/description text is stored
  on the event (shown in Inbox/Activity, used by memory, purged with retention); media
  bytes are never stored. Any failure falls back to the placeholder. See `ROADMAP.md`.
- **Evals**: `python -m evals.run --fake` checks the harness offline; `python -m evals.run`
  scores the configured model on ~69 conversation scenarios (incl. seeded critic catches, tag `critic`) (see `fb_agent/evals/README.md`).
- **Group threads**: replies in Messenger groups go to the thread (`events.thread_id`).
- **Instagram** (optional): set `IG_USER_ID` to enable the Instagram connector
  (DMs + comment replies; hiding is not supported by the API).
- **Plans**: see Dashboard > Plans.

## Dashboard

A real-time web dashboard is served at `/` by the same server:

- **Overview**: events in the last 24 hours, share handled by the agent, response time, and an hourly chart.
- **Inbox**: escalations, drafts and failed actions. Open one to approve, edit and send a reply, hide a comment, or mark it resolved.
- **Activity**: searchable history of every message and comment.
- **Knowledge**: edit `knowledge.md` in the browser.
- **Playground**: try a message without posting anything.
- **Plans**: state a goal; the LLM drafts ordered steps (reply/hide/resolve open items, draft a
  post) and you run, edit or skip each step yourself — nothing executes unattended.
- **Settings**: switch between *Auto-reply*, *Review first* and *Dry run*, and check token and webhook health.

New events appear live through a Server-Sent Events stream at `/api/stream`.

Local development:

```bash
.venv/bin/python auth.py hash          # paste the printed line into .env
cd ../web && npm install && npm run build
cd ../fb_agent && .venv/bin/uvicorn app:app --port 8000
```

For front-end work, run `npm run dev` in `web/`. It proxies `/api` to port 8000. Set `COOKIE_SECURE=false` in `.env` when you sign in over plain `http://`.

Local runs need no proxy-header flags: uvicorn sees the real peer address, which is what the login lockout keys on. Behind a reverse proxy, only trust `X-Forwarded-For` from that proxy (never `--forwarded-allow-ips='*'`) and have the proxy overwrite the header — see `DEPLOY.md`. Set `AGENT_TIMEZONE` (default `Asia/Dhaka`) in `.env` for the timezone times are shown/reasoned about in.

To deploy to a VPS with HTTPS, see [DEPLOY.md](../DEPLOY.md).

## Tests

```bash
.venv/bin/python -m pytest -q
```
