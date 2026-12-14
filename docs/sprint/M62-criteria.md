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
