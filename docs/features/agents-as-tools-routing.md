# Feature: Agents-as-tools routing (self-healing router misses)

**Shipped:** 2026-06-12 · **Origin:** `../../TECH_DEBT.md` [ROUTING-01] · **Incident:** trace `bb8bd8b7` ("I need to search…")

> **Superseded in part (2026-08-18):** the LLM router this doc heals
> against no longer exists — routing is deterministic shortcuts or the
> coordinator, so the `ask_*` delegation described here is now the *main
> path*, not an escape hatch. See
> `coordinator-default-routing.md`. The "known remaining gap" below
> (specialist dead-ends) is that design's deferred Phase 2.

> **Update 2026-11-17 (sprint M7):** `routing.py` is now an ordered rules
> table (`routing.RULES`, 15 rules), and five of them (`playback`,
> `now_playing`, `rate`, `music_another`, `mm_update`) run their tool
> directly with no model call and outside the model lock. See
> `direct-dispatch.md`.

> **Update 2026-11-17 (sprint M19):** a 16th rule, `lead_in`, comes first:
> "ask Kronk to <request>" skips every other rule and gives the coordinator
> the request without the lead-in. See `lead-in.md`.

> **Update 2026-11-17 (sprint M14):** a 17th rule, `messy`, after `url`:
> a message with more than one sentence or more than 20 words goes to the
> coordinator whole, past every later shortcut. See
> `messy-transcript-gate.md`.

> **Update 2026-11-26 (work item M36):** how each agent is given the
> earlier turns. See "Conversation history" below.

> **Update 2026-12-14 (work item M62):** a specialist asked through
> `ask_*` can hand an ask its tools cannot do back to the coordinator,
> once per request. See "The hand-back" below.

## What it does

When the phase-1 router (gemma-3-4b) sends an ambiguous query down the
`direct` path, the coordinator (gemma-4-e4b) can recover by *delegating*: it
carries `ask_<agent>` tools (one per specialist, built from
`agents.COORDINATOR`), so a router miss becomes an ordinary tool call to the
right specialist instead of a dead end.

## Why it exists

Gate-based routing classifies **before** any LLM reasoning. Queries that are
factual-but-ambiguous ("Why is the US at war with Iran?") can't reliably be
sorted into "needs live data" vs. "answerable from training" at the gate.
The failure that named the problem: a query misrouted to `direct` produced
the literal answer "I need to search…" — the model knew what it needed and
had no way to get it.

Considered and rejected: full coordinator-first design (coordinator sees
every query, decides tool use itself) — more robust but pays coordinator
latency on every request. The shipped hybrid keeps cheap gate routing for
clear-cut domains (health, home, finance, coding, devops) and gives only the
direct path the delegation escape hatch.

## Verified behavior

- Misroutes self-heal via `ask_research`.
- Spurious delegation on pure-knowledge questions: 1/5.
- Delegations observable in Grafana (Tempo) as `agent.*` spans under direct-routed
  traces.

## Conversation history

Every agent gets the earlier turns as chat messages, after the system text
and before the request (`agents.run_stream(..., history_messages=...)`).
There is no other form: the `[Recent conversation context]` block that
used to be appended to a specialist's system text was removed in M36, and
`run_stream` raises if a caller passes turns as `context`.

| Who | Turns given |
|---|---|
| Coordinator | the whole window `_run_pipeline` was handed (chat page: `sessions.window`, 40 messages at most; shims: the client's array) |
| A pinned specialist (routed by a rule) | `sessions.specialist_turns(history)`: at most two whole exchanges from the end |
| A specialist asked through `ask_*` | none; the coordinator writes a query that stands alone |
| A direct-dispatch rule | none; no model runs |

`specialist_turns` rules: whole exchanges (a user message, then the
assistant's reply) taken from the end, two at most, so the window starts
on a user turn; user messages after the last reply are dropped first (a
shim client that resends the request leaves a copy there); the walk stops
at the first break in alternation (two user messages in a row, an empty
message, another role); each assistant turn is cut at
`ASSISTANT_PROMPT_CHARS`. Failure replies are kept. No tool call or tool
result is rebuilt into the history: for a terminal tool the stored reply is
the tool's own sentence, which is what the next turn needs.

Why (`docs/incidents/INVESTIGATION_2026-11-26_play_that_album.md`):
"play that album, in the kitchen" after a reply naming Pulse by Pink Floyd.
With the turns in the system text the home agent on `gemma-4-e4b` called
`play_music` for Pulse 0 of 6 times ("I need to know the name of the
album"); as chat turns, 6 of 6. The same held for "what's the weather
there tonight" after a Boston exchange (0 of 6, answered for the home
location; 6 of 6 as turns). A window that starts on an assistant turn
(`history[-5:]`, the old cut) gave the wrong album 2 of 18 times in the
design review (`docs/sprint/M36-review.md`).

Gotchas:

- **Speech does not get this for music.** The music blueprint hands a
  spoken "play ..." to Kronk through `conversation.process` with no
  conversation id, so Kronk sees one message. A follow-up Home Assistant
  passes straight to Kronk within its five-minute session does carry the
  conversation (in practice, weather).
- **Prompt cache.** As turns, a follow-up inside the same minute reuses the
  cached system text and tool definitions (cached about 4,160 of 4,230
  tokens, against about 1,976 with the old block, which sat before the tool
  definitions). Across a minute both fell to about 893 tokens, because the
  clock in `kronk_facts()` changed the system text; since work item M37
  the time is a message of its own just before the request, after these
  turns, and the system text and tools stay cached across the minute too
  (4,040 of 4,061 on dev).
- **Single-sentence checks cannot see it.** Layer one of the voice corpus
  and the live battery are single-turn. Rows with a `history` field are
  checked live by `scripts/voice_replay.py --history`
  (`voice-regression-corpus.md`).

## The hand-back (work item M62)

Before M62 a delegated run had no way out: whatever the specialist ended
on was the coordinator's tool result, and a terminal result was relayed to
the user verbatim. "Check the configuration of the calendar widget on the
magic mirror" sent to `ask_home` ended on home's "I don't have the ability"
(rid `86b3012e`) although devops holds the mirror's config.

Now a run through `ask_*` may be offered `escalate`, the same tool a pinned
run gets (`agents.ESCALATE_TOOL`, one definition; its comment states both
uses). Calling it ends the specialist's run; `run_delegated` returns the
note distinctly (`Delegated.handback`), and the coordinator reads it as the
`ask_*` tool's result:

    [HANDED BACK by the home specialist, not an answer: "<note>". Pick another
    specialist for the part it cannot do, or answer yourself; ask_home is not
    available again in this request.]

The coordinator then picks again as a model decision: another `ask_*`, an
answer of its own, or "I can't". No code maps a note to an agent.

Rules (`docs/sprint/M62-criteria.md`, rulings R2, R7 to R10):

- **Never spoken.** The hand-back result is not terminal and not failed:
  `terminal_passthrough` does not fire, and the friendly "this tool failed"
  rider is not appended. The note enters the coordinator's messages as a
  tool result and is never yielded as a token; the delegated run's own
  text is dropped (it was never streamed).
- **Once per request, by code.** State lives in the coordinator's run:
  `run_stream(..., handback=True)` lets its delegations be offered the
  hand-back, and a run-local `handed_back_by` records the first one. While
  it is unset, every `ask_*` run is offered `escalate` (and
  `ESCALATION_GUIDANCE`, appended by code; no per-agent prompt carries
  it); after it is set, none is. `main.py` passes
  `handback=agent_escalation is None`: a pinned run that escalated used up
  the request's one hand-back, a pinned run that errored did not. A model
  that calls `escalate` when it was not offered is rejected by the loop's
  `offered` check.
- **No re-send to the agent that handed back.** The coordinator's next call
  to that `ask_*` (in the same round or a later one) is refused by code
  with `HANDBACK_REFUSED_TEXT`, naming the agent and why; the agent is not
  run. The ban does not follow a pinned escalation: there the coordinator
  is told `ask_<agent>` still answers its own domain. To keep the ban
  cheap, `escalate`'s `note` asks for what the agent found, figures its
  tools returned included, and the part it cannot do.
- **No hand-back for an agent with `no_answer`** (music, artist_check):
  music is `tools_required`, and an always-legal exit would compete with
  its candidate round. Pinned music's `escalate` is unchanged.
- **Offered on every round** of the delegated run, including the round
  after a tool result that continues the turn (`ToolResult.continue_turn`):
  the tool list is built once per run and sent every round. Not in the
  forced synthesis round, which has no tools.
- **Order within a round.** Calls run in order: a terminal tool before
  `escalate` ends the run first; a non-terminal tool before it runs and
  its result reaches the coordinator only through the note; a call after
  `escalate` never runs. A hand-back on the coordinator's last tool round
  leaves only its forced synthesis round.
- **A hand-back by code** (work item M61-step2). One tool result ends a
  delegated run as a hand-back without the model calling `escalate`:
  home's `play_music` on a play that is not an exact match
  (`ToolResult.handback`). When the run was offered the hand-back,
  `run_stream` ends it at once, with no model round, and the coordinator
  gets the same result as above with a code-written note naming the ask
  and the closest items; it then picks again (expected: `ask_music`, whose
  candidate round chooses among them). Not offered, the result's own text
  (the not-found) is the terminal answer. Event `handback_by_code`, span
  attribute `kronk.handback.by_code` on home's agent span; the
  coordinator's `kronk.handback.*` attributes are as for any hand-back
  (`docs/features/voice-music-control.md`, "Exact plays only").
- **Code-written endings name the ask.** When the coordinator gives no
  answer after a hand-back (an empty reply, an empty or scrubbed forced
  synthesis), the reply is `HANDBACK_NO_ANSWER_TEXT` (spoken form
  `FRIENDLY_HANDBACK_NO_ANSWER`): the query that was handed back and that
  no other agent answered. The coordinator's own reply after a hand-back is
  a model's, and is read in the item's live tries, not checked by code.

Cost: the delegated run's prompt grows by the tool and the guidance (about
250 tokens of prefill). A hand-back costs the specialist's round, one
coordinator round, and the second specialist.

### Finding a hand-back

On the coordinator's `tool.ask_<agent>` span: `kronk.handback = true`,
`kronk.handback.from = <agent>`, and the note in `kronk.handback.note` only
with `TELEMETRY_RECORD_TEXT` on. On the coordinator's `agent.coordinator`
span, at its end, `kronk.handback.next`: what it did first after the
hand-back, `ask_<name>` (or another tool's name), `answered`, `refused` (a
re-send to the agent that handed back; that `tool.ask_*` span carries
`kronk.handback.refused = true`), `forced` (the round budget ran out), or
`none` (the run ended first). Events: `handback`, `handback_refused`,
`handback_next`, `handback_no_answer`.

Tempo (TraceQL), every hand-back, with or without recorded text:

    { span.kronk.handback = true }

With what the coordinator did next:

    { span.kronk.handback.next != nil }

## Known remaining gap

A multi-domain query routed to a **specialist** still gets a single-domain
answer — specialists have no peer-delegation tools. On the roadmap as "peer
agent handoffs" (Later); attack when it bites in practice. Since M62 a
specialist can hand the ask back to the coordinator instead (above), which
is the route Drew chose over peer calls.

## Blog hooks

- Routers lie: giving a small-model pipeline an escape hatch instead of a
  better classifier.
- "Play that album": the history was there all along, written into the
  system prompt where a 4B model never looked. Same words as chat turns,
  0 of 6 became 6 of 6.
- The hand-back: a 4B specialist that can't do the ask says so to the
  coordinator, not to the user, and code makes sure it happens once and
  never reaches a speaker.
- The agent that announced its tool call instead of making it (already in
  `../BLOG_TOPICS.md` — the budget-cliff story is a sibling of this work).
