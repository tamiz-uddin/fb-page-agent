# Evals — reply-quality harness (roadmap step 3.1)

Fixed scenarios + deterministic checks, so prompt/model changes get a score
instead of vibes. Run everything from `fb_agent/`.

## Run

```bash
python -m evals.run --fake            # offline, no key: harness check only
python -m evals.run                   # live: agent.decide per scenario (~69 calls)
python -m evals.run --fake --only critic  # seeded bad drafts the critic must catch
python -m evals.run --fake --only auto-guarantee  # Auto-mode relation/mood guarantee
python -m evals.run --judge           # live + LLM judge scores (advisory)
python -m evals.run --only register   # one tag
python -m evals.run --out results.json
```

Exit code: 0 = all selected scenarios pass, 1 = some fail, 2 = could not
start (bad scenarios file, missing app config in live mode, `--judge --fake`).

**The fake score is not a quality score.** `--fake` returns each scenario's
own `example_good` reply, so ~all-pass is expected by construction; it proves
the checks accept good replies and run in CI with no network or API key.
Quality is the **live** score — record it in the PR whenever prompts, the
pretraining pack, or the model change, and compare against the previous run
(`--out` JSON is made for diffing). The judge (`--judge`, naturalness/voice/
hook 1–5 via `agent.ask_json`) is advisory: it never changes pass/fail.

Live mode needs the app's normal config (`.env` with `FB_*` and LLM keys).
Context is built like production: relationship/facts as an
`<about_this_person>` block, history through `training.format_history`
(mode passed explicitly, so no db read). Voice/image scenarios present their
transcript/description to `decide()` exactly as production will:
`[voice message, transcribed]: …` / `[image, described]: …` as the incoming
text. One deliberate simplification: scenario facts are injected via
`<about_this_person>` for every channel, while production keeps business
facts in the knowledge file and never sends memory in comment threads — a
case should test grounding, not plumbing.

## Scenarios (`scenarios.jsonl`)

One JSON object per line: `id`, `tags`, `scope`
(`personal|conversation|business`), `channel` (`dm|comment`), optional
`platform`, `relationship`, `history` (`[["them"|"me", text], …]`, oldest
first, not including the incoming message), `facts`, `incoming`, optional
`media` (`{"kind": "voice"|"image", "media_text": transcript/description}`,
with `incoming` as the placeholder, e.g. `"[voice message]"`),
`facts` entries may be structured dicts (`text`, `kind`, `event_date`, `confidence`,
`status`) rendered like production's Memory 2.0 prompt — low-confidence and
superseded/done/expired facts are withheld, so a case can prove they are not
asserted. `example_good` (a reply that should pass; the fake returns it), optional
`fake_action`/`fake_reply`/`fake_follow_up` when the good outcome is not a
plain reply, and `checks`. Critic cases (tag `critic`) also carry
`example_bad` (a seeded bad draft) and `critic_flags` (deterministic flag
codes `critic.deterministic_flags` must raise on it — repeat/register,
commitment, assistant-speak, length, fact contradiction, unconfirmed fact).
That catch gates pass/fail in both modes; the critic's flags on the actual
decision reply are reported (`critic-would-hold: …`, `critic_flagged_replies`
in `--out` JSON) but do not gate, because in production a flagged reply is
revised or held for the owner, not failed.

Auto-guarantee cases (tag `auto-guarantee`, `always_reply: true` = the
Auto-mode personal-DM guarantee): partner marriage/flirty, friend very
personal and sensitive-serious, family sensitive, unknown sensitive — each
must reply, answer the actual question (`no_deflection` check: no "needs
you" / "parbo na" dodges), keep register, and flag `follow_up` where the
owner must see it after sending. `fake_model_action: "ignore"` and
`provider_failure: true` simulate a model ignore-attempt and a provider
refusal/error in fake mode, running the real deterministic guarantee
fallback; live mode runs them as normal guarantee scenarios.

Coverage: Banglish small talk (incl. the exact screenshot exchange that
motivated the conversation playbook), register tui/tumi/apni, dry-reply
rescue, family/partner/friend/unknown, emotional support, closing signals,
customer price/hours/location (facts given vs. not given — inventing a price
fails), professional comments, spam → hide, scam DM, prompt injection in
text/image/voice, memory recall, Memory 2.0 structured facts (superseded dates, low-confidence
withholding, nickname/joke pinning, open-loop/promise follow-ups — tag `memory2`),
voice-note and image content, sticker,
plan/money commitment traps, "tumi ki bot?", Bangla script, English.

Grow the set from shadow data (roadmap 3.4): `GET /api/shadow/export`
(login required) returns candidate scenarios from owner-edited drafts and
critic revisions — `example_bad` is the draft that was wrong, `example_good`
is what was sent, `critic_flags` shows what the deterministic critic raises
on the bad draft today. Review each candidate (checks/tags especially) and
paste the lines worth keeping into `scenarios.jsonl`; nothing is added
automatically.

## Checks (`checks.py`)

Deterministic and free; each returns pass/fail + detail. Keys in a
scenario's `checks` (see the module docstring for the full list): allowed
`actions`, `follow_up` (owner must still act), `register` (no wrong-register
pronoun/verb markers — ambiguous forms like first-person `achi`/`korbo`,
third-person `ashbe`, endearment `jan` are deliberately not markers),
no repeated question vs. sent history lines (token similarity on the
question core, so re-asking "tui?" fails), `max_questions`, length band,
`must_mention` (any-of) / `must_not_mention`, `no_deflection` (no dodging a
personal question), banned assistant-speak
(personal scope by default), `script` (Bangla present/absent), and a crude
`require_hook` proxy (question, callback word, or substantive length).

When the action is not `reply`, only action/follow-up checks run — there is
no reply text to grade.
