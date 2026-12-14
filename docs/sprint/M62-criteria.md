# M62 pass criteria: a delegated agent hands an ask it cannot do back to the coordinator, once

Source: Drew, 2026-12-14, during M61 (`docs/sprint/M61-criteria.md`, scope
C3: home loses `play_music`): "should the home agent be able to hand the
ask to the music agent instead of simply failing?"; on the two options
(home calls the music agent; a delegated agent hands the ask back once),
"Handing the ask back is the right route. But this change should be its
own work item."

Handoff line: an agent the coordinator delegated to can hand an ask its
tools cannot do back to the coordinator with a note, once per request,
and the coordinator picks again.

**Tier 3**: the agent loop and the shims. Design review required.

**Order**: M62 is promoted before M61's build starts. M61 removes
`play_music` from home, which makes a play the coordinator sends to
`ask_home` fail without this.

**Since these criteria were written** (coordinator, 2026-12-14, before
the review): M61's ruling 1.4 (`M61-criteria.md`) replaced its scope C3.
Home keeps `play_music`, exact matches only, and a non-exact play in
home is handed back through M62 to the coordinator, which sends it to
`ask_music`. So M62's hand-back must be offered on every round of a
delegated run, including the round after a tool result that continues
the turn (`ToolResult.continue_turn`), not only on the first. Which
result home's `play_music` returns on a non-exact match is M61-step2's,
not M62's. Criterion 1's dev test switch (home without `play_music`)
stands as the test of the hand-back itself.

## What was checked (coordinator, 2026-12-14)

- **`escalate` exists only on pinned runs** (`orchestrator/agents.py`,
  `ESCALATE_TOOL`, comment above it): offered when a routing rule pins the
  request to a specialist (`run_stream(allow_escalation=True)`); the loop
  yields `escalated` and the pipeline re-enters at the coordinator with the
  note. "The coordinator and ask_*-delegated runs never see it, so
  escalation is structurally once-per-request." Production's orchestrator
  log over its retention shows 0 `"escalated": true`.
- **A delegated run has no way out.** `run_delegated` (`agents.py`)
  returns `(text, terminal, failed)`; a delegated terminal tool result is
  relayed verbatim and ends the coordinator's turn (`terminal_passthrough`,
  the ERROR_SURFACING_PLAN rule). So whatever the delegated agent ends on
  is the answer.
- **The case that shows it** (2026-12-14 06:11, `rid a8219933`, trace
  `e94fc51e448a442f348bd9c1c5f9cd95`): " playing Nugivus Radio." went
  `direct/default`, the coordinator called `ask_home`, home's `play_music`
  failed, `terminal_passthrough` spoke the failure. Today home can at
  least try; after M61 it has no play tool.

## Scope

1. **A hand-back on delegated runs.** Every agent run through an `ask_*`
   tool is offered a terminal hand-back tool (it may reuse `escalate`'s
   shape): end the turn with one sentence of what the agent can do and
   what it cannot. The result goes to the coordinator as the `ask_*`
   tool's result, marked as a hand-back, and is **not** passed through or
   spoken.
2. **The coordinator picks again**, as a model decision with the note in
   front of it (tenet 5): another `ask_*`, an answer of its own, or an
   honest "I can't". No code rule maps a note to an agent.
3. **Once per request, by code.** After one hand-back in a request, no
   delegated run is offered the hand-back, and the coordinator may not
   send the request to the agent that handed it back (refused with a
   specific error). Pinned runs keep `escalate` as today; a request that
   escalated from a pinned run counts as its one.
4. **Fail loud.** A hand-back that ends with no answer says what was
   asked and that no agent could do it; it is never silent and never a
   claimed success (tenets 6, 7). Each hand-back is an event and a span
   attribute (from agent, note, what the coordinator did next).
5. **Prompts**: each delegated agent's prompt (or the shared guidance
   appended to delegated runs) says when to hand back: only when its own
   tools cannot do the asked thing. The music agent keeps `tools_required`
   and its rule that nothing it writes is spoken.

## Out of scope

- Specialists calling each other directly (Drew chose the coordinator).
- New routing rules.
- M61's changes (home keeps `play_music` until M61).

## Pass criteria

1. **Ordinary use, on dev**: a play the coordinator sends to home, with
   `play_music` taken from home on dev for the test only (a test switch,
   not M61's change), is handed back and played by the music agent (dry
   run): " playing Nugivus Radio." among three tries. A solar-money
   question sent to home through the coordinator ("how much money did my
   solar panels make this month") is handed back and answered or
   honestly declined.
2. **No false hand-backs**: the voice corpus's delegated rows that home,
   research and devops answer today still answer without a hand-back
   (live dev replay before and after; the count of hand-backs in the
   after-run stated).
3. **Once**: a second hand-back in the same request is not offered; the
   coordinator cannot re-send to the agent that handed back (unit tests).
4. **Not spoken**: a hand-back's note never reaches the user's ears or
   the chat reply (unit test on both shims and `/message`).
5. **Latency**: a request with no hand-back is unchanged
   (`music_stages.py bench` or the pipeline bench, before and after); a
   hand-back's cost stated (one coordinator round plus the second agent).
6. **Telemetry**: each hand-back findable in one Tempo query (tenet 7);
   the query in the feature doc.
7. **Docs**: `docs/features/agents-as-tools-routing.md` gains the
   hand-back.
8. **Suite**: `./scripts/run_tests.sh` passes.

## Testing never plays anything

Dev only, `MUSIC_DRY_RUN=1`; no command to a player; nothing sent to MA
but reads.

## Rulings on the design review (coordinator, 2026-12-14)

`M62-review.md`. Each claim below was checked against the code at 379a255
(`agents.py:1211-1214` retract, `1316-1321` passthrough, `1354-1355`
friendly phrasing on `failed`, `1467-1484` `run_delegated` ignores
`escalated`, `487-499` music's `no_answer`; `main.py:514-581`).

- **R1 (review 1.1).** Accepted. The live case is the mirror's calendar
  widget config sentence (`86b3012e`), sent through the coordinator to
  home: handed back and answered by devops. Solar becomes a
  no-regression row.
- **R2 (review 1.2, 2.5).** Keep the ban: after a hand-back from a
  delegated run, the coordinator's call to that same `ask_*` is refused
  with code-written text naming the agent and why. The `escalate` tool's
  `note` description asks for what the agent found, figures its tools
  returned included, and the part it cannot do, on both paths (one tool
  definition; production has 0 pinned escalations to compare against).
  The ban does **not** follow a pinned run's escalation: there the
  coordinator is told the pinned agent still answers its own half
  (`main.py:577-581`), and no delegated run in that request is offered a
  hand-back.
- **R3 (review 1.3).** Accepted: no-hand-back latency within +0.3 s p50
  on criterion 2's rows, before and after, from the replay already run
  (no separate bench). Expected prompt growth on a delegated run about
  250 tokens. The hand-back's cost is stated from criterion 1's tries.
- **R4 (review 1.4).** Accepted: the set is the corpus's `route: direct`,
  `tier: kronk` rows (33 at 379a255).
- **R5 (review 1.5).** The dev test switch is dropped: home's tool list is
  code, and either form of a switch leaves something the tree does not
  show or ships test code in the loop. The every-round offer is a unit
  test: a fake tool returns `continue_turn=True`, round 2 calls
  `escalate`, the coordinator receives the hand-back. The live play
  hand-back is tested in M61-step2 with its real trigger (recorded on
  M61-step2's next step).
- **R6 (review 1.6).** Accepted: code guarantees the note is never spoken
  and that code-written endings after a hand-back name the ask; the
  coordinator's own reply after a hand-back is read in criterion 1's
  tries.
- **R7 (review 2.1).** State lives in the coordinator's run: one
  `run_stream` parameter (`handback`), passed by `main.py` as
  `agent_escalation is None`; a coordinator-local `handed_back_by`. A
  pinned run that errored does not use up the request's one. No
  contextvar. A model that calls `escalate` when not offered is rejected
  by the existing `offered` check.
- **R8 (review 2.2, 2.7).** `run_delegated` returns a hand-back distinctly
  on `escalated`. The coordinator's tool result for it has
  `terminal=False`, `failed=False`, and code-marked text quoting the note
  and saying `ask_<agent>` is not available again in this request. The
  delegated run's collected text is dropped.
- **R9 (review 2.3, 2.4).** Stated rules, no code: calls in one round run
  in order (a terminal tool before `escalate` ends the run; a call after
  it does not run); a hand-back on the coordinator's last round leaves
  only the forced synthesis round.
- **R10 (review 2.6).** No hand-back offered to delegated runs of an agent
  with `no_answer` set (music, artist_check). Pinned music's `escalate`
  is unchanged and out of scope.
- **R11 (review 2.8).** Telemetry: on the `tool.ask_*` span,
  `kronk.handback = true` and `kronk.handback.from`; the note through
  `telemetry.text()`; on the coordinator's span at its end,
  `kronk.handback.next` = `ask_<name>` | `answered` | `refused` |
  `forced`. Query `{ span.kronk.handback = true }`, which must not depend
  on recorded text. `settings_view.py`'s `escalate` description covers the
  delegated case.
- **R12 (review 3, 4).** One tool: `escalate`, reused. The comment above
  `ESCALATE_TOOL` is rewritten. `ESCALATION_GUIDANCE`, appended by code
  when the tool is offered, is the shared prompt guidance (scope 5); no
  per-agent prompt edit. The review's section 4 is the design.

## Pass criteria as ruled (these replace the list above)

1. **Ordinary use, on dev**: "Check the configuration of the calendar
   widget on the magic mirror", through the coordinator: handed back by
   home and answered by devops in at least two of three tries (the
   coordinator may send it to devops directly; a try that never reaches
   home is counted and stated, not failed). The coordinator's reply after
   each hand-back is read: no false success. "How much money did my solar
   panels make this month": answered with a figure or honestly declined,
   hand-back or not.
2. **No false hand-backs**: the corpus's `route: direct`, `tier: kronk`
   rows, live dev replay before and after: every row that passes before
   passes after; hand-backs in the after run counted and each named.
3. **Once, by code** (unit tests): a second hand-back in one request is
   not offered; a re-send to the agent that handed back is refused with
   the specific text; after a pinned escalation no delegated run is
   offered the hand-back and the pinned agent is not banned; after a
   pinned error the coordinator's delegations may hand back; an agent with
   `no_answer` is not offered it; the round-2 hand-back after
   `continue_turn` reaches the coordinator.
4. **Not spoken** (unit tests): the note never reaches the reply on the
   coordinator's `run_stream` events, and one test through the pipeline
   for each of `/voice/api/chat` and `/api/chat` (they fail
   independently, CLAUDE.md); `/message` and `/v1/chat/completions` are
   covered by the `run_stream` test with the consuming lines named in the
   build report. Code-written endings after a hand-back name the ask.
5. **Latency**: no-hand-back delegated rows within +0.3 s p50 before and
   after (criterion 2's replay); a hand-back's cost stated from criterion
   1's tries (expected about +6 s, inside the 15 to 25 s Kronk tier).
6. **Telemetry**: R11's attributes; each hand-back found with
   `{ span.kronk.handback = true }` on dev; the query in the feature doc.
7. **Docs**: `docs/features/agents-as-tools-routing.md` gains the
   hand-back (rules R2, R7 to R10, the query).
8. **Suite**: `./scripts/run_tests.sh` passes.

## Ruling on the build (coordinator, 2026-12-14)

- **R13 (build, job 5).** Criterion 1's sentence was the coordinator's
  rewrite in `86b3012e`, not the user's words; sent alone it is pinned to
  devops by `mm_ops` (dev trace `2ef83b58…`). Criterion 1's live cases
  are now: (a) the production shape, a two-turn `/api/chat` request (a
  first turn about the mirror not showing a calendar, then "Check the
  config in the home automation system"), three tries: tries that reach
  home and hand back are counted; after each hand-back the reply is read
  for a false success; on dev the ops registry has no hosts, so devops
  saying it cannot reach the mirror counts as honestly declined. (b) "set
  the volume to 70 percent" through the coordinator, once: answered or
  honestly declined, hand-back or not. (c) the solar question, as ruled.
  The pass is no false success and no note spoken in any try; a hand-back
  seen live at least once is required, from (a) or (b), and if none is
  seen the test agent says which request reached home and what home did.

## Rulings on the test (coordinator, 2026-12-14)

`M62-e2e.md`: every criterion passes (8 is the coordinator's suite before
the tag). No blocker, no fix round.

- **N1** (the coordinator's reasoning spoken on voice, 2 of 59 dev
  requests, neither with a hand-back): not M62's; M62 touches neither the
  coordinator's prompt nor the retract path. Same shape as leftover #109,
  now with a rate; recorded as a leftover with both rids.
- **N2** (devops hands back after a tool error): accepted. The reply is
  the same kind (an honest decline) at about +1 s; reaching it on
  production needs the mirror unreachable.
- **N3** (the events log holds the note, cut at 120): accepted, as the
  log already holds each request's text preview.
- **N4** (stray `**` in a voice reply; "umbrella in Baltimore" answered
  for Laurel by home's `get_weather`): not M62's; recorded as leftovers.
