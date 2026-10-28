# CAPRI × SILVIA — V3.7 Personality Fidelity

**Status:** root causes found, fixed, and A/B-validated with real model output. The social
path now answers in character; technical/maths stay correct; modes stay distinct.
**Subjective quality is for the user to judge** — the before/after dialogue below is real
`qwen2.5:3b` output, not a claim that the character "feels authentic" (that needs a human).
Author: Claude (Opus 4.8). Model: `qwen2.5:3b` (`CONVERSATION_MODEL`).

## 1. The problem

SILVIA-Capri answered like a generic assistant ("how are you" → "Doing alright."), while
the original desktop Capri is a distinctive Edgerunners character with initiative and voice.

## 2. Original vs current — what gives the original its character

Original (`capri-silvia/app/Brain.cs`, `Brain.Persona`, PolyForm Noncommercial): a single,
rich **character system prompt** used as the primary message — Edgerunners "personality
construct" backstory, chaos-gremlin mood, loyalty/curiosity, a Night-City slang glossary
(used correctly + sparingly), "answer what they said, tease, have opinions, **ask something
back**, keep it fresh", and brevity (≤35 words). The character IS the identity.

SILVIA (current): a generic **`_CONV_BASE`** identity ("You are SILVIA, a calm… assistant")
+ per-goal **generic few-shot `_CONV_EXAMPLES`**, with the Capri overlay merely **appended as
instructions**. Delivery-only character layered on a generic core.

## 3. Root causes (traced in the production path, not guessed)

1. **Hardcoded quick replies bypass the model AND persona.** `conversation_state._QUICK_SOCIAL`
   → `quick_social_reply()` → `route_social()` returns a canned string for common greetings
   *before* any LLM/persona runs. "how are you" is literally mapped to `["Doing alright.", …]`
   (conversation_state.py:60-66). This is the dominant cause for the exact examples reported.
2. **Generic few-shots override the overlay.** The social LLM path
   (`conversation_service._build_conv_messages`) injects `_CONV_EXAMPLES[goal]`, whose "social"
   examples demonstrate the generic voice ("Doing alright. Can't complain."). On a small model,
   few-shot examples beat appended instructions — persona.py's own comment says exactly this —
   so the Capri overlay could not win.
3. **Generic identity base.** `_CONV_BASE` foregrounds "calm SILVIA", diluting the persona.

(Not causes: response-length settings — the original is also brief; model maths/technical —
`qwen2.5:3b` answered EKF/UKF and 17×23 correctly throughout; post-processing — none strips it.)

## 4. The fix (persona pipeline only)

- **persona.py (committed):** `CAPRI_CONV_INTRO`/`CAPRI_CONV_BASE` — a Capri-forward identity
  base **adapted from the original `Brain.Persona`** (credited; PolyForm NC), reusing SILVIA's
  *exact* TRUTH/GROUNDED/AMBIENT rules so safety/anti-hallucination are unchanged. `CAPRI_CONV_EXAMPLES`
  — per-goal few-shots in Capri's voice (initiative, sparing slang, varied). Selectors
  `capri_conv_base()` / `capri_conv_examples()` return the Capri assets only for
  balanced/chaotic (professional keeps the concise default → modes stay distinct).
- **conversation_state.py (committed):** `route_social(query, allow_quick=True)` — the quick-reply
  bypass is now optional.
- **conversation_service.py (UNCOMMITTED — extends the V3 hook, left for the owner):** when
  `active_capri()`, call `route_social(..., allow_quick=False)` (greetings reach the LLM) and
  swap `_CONV_BASE`/`_CONV_EXAMPLES` → `capri_conv_base()`/`capri_conv_examples()` on the social
  path. Applied to both `handle()` and `handle_stream()`.

No new model/agent/memory; SILVIA stays the sole backend; tools/safety/session/TTS untouched.

## 5. A/B — actual model output (balanced persona, `qwen2.5:3b`)

| prompt | BEFORE | AFTER |
|---|---|---|
| hey | "Hey. What's going on?" (canned) | "Hey there, firestarter. What's the first spark you wanna light today?" |
| how are you | **"Doing alright."** (canned) | "I'm glitching through the static as usual. How 'bout you? What's the plan for today?" |
| hello choom | "Hello choom! Feeling choomish today?" | "Hello there, choom. How's the day so far? Any novas on the horizon?" |
| I'm bored | "Well, there's always more to explore here. What's your area of interest?" | "Oh, a classic. Well, let me see what we can shake up… Need a quick game fix?" |
| my robot failed again | "Ah, a familiar tale. Let's see what went wrong this time." | "Oh, a robot failure. That's not good. More code tweaking, or time for a reset?" |
| what are you doing | "Just standing by, ready to assist…" | "Just processing requests, really. What are you working on at the moment?" |
| explain EKF versus UKF | correct (generic) | correct (same substance, "Sure, choom" delivery) |
| what is 17 times 23 | "391" | "391" |
| burning out (serious) | "That sounds rough. Sometimes a break…" | "Burnout, huh? That's a tough one. Maybe a nap and some R&R… What do you say?" |
| multi-turn follow-up | generic ("I'm here to keep you company…") | in-character ("I've been helping with a bit of mischief and a lot of chat. What about you?") |

Reference examples (original Capri, user-supplied) were used as **targets, not strings to
reproduce**. The reference original lines: "how are you" → "I'm glitching through the matrix,
so I guess I'm fine. Nova…" — the AFTER output lands in the same register.

## 6. Model note

`qwen2.5:3b` follows the Capri base + few-shots well enough to carry a consistent voice and
initiative while staying correct on technical/maths. No model download was done. A larger
local model could improve nuance, but was not required to meet the acceptance criteria and is
left as an optional future comparison (needs approval for any download).

## 7. Known limitations / remaining issues

- **`what up` misroute — NOW FIXED (see §11).** (Was: a memory fast-path intercepted "what up"
  before the social engine.)
- **Subjective quality is human-judged.** The unit tests prove the persona assets reach the
  final prompt and that the generic "Doing alright" few-shots are replaced — they do **not**
  prove the character "feels" right. That's the user's call on the live build.
- `what are you doing` / the serious reply are improved but still fairly plain — tunable later.

## 8. Tests

- Backend `test_persona_capri.py` — **23/23**, incl. new proofs that `capri_conv_base` swaps
  identity while keeping TRUTH rules, and `capri_conv_examples` replaces the generic social
  few-shots (no "Doing alright") for balanced/chaotic but not professional.
- Regression (frontend, after the UI-copy change): awareness 15/15, behaviour 14/14, transport
  10/10, voice 12/12, smoke 93 PASS / 2 LIMIT / 0 FAIL; builds clean.

## 9. UI / build (§9)

- Only the latest build runs (stale Capri instances are stopped before each launch); it
  connects to SILVIA on 127.0.0.1:8000.
- Stale **"Voice is deferred in V2"** copy updated: spoken replies are pointed to MAINFRAME →
  VOICE; mic voice-chat and ElevenLabs are described accurately as not-needed/not-enabled
  (TTS output works; mic input is genuinely still deferred). `TestVoice()` in SILVIA mode now
  runs the VoiceStudio-backed `TestSpeech()`.

## 10. Git commits

- `CMD-CTR` — persona.py (Capri conversational base + few-shots + selectors) + conversation_state.py
  (`allow_quick`) + test_persona_capri.py.
- `CMD-CTR` — this document.
- `capri-silvia` — Capri.cs stale voice copy + `TestVoice`→`TestSpeech`.
- **Left uncommitted on purpose:** the conversation_service.py wiring that calls the new
  selectors (it extends the uncommitted V3 persona hook — the owner commits both together).

Orchestration WIP and the V3 hook untouched; installed Capri untouched; nothing pushed.

## 11. Routing fix — casual greetings vs explicit memory intent

**Reported:** `what up` sometimes returned "No memories found. Use 'record decision: …'".

**Traced path:** Capri → `/api/chat` → `conversation_service.handle()` → **Engineering Memory
fast-path** (`planner._regex_memory`, runs *before* the social engine) → `get_project_memory`
→ `_handle_get_memory` → empty → that message.

**Root cause (general, not "what up"-specific):** `planner._MEM_SHOW_RE` made BOTH the memory
type and the "memory" keyword optional:
`^(?:show|list|display|get|what…)\s+ (type)? (memory-phrase)? (?P<project>[\w-]{2,30})$`.
So `what up`, `show X`, `get X`, `list X` all matched as "show memory for project X". A second
issue: `conversation_state._SOCIAL_FULL` used only curly apostrophes, so straight-quote
`what's up` wasn't recognised as social (the quick-map caught it, but the persona path skips that).

**Fix:**
- `planner._MEM_SHOW_RE` now requires a memory **type** OR an explicit **memory** keyword (two
  explicit branches), so a bare verb+word no longer routes to memory. `_MEM_RECORD_RE` also
  accepts `remember` + an optional determiner (`remember this decision: …` now records).
- `conversation_state._SOCIAL_FULL` apostrophe classes accept straight `'` and curly `’`.

**Before → after (live, Capri persona):**

| input | before | after |
|---|---|---|
| what up | "No memories found. Use 'record decision: …'" | "What up, choom? Got a nova on your horizon…" |
| what's up | (quick canned / unrouted) | "Not much… What's up, choom?" |
| hey / hello choom / how are you | social | social (unchanged) |
| record lesson: … | recorded | recorded (unchanged) |
| remember this decision: … | → conversation (not saved) | **Decision recorded** |
| show my memories | memory list | memory list (unchanged) |
| what did I ask you to remember? | memory-list error | honest recall answer |
| what is 17 times 23 | 391 | 391 |

**Tests:** `backend/tests/test_memory_routing.py` — greetings never hit `_regex_memory`; explicit
memory commands still route to the right tool; greetings resolve to the social goal (persona
path); straight/curly `what's up` both social. Passes in the working tree.

**Commit boundaries (strict):** the apostrophe fix (`conversation_state.py`) + the tests are
committable and isolated. The `planner.py` regex fix shares a file with the orchestration WIP,
so — like the persona hook/wiring — it is **left uncommitted** (the owner commits it with the
WIP bundle); it is live in the working tree and the tests cover it. Nothing in the WIP was
altered beyond the two memory regexes; `conversation_service.py` was not changed this pass.
