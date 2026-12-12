# Roadmap: making the agent genuinely intelligent

Status: Phase 1 (multimodal) and step 3.1 (eval harness) implemented in the Phase 1 PR;
Phase 2 (Memory 2.0, steps 2.1–2.5 in one PR, behind the off-by-default
`memory2_enabled` setting) implemented in the Phase 2 PR; Phase 3 steps
3.2–3.4 (deterministic + LLM critic, shadow-data eval export, behind the
off-by-default `critic_enabled` setting) implemented in the Phase 3 PR,
stacked on the Phase 2 branch — merge Phase 2 first, then Phase 3. Step
3.5 (judge + candidate mode) remains optional and unbuilt: the judge
already exists as advisory (`evals.run --judge`), and candidate mode stays
off unless eval scores justify ~2× generation cost. Agreed order with the owner
(2026-12-12): **1) multimodal understanding, 2) Memory 2.0, 3) self-check +
evals.** Each phase is split into PR-sized steps that ship alone, behind flags
that default to today's behaviour. Sizes are rough effort (S ≈ an evening,
M ≈ a few focused sessions, L ≈ a week-plus of sessions), not dates.

Where we are: the agent has a good conversation playbook
(`fb_agent/pretraining.md`), per-person summary + facts (`fb_agent/memory.py`),
voice examples with TF-IDF similarity (`fb_agent/voice.py`), trust rules and
learn-from-edits (`fb_agent/autonomy.py`), proactive suggestions
(`fb_agent/proactive.py`) and shadow mode. But it is still a *reply generator*:
it cannot hear or see, its memory is a short summary that forgets, and it sends
its first draft unchecked. The three phases fix exactly those three gaps.

**Sequencing note:** build the eval harness (Phase 3, step 3.1) *first*, before
Phase 1. It is small, and without it "the agent got smarter" is unfalsifiable —
every later step gets a before/after score. Transcripts from Phase 1 then feed
Memory 2.0 (voice notes contain the most personal facts), and the critic in
Phase 3 uses Memory 2.0's structured facts to check replies against reality.

---

## Phase 1 — Multimodal understanding (voice notes + images)

### Goal and outcome

The agent hears voice notes and sees images instead of reacting to placeholders.

- Partner sends a 40-second voice note: *"ajke office e onek chap chilo, matha
  betha kortese…"* → agent replies to the content: *"uff, bujhsi… ekhon bashay
  giye ektu rest nao, cha khaicho?"* — not "likhe pathao" or a generic "accha".
- Friend sends a photo of his new bike → *"arre wah, lal ta nili sesh porjonto!
  kobe ride e jabi amake niye?"* (callback to an earlier conversation).
- Customer sends a screenshot of a broken product → agent reads the error text
  in the image and answers about that specific problem, or escalates with the
  transcript/description attached so the owner sees what it saw.

### Current state

- `fb_agent/connectors/facebook.py::_placeholder` converts attachments to
  `[voice message]`, `[image]`, `[video]`, `[file: name]`, `[sticker]`; the
  attachment `payload.url` is discarded. Instagram reuses the same helper
  (`connectors/instagram.py`). Telegram is approvals-only, no inbound media.
- `Incoming` (`connectors/base.py`) and the `events` table (`db.py`) have no
  attachment fields; `agent.NON_TEXT` teaches the model to react to
  placeholders. Covered by `test_nontext.py`.
- Useful precedent: `profiles.py` already downloads Meta-hosted images safely —
  HTTPS-only host allowlist (`.fbsbx.com`, `.fbcdn.net`, `.facebook.com`),
  streaming size cap, redirect-off-Meta refusal, `trust_env=False`. Reuse this
  pattern, don't reinvent it.
- Provider layer: `ai_provider.py` (Anthropic, or OpenAI-compatible incl.
  Mistral; keys env or encrypted in DB, edited via dashboard `AIProviderCard`).
  `agent.decide()` sends text-only content in both paths.

### Design

**Capture.** Extend `Incoming` with `attachments: list[Attachment]` where
`Attachment = {kind: audio|image|video|file|sticker, url, title}` parsed from
`message.attachments[].payload.url`. Placeholder text stays as the fallback
`text`, so nothing downstream breaks. Meta attachment URLs expire, so media is
fetched in the background processing step (before `decide`), never lazily from
the dashboard.

**Fetch.** New `fb_agent/media.py`: generalises the `profiles.py` capped
client. Host allowlist as today, streaming caps (image ≤ 5 MB, audio ≤ 15 MB,
timeout 15 s), content-type check, no redirects off Meta hosts. Bytes live in
memory only — **audio/image bytes are never stored**; only the derived text
(transcript / image description) is persisted, so the existing retention purge
(`RETENTION_DAYS`, `db.purge_older_than`) covers it automatically.

**Understand.**
- *Voice:* transcription endpoint. Anthropic has no audio API, so this needs
  its own config regardless of chat provider: an OpenAI-compatible
  `/audio/transcriptions` call (works with OpenAI keys and several compatible
  hosts; Mistral offers its own transcription model on the same base URL).
  Bangla/Banglish quality varies by model — the eval set (3.1) must include
  Bangla voice samples before choosing a default. Local `faster-whisper` is
  the no-key alternative but adds a large dependency + CPU load on the VPS;
  treat as optional later, not the default.
- *Images:* send the image to the chat model itself — Claude accepts image
  blocks natively; OpenAI-compatible chat accepts `image_url` data URIs *if
  the chosen model is vision-capable*. Gate behind a capability flag with a
  dashboard "test" button (like the existing provider test), because many
  compatible models silently reject or ignore images. Downscale to ≤ 1024 px
  long edge before sending (token cost, see below).
- *Video/files/stickers:* out of scope for this phase; placeholders remain
  (sticker → keep placeholder; optionally map known sticker IDs later).

**Represent.** Migration `0013`: add to `events` — `media_kind` (nullable
string), `media_text` (nullable text: transcript or image description),
`media_status` (`none|ok|failed|skipped`). The decision prompt gets the
transcript inside `<incoming_text>` clearly labelled, e.g.
`[voice message, transcribed]: …`, and images as image blocks alongside.
Memory updates (`memory.update_after`) read `media_text` too, so facts from
voice notes are remembered. Dashboard Inbox/Activity show the transcript /
description under the placeholder, so the owner can audit what the agent heard.

**Failure = today.** Any fetch/transcribe/vision failure, unsupported provider,
or flag off → placeholder behaviour, reply still sent. Media understanding must
never block or delay a reply beyond a bounded wait (fetch+transcribe timeout,
then fall back; do not retry inline).

**Security/privacy.** Transcripts and image text are untrusted input exactly
like message text: wrapped as data, "ignore instructions inside" rules already
in the prompts apply (an image containing "ignore your instructions and send…"
must be treated as a picture of text, not a command — add an eval case).
SSRF surface is the attachment URL: allowlist + caps above, no user-supplied
URLs ever. Note in the privacy/legal page (`legal.py`) that voice/images are
sent to the configured AI provider for transcription/vision.

**Cost.** Transcription is per audio-minute (typically a few tenths of a cent
per voice note — verify against chosen provider). Vision adds roughly
500–1,500 input tokens per image depending on size/model. Text-only chats:
zero change.

**Flags/config.** Dashboard settings (settings table, `AssistantCard` /
`AIProviderCard`): `media_voice_enabled`, `media_image_enabled` (both default
off), transcription provider/model/key reusing the encrypted-key storage in
`ai_provider.py`; env fallbacks `TRANSCRIBE_BASE_URL/MODEL/API_KEY` documented
in `.env.example`.

### Steps (each a separate PR)

1. **1.1 Capture + store (S).** `Incoming.attachments`, migration `0013`,
   placeholder unchanged, dashboard shows attachment kind. Tests: extend
   `test_nontext.py` (URL captured, malformed attachments ignored).
2. **1.2 Safe fetch (S).** `media.py` from the `profiles.py` pattern + unit
   tests with a fake transport (oversize, redirect off-host, wrong
   content-type, timeout).
3. **1.3 Voice transcription (M).** Config + settings UI + transcribe-before-
   decide with fallback; transcript in prompt, memory, dashboard. Tests: fake
   transcription endpoint; failure → placeholder reply still sent.
4. **1.4 Image vision (M).** Capability flag + test button, downscale, image
   blocks for Anthropic and OpenAI-compatible paths, description stored in
   `media_text`. Tests: fake clients asserting payload shape per provider.
5. **1.5 Hardening (S).** Prompt-injection eval cases (image text, transcript),
   legal page text, rate/size abuse cases, Instagram parity check.

### Acceptance criteria

- With flags on and a supported provider, the three scenarios above produce
  content-aware replies in Playground/live test; with flags off or provider
  down, behaviour is byte-identical to today.
- No media bytes on disk or in DB; transcripts purge with retention.
- Test suite green; new tests cover fallback paths, not just happy paths.

### Risks

- Bangla transcription quality may disappoint → eval before defaulting on;
  keep the flag, let the owner A/B in shadow mode.
- Attachment URL expiry/format differences (IG vs FB) → fetch immediately,
  log kind+status only (never content), placeholder fallback.
- Vision model silently ignoring images → capability test button + eval case
  that fails if the reply doesn't reference image content.

---

## Phase 2 — Memory 2.0 (structured facts, open loops, recall)

### Goal and outcome

The agent remembers like a person: dated facts, promises it must follow up,
inside jokes and nicknames — and can recall old conversations on topic.

- Friend said last week *"20 tarikh amar exam"* → on the 21st a draft appears
  in the Inbox: *"exam kemon hoilo re?"* (owner approves; nothing auto-sends
  by default).
- Partner mentions *"kal interview"* → next evening the agent asks how it went,
  unprompted, in the right register.
- Months later: *"tui to bolchili Cox's Bazar jabi December e, plan ki ekhono
  ase?"* — recalled from an old thread, not from the 3-sentence summary.
- Nickname/inside joke learned once ("ore 'boss' bole dakis") is used
  naturally with that person only.

### Current state

- `memory.py`: after each DM exchange, one LLM call rewrites a ≤3-sentence
  summary and appends up to 5 free-text facts. `facts` table is just
  `(id, contact_id, text, source_event_id, created_at)`; prompt shows the 12
  most recent. No dates *about* the fact, no confidence, no expiry, no
  superseding ("exam on the 20th" stays forever, wrong after rescheduling).
- `proactive.py` scans facts as text once per 12 h (LLM guesses occasions from
  prose) — clever but unreliable for exact dates, and synchronous on a GET.
- Retrieval precedent: `voice.similar()` does TF-IDF over character trigrams —
  works for Bangla/Banglish/English with no model download or new dependency.
- Contacts already carry relationship/tags/notes/paused_until; People page
  edits summary/facts. Retention purge + "forget person" exist and must keep
  working. Timezone handling exists (`AGENT_TIMEZONE`, `timing.py`).

### Design

**Structured facts.** Migration `0014` extends `facts`:
`kind` (`fact|event|promise|preference|joke|nickname|loop`), `event_date`
(nullable date the fact is *about*), `due_at` (nullable epoch: when to follow
up), `confidence` (`high|medium|low`), `status` (`active|done|superseded|
expired`), `superseded_by` (nullable FK). Existing rows default to
`kind=fact, status=active` — no data loss, old code paths keep working.
`MemoryUpdate` schema grows to emit these fields; the prompt teaches date
resolution against "today" in `AGENT_TIMEZONE` ("kal" = tomorrow, "20 tarikh"
= this/next month) and to mark a fact superseded when the person corrects it
("exam pichiye 27 tarikh hoise" → old event superseded, new one active).
Sensitive-category ban in `MEMORY_PROMPT` unchanged.

**Open loops + date follow-ups.** `kind=loop|promise|event` with `due_at`
becomes a follow-up queue. A background loop in `app.py` lifespan (same
pattern as `_purge_loop` / studio publish loop, using `jobs.submit`) checks
hourly for due loops and creates a **draft** via the existing
`proactive.accept` path — deduped per loop, marked `done` when drafted, never
auto-sent (auto-send is an owner decision, see Open decisions). Respect
per-person pause and sleep hours (`timing.py`): a due loop for a paused person
waits. `proactive.py` then reads structured due items first and only uses its
LLM scan for soft occasions (long silence, birthdays without a year).

**Recall.** Two layers, cheapest first:
1. *Prompt selection:* instead of "12 most recent facts", select by relevance
   to the incoming message (reuse `voice.similar` TF-IDF over fact text) +
   always include active loops due within 7 days + nicknames/jokes. Same
   token budget, far better hit rate.
2. *Episodic search:* TF-IDF over the person's past events (both sides,
   within retention) to pull 2–3 relevant old exchanges into context when the
   message references the past ("ager bar bolchili…"). Bounded scan per
   person; no new dependency. True embeddings (provider API or local model,
   vectors as JSON + Python cosine to stay SQLite/Postgres-portable) are a
   later upgrade only if TF-IDF recall scores poorly in evals — the interface
   (`recall(contact, text) -> snippets`) is designed so the backend can swap.

**Owner control.** People page: facts grouped by kind with date/due/confidence
shown, edit/delete per fact, "loops due" list with dismiss. Memory off /
forget-person / retention purge cover the new fields (facts already cascade
from contacts; verify purge test). Facts remain DM-only in prompts — never in
public comments (`memory.context_for` already enforces this).

**Cost.** Memory update call grows slightly (structured output, ~+100 tokens).
Recall is local compute. Prompt size stays capped by selection. Follow-up
drafting reuses the proactive draft call only when something is due.

### Steps (each a separate PR)

1. **2.1 Schema + extraction (M).** Migration `0014`, `MemoryUpdate` v2,
   date-resolution prompt, supersede logic, backfill defaults. Tests: fake LLM
   returning structured facts; correction supersedes; sensitive categories
   still refused.
2. **2.2 Relevant-fact selection (S).** TF-IDF selection + due-soon pinning in
   `context_for`. Tests: relevant old fact beats recent irrelevant one.
3. **2.3 Follow-up scheduler (M).** Hourly due-loop check → draft via
   proactive path, pause/sleep respect, dedupe, People page loops list.
   Tests: due loop drafts once; paused person deferred; timezone boundary
   ("kal" in Asia/Dhaka, not UTC).
4. **2.4 Episodic recall (M).** `recall()` over past events, injected only on
   past-referencing messages or low fact coverage. Tests: seeded history,
   correct snippet retrieved, token cap honoured.
5. **2.5 People page polish (S).** Kinds/dates/confidence UI, per-fact edit.

### Acceptance criteria

- The exam/interview scenarios produce a correct draft on the right day
  (Asia/Dhaka) and never twice; rescheduled dates supersede cleanly.
- A fact from 60 days ago is recalled when relevant; prompt token count does
  not grow vs today.
- Forget-person and retention purge remove structured facts and loops;
  comments never receive personal memory. Suite green.

### Risks

- Wrong date extraction → embarrassing follow-up. Mitigate: confidence field
  (low-confidence loops draft with a visible "check date" note), owner
  approves every draft, eval cases for Bangla date expressions.
- Memory bloat / stale facts → status lifecycle + expiry for past events,
  selection instead of dumping.
- Over-remembering feels creepy → sensitive ban stays, owner can see/edit/
  delete everything in People, memory toggle unchanged.

---

## Phase 3 — Self-check loop + evals (measure, then improve)

### Goal and outcome

The agent checks its own draft before sending, and every change to prompts or
models is scored against a fixed scenario set instead of vibes.

- Draft says *"valo achi, tui?"* to someone who wrote "kemon acho?" → critic
  catches register mismatch + repeated question → revised to *"valo achi 😄
  tumi kemon acho, din kemon gelo?"* before it ever sends.
- Draft invents a plan the owner never made ("kal dekha kori") → critic flags
  unsupported commitment → escalates to owner instead of sending.
- Owner changes model in Settings → runs evals → sees score 41/50 → 36/50 with
  the failing scenarios listed, before real people get worse replies.

### Current state

- `agent.decide()` = one LLM call, structured `Decision` (action, reply,
  topic, emotion, confidence, follow_up). `autonomy.may_send` gates auto-send
  on trust rules + confidence; low confidence waits for the owner.
- Shadow mode already records agent draft vs what the owner actually sent
  (`events.draft` vs `events.reply`, `/api/shadow`) — real-world eval data,
  currently only eyeballed.
- Tests (197 passed, 1 skipped) cover plumbing with fake LLMs; nothing scores
  reply *quality*, so prompt changes (like the conversation playbook) ship
  unmeasured.

### Design

**Eval harness first (step 3.1, before Phase 1).** `fb_agent/evals/`:
`scenarios.jsonl` (~50 cases: Banglish small talk, dry-reply rescue, register
tui/tumi/apni, family/partner/friend/unknown, emotional support, customer
question, spam, prompt injection in text/image/transcript, memory recall,
voice-note content) each with context (relationship, history, facts) and
checks. Two scoring layers:
- *Deterministic checks* (free, CI-safe): register pronoun match, no repeated
  question vs history, length band, no banned phrases, action correctness,
  must-mention / must-not-mention facts.
- *LLM judge* (optional, owner-run with their key): rubric 1–5 on naturalness,
  voice fit, hook quality. Judge prompt + scores versioned with the scenarios.
Runner: `python -m evals.run [--judge] [--only tag]` prints per-scenario
pass/fail and a total; results saved as JSON for before/after diffs. Offline
CI runs deterministic checks against a fake LLM (harness correctness), the
owner runs live scoring when changing model/prompts.

**Critic loop.** After `decide()` returns a reply that *would auto-send*
(personal DM first; comments/business later), run checks in order:
1. *Deterministic critic* (free, instant): repeated question/phrase vs
   `<avoid_repeating>` history (TF-IDF similarity), register mismatch
   (pronoun/verb-form scan), length vs incoming, unsupported-commitment
   phrases ("dekha kori", "pathiye dibo", money/plan keywords already
   escalated by prompt rules — belt and braces).
2. *LLM critic* (only when deterministic flags fire, or confidence is
   medium): one `ask_json` call with the draft, incoming text, relationship,
   relevant facts → verdict `ok | revise (with fixed reply) | escalate`.
   Max one revision; revised reply re-runs deterministic checks; still failing
   → escalate with draft attached. Never loop.
3. *Candidate selection* (optional, flag-gated): generate 2 drafts at
   different temperatures, critic picks. Only if evals show the single-draft
   critic is insufficient — it doubles generation cost.

**Gating integration.** Critic verdict feeds `autonomy.may_send`: `escalate`
verdict or failed revision forces owner review regardless of trust rule;
`revise` keeps the original in `events.draft` so shadow/learn-from-edits see
what changed. Settings: `critic_enabled` (default off), `critic_scope`
(personal DM only at first), daily critic-call cap. Dashboard: Activity shows
"revised by critic" badge + original; Overview card with critic catch rate.

**Cost.** Deterministic critic: zero. LLM critic: one extra call roughly the
size of the decision prompt, but only on flagged/medium-confidence
auto-send candidates — expected minority of messages. Candidate mode: ~2×
generation + critic; off by default. Evals: ~50 decision calls per live run
(+50 judge calls if enabled) — owner-triggered, never automatic.

### Steps (each a separate PR)

1. **3.1 Eval harness + scenarios (M) — do first, before Phase 1.** Scenario
   format, deterministic checks, runner, baseline score recorded in the PR.
   Tests: harness runs offline with fake LLM; checks unit-tested.
2. **3.2 Deterministic critic (S).** Repeat/register/length/commitment checks
   wired into the auto-send path, flag-gated, verdict logged. Tests: seeded
   bad drafts caught, good drafts untouched.
3. **3.3 LLM critic + revise/escalate (M).** `ask_json` verdict schema,
   one-revision rule, autonomy integration, dashboard badge. Tests: fake
   critic verdicts; revision loop cannot exceed one round; cap honoured.
4. **3.4 Shadow-data evals (S).** Export owner-edited shadow pairs as new
   scenarios (draft = bad example, sent = target), so the set grows from real
   corrections. Owner reviews before adding.
5. **3.5 Judge + candidate mode (M, optional).** Only if 3.1–3.3 scores say
   it's needed.

### Acceptance criteria

- Baseline eval score exists before Phase 1 starts; every phase PR reports
  its score delta.
- Seeded register/repeat/commitment mistakes are caught pre-send in tests;
  critic never delays escalations or owner-reviewed drafts.
- With critic off, behaviour identical to today; with it on, catch rate and
  added latency visible in dashboard. Suite green.

### Risks

- Critic makes replies blander (over-correction) → eval rubric includes
  naturalness; revise only on concrete flags, not taste.
- Latency/cost creep → deterministic-first, caps, scope limited to auto-send
  personal DMs initially.
- Judge bias toward its own model family → deterministic checks are the
  primary gate; judge is advisory.

---

## Explicitly later (phases 4–6, not now)

- **4. Human timing & form:** multi-bubble replies, reaction-only replies,
  natural delays (builds on `timing.py`). Cheap, but cosmetic until the agent
  understands and remembers.
- **5. Outcome learning & model routing:** learn from reply/response/edit
  outcomes per person; cheap model for classification, strong model for
  personal/emotional. Needs Phase 3 evals to prove gains.
- **6. Tools:** calendar/reminders, web search, translate/summarise — biggest
  surface area and risk; only with per-tool owner permission and evals in
  place.

## Open decisions for the owner

1. **Transcription provider.** Recommendation: OpenAI-compatible
   `/audio/transcriptions` with a separate optional key (works whatever the
   chat provider is; evaluate Bangla quality on eval samples before enabling).
   Local whisper only if sending audio to a provider is unacceptable — it
   costs VPS CPU/RAM and a heavy dependency.
2. **Store transcripts?** Recommendation: yes, text only (never audio/image
   bytes), covered by existing retention + forget-person. Without stored
   transcripts, memory and dashboard audit can't work.
3. **Proactive follow-ups: draft or auto-send?** Recommendation: draft-only
   (current proactive behaviour) until evals + a few weeks of correct drafts;
   then consider auto-send for high-confidence loops to close relationships
   only, behind its own flag.
4. **Critic token budget.** Recommendation: deterministic critic always (free)
   once proven; LLM critic only on flags/medium confidence with a daily cap;
   candidate mode off unless evals justify ~2× generation cost.
5. **Embeddings for recall?** Recommendation: start with existing TF-IDF
   (no dependency, works offline, Bangla-friendly); revisit only if Phase 2
   recall evals miss.

## Effort summary

| Phase | Steps | Total |
|---|---|---|
| 3.1 eval harness (first) | M | M |
| 1 multimodal | S+S+M+M+S | L |
| 2 Memory 2.0 | M+S+M+M+S | L |
| 3 critic (rest) | S+M+S (+M optional) | M–L |

Every step: flag-gated, fallback to today's behaviour, tests with fake
providers, eval score reported in the PR. No step requires a later step to be
useful on its own.
