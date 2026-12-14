# M62 design review: a delegated agent hands an ask back to the coordinator, once

Reviewer: Opus 5.5, 2026-12-14. Read: `docs/sprint/M62-criteria.md` (at
7618134), `docs/sprint/M61-criteria.md` ruling 1.4, `orchestrator/agents.py`,
`orchestrator/main.py`, `orchestrator/telemetry.py`, `orchestrator/settings_view.py`,
the dev prompts (`../kronk-config/dev/prompts/`), `tests/voice_corpus.jsonl`,
`docs/features/agents-as-tools-routing.md`. No code, config, test or prompt
changed.

## 0. What was measured, and how

Only what decides the design (WORKFLOW.md, "Measure once" point 4).

**Production, how often a delegated run ends where a hand-back would change
the outcome.** Source: the production orchestrator's `kronk.events` lines in
journald (`journalctl CONTAINER_TAG=kronk-orchestrator-1`), which reach from
2026-11-16 22:21 to 2026-12-14 12:21 UTC. Grouped by `rid`; a request is
"delegating" when the coordinator emitted a `tool_call` for an `ask_*` tool.
For each, the trace (`trace_id` from the events) was read from Tempo
(`localhost:3200/api/traces/<id>`) for the `tool.ask_*` span's input and
output and the delegated agent's own tool spans. Production records span text
(6 of 66 older traces have none).

- 66 delegating requests; `ask_home` 44, `ask_music` 10, `ask_research` 9,
  `ask_devops` 3. **Every one made exactly one `ask_*` call** (66 of 66).
- Delegated runs that ended on "I can't" with no tool call: 3, all home.
  - `86b3012e` "Check the configuration of the calendar widget on the magic
    mirror" → home: "I don't have the ability…". devops holds this
    (its description names the calendar config). **A hand-back changes this
    one.**
  - `65e05e70` "set the volume to 70 percent" → home: "I cannot set the
    volume to a specific percentage…". No agent can. A hand-back adds a
    round and the same answer.
  - `4633a14f` "List Pandora radio stations that are easygoing…" → home
    declined. No agent can (music has only `play_music`).
- Delegated home plays that failed: 6 (`44e724cd` Parastella, `86a105b1`,
  `76d275ed` Hotel Costas, `a8219933` Nugivus, and two `[Tool play_music
  error: ]`, `6a4e95ef`, `cdda74fb`). **A hand-back as scoped changes none of
  them today**: home's `play_music` is terminal (`agents.py:1327`), so the
  failed result is spoken and the run ends before the model sees it. The
  hand-back reaches these only when the tool result continues the turn,
  which is M61-step2's change (ruling 1.4), or when home has no play tool
  (criterion 1's switch).
- `ask_music` failures: 2 of 10 (`Nujibis`, `Nujibus`, not found). No other
  agent plays music better, so a hand-back from music changes nothing.

So today M62 by itself changes 1 request in 66 (the mirror calendar config).
Its value is that M61-step2 depends on it.

**Dev, one request** (`/dev/api/chat`, 2026-12-14 12:27 UTC, trace
`fa63775ca3d7b150af39e70b164b5adf`): "how much money did my solar panels make
this month". The coordinator split it itself: `ask_home` with "Total solar
energy production in kWh for this month" (home: `solar_energy`, 385.4 kWh),
then `ask_research` for the Laurel, MD rate, then answered ($77.08), 14.5 s.
No hand-back would have been offered or needed. No other dev request was
sent.

**Latency figures from the same production events** (medians): coordinator
plan round 1.9 s (66); `ask_home` 4.3 s (44); `ask_music` 3.9 s (10).

## 1. Criteria that cannot be checked as written, or contradict

### 1.1 Criterion 1's solar case does not reach the hand-back

`M62-criteria.md`, pass criterion 1, second sentence. The coordinator
decomposes the money question on its own (measured above: `ask_home` for kWh,
then `ask_research`). Whether a hand-back happens depends on the coordinator
sending the whole question to home, which it did not. The criterion as
written ("is handed back") fails on a correct answer.

Change: replace it with the live case M62 alone changes, `86b3012e`'s
sentence ("Check the configuration of the calendar widget on the magic
mirror" through the coordinator to home): handed back and answered by
devops, among three tries. Keep the solar question only as a no-regression
row: "answered with a figure or honestly declined, hand-back or not".

### 1.2 Criterion 3's ban on the same agent contradicts the composite case and main.py's escalation text

Scope 3 and criterion 3: "the coordinator may not send the request to the
agent that handed it back (refused with a specific error)". The case
escalation was built for (`agents.py:638-647`, trace 02e8b817) is a composite
where the agent that hands back holds half the answer: home has the kWh,
not the rate. If home hands back the whole money question, the coordinator
needs home again for the kWh, and the ban refuses it. The pinned path says
the opposite today: `main.py:577-581` tells the coordinator "ask_{agent} still
answers its own domain".

The ban is still worth having for the play case (a 4B coordinator re-sending
a play to `ask_home` gets home's failure again). Two ways to keep both:

- (a) Keep the ban; the note carries what the agent found. The `note`
  parameter description, on delegated runs, asks for "what you found, with
  any figures your tools returned, and the part you cannot do". Then the
  coordinator does not need home again. Cost: one parameter description;
  the 4B model's note quality is untested.
- (b) Drop the ban; rely on once-only. The second home run is not offered
  the hand-back, so it answers its half or fails on its own terms. Bounded
  by the coordinator's `max_rounds` (3).

Recommend (a): it keeps scope 3 and Drew's "once" readable. State
explicitly that the ban does **not** apply to a pinned run's escalation
(the coordinator is told to use that agent for its own half, `main.py:580`),
which the criteria leave open.

### 1.3 Criterion 5 asks for "unchanged" with a bench that does not run the changed path

Every delegated run's prompt grows by `ESCALATE_TOOL` and
`ESCALATION_GUIDANCE` (about 1,050 characters, roughly 250 tokens). Home's
delegated prompt is about 4,000 tokens with 0 cached (dev events above), so
the cost is prefill of ~250 tokens per delegated run: small, not zero.
"Unchanged" is not checkable without a tolerance. `music_stages.py bench`
runs the corpus's `play_music` rows, most of which pin to the music agent
and never reach a delegated run; `pipeline_bench.sh` is barred in agent
briefs and clears chat history.

Change: "a request with no hand-back is no more than +0.3 s p50 on the
delegated rows of criterion 2's replay, before and after" (the replay is
already run twice; no separate bench). The hand-back's cost stated from the
criterion 1 runs. Expected: home's round to the hand-back (~3 s) + one
coordinator round (1.9 s median) + the second agent (`ask_music` 3.9 s
median), about +6 s over a direct `ask_music`; `a8219933` took 5.0 s, so
about 11 s, inside the 15–25 s Kronk tier (tenet 12).

### 1.4 Criterion 2's set is not in the corpus as named

"The voice corpus's delegated rows that home, research and devops answer
today". The corpus has no `research` or `devops` row that reaches a
delegated run: its `research` (1) and `devops` (2) rows are pinned
(`expect.route` is the agent). The rows that reach the coordinator are the
`expect.route = "direct"`, `expect.tier = "kronk"` rows: 33 (11 `play_music`,
7 `control_music`, 5 `now_playing`, 1 `update_magicmirror`, 1 `rate_music`, 9
with no tool; 3 of them xfail).

Change: "the corpus's `route: direct`, `tier: kronk` rows (33): every row
that passes before passes after with no hand-back; hand-backs in the after
run counted and each named". The pinned research/devops rows are unaffected
(pinned runs keep `escalate` as today).

### 1.5 Criterion 1's test switch tests round 1; ruling 1.4 needs a later round

The paragraph "Since these criteria were written" requires the hand-back on
every round, including after `continue_turn`. Home without `play_music`
exercises only a round-1 hand-back. The round-N case is what M61-step2 uses.

Two findings:
- **Every round already gets it, structurally.** `agent_tool_defs` is built
  once per run (`agents.py:1021-1025`) and sent in every round's
  `llm.stream` call (`agents.py:1113`); the `escalate` branch is checked per
  tool call in every round (`agents.py:1224`). Adding it to a delegated
  run's tool list puts it in every round with no extra code. Not in the
  forced synthesis round (`agents.py:1391`, `tools=None`), which is right.
- **Test it as a unit test**, not live: a fake tool returning
  `continue_turn=True`, then the model calls `escalate` in round 2; assert
  the coordinator receives the hand-back. Add that to criterion 3's unit
  tests.

The switch itself: home's tool list is code (`agents.py:479`), not config,
so "a test switch on dev" means either an env var in the agent loop that
production also ships, or an uncommitted edit built into the dev image and
reverted. The first ships test code in the agent loop (least surprise); the
second leaves dev in a state the tree does not show. If 1.1's replacement
(the mirror calendar sentence) is taken, the live round-1 case needs no
switch, and the play hand-back is tested live in M61-step2 with its real
trigger. Recommend dropping the switch; if the coordinator keeps it, name
which form in the criteria.

### 1.6 Criterion 4's "never a claimed success" is a model output, not a code check

Scope 2 makes the re-pick a model decision. When the coordinator answers
itself after a hand-back, nothing in code can tell "I can't" from a false
"Playing Nugivus Radio" (tenet 6). Code can guarantee two things only: the
note never reaches the user (criterion 4's test), and the paths code writes
(forced synthesis, an empty reply) after a hand-back say what was asked and
that no agent could do it.

Change: criterion 4 reads "the note is never spoken; the code-written
endings after a hand-back name the ask; the coordinator's own reply after a
hand-back is read in the criterion 1 tries (no false success among them)".

## 2. Cases the scope leaves undecided

### 2.1 Where the once-per-request state lives

The coordinator runs once per request (`main.py:625`), after at most one
pinned run (`main.py:514`). Every `ask_*` call runs sequentially inside that
one coordinator loop (`agents.py:1240-1290`). So the state needs no
contextvar:

- `run_stream` gets one parameter for the coordinator, e.g.
  `handback: bool`: may its delegations be offered the hand-back. `main.py`
  passes `agent_escalation is None` (a pinned escalation counts as the one;
  a pinned **error** does not, `main.py:584-605`, so its fallback coordinator
  may still delegate with a hand-back; say so).
- Inside the coordinator's loop, a local `handed_back_by: str | None`. Each
  `ask_*` passes `allow_escalation=(handback and handed_back_by is None)` to
  `run_delegated`; a hand-back sets `handed_back_by`. A second `ask_*` in the
  same round sees it, since calls are processed in order.
- A model that calls `escalate` when it was not offered is already rejected
  by code: the branch needs `allow_escalation` (`agents.py:1224`), so the
  call falls to the `offered` check (`agents.py:1233`) and gets
  `TOOL_REJECTED_TEXT`. "Not offered" is enforced, not asked.

The shims need nothing: each request is one `_run_pipeline` call; HA resends
the whole conversation, and a new turn ("try again") is a new request with
its own once. A contextvar would work but hides state the parameter shows.

### 2.2 What the coordinator's `ask_*` result looks like, and why it is not spoken

Today `run_delegated` ignores an `escalated` event (`agents.py:1469-1478`
handle token, retract, error, done only). A delegated run that called
`escalate` would end with its text retracted (`agents.py:1211-1214`), so
`run_delegated` returns `"[home agent returned no response]", False, True`
(`agents.py:1482-1483`): a failure. `run_delegated` has to catch `escalated`
and return the note distinctly (a fourth field, or a small result object).

The result the coordinator reads, decided in the criteria:
- `terminal=False`: so `delegated_terminal` stays false and
  `terminal_passthrough` (`agents.py:1316-1321`) never fires. This is the
  whole of "not spoken": the note goes into the coordinator's `messages` as a
  tool result (`agents.py:1358-1362`) and is never yielded as a token.
- `failed=False`: with `failed=True` on the speech mount,
  `errors.FRIENDLY_TOOL_PHRASING` ("This tool failed. Tell the user it didn't
  work…", `errors.py:239`) is appended (`agents.py:1354-1355`), which pushes
  the coordinator to apologize instead of picking again.
- Text, marked as code-written: e.g. `[home handed this back: "<note>". Pick
  another specialist or answer yourself; ask_home is not available again in
  this request.]`.

All four entrypoints consume only `token` (and `retract` on `/message` and
the voice stream) from `_run_pipeline` (`main.py:827-835`, `1001`, `1018`),
and the note is never a token, so one unit test of the coordinator's
`run_stream` events covers them. Criterion 4 names "both shims and
`/message`"; `/v1/chat/completions` is a third shim. Either test all four
consumers or state that the run_stream test covers them, with the line
references.

### 2.3 The hand-back alongside other tool calls in one round

Calls run in order (`agents.py:1217`):
- a terminal tool before `escalate` ends the run first; the hand-back is
  never seen;
- a non-terminal tool before it runs (side effects included: home's
  `shopping_list_add` is not terminal), and its result is lost to the
  coordinator unless the note carries it (1.2 (a));
- calls after `escalate` never run.

Same as the pinned path today. Recommend stating it as the rule, with no
code for it.

### 2.4 The hand-back on the last round

- The delegated agent's last tool round: the call is handled inside the
  loop, so it works. The forced synthesis round has no tools, so no
  hand-back there.
- The coordinator's last round (`max_rounds` default 3): if an `ask_*` in
  round 3 is handed back, the next call is forced synthesis without tools
  (`agents.py:1391`), and the coordinator answers from the note. Production
  made one `ask_*` per request in 66 of 66, so a hand-back lands on round 1 or
  2 in ordinary use. Recommend a stated limit, not code.

### 2.5 A pinned run that escalated, then the coordinator delegates

Per scope 3, no delegated run is offered the hand-back (2.1). The pinned
agent is not banned (1.2). Spell both out; the current criteria imply the
first and contradict themselves on the second.

### 2.6 The music agent

Music is `tools_required` (`tool_choice: "required"`, `agents.py:1034`) and
`no_answer` (`agents.py:487-499`). Adding `escalate` to its tool list gives
the grammar an exit that is always legal: a model that would otherwise take
the candidate round (M43) can hand back instead. In production 10 of 10
`ask_music` calls were plays, and its 2 failures had no better agent.

Note that pinned music runs are offered `escalate` today: `main.py:514-517`
passes `allow_escalation=True` for every pinned agent, music included
(0 escalations in production's events, per the criteria).

Recommend: delegated runs of an agent with `no_answer` set (music,
artist_check) are not offered the hand-back; scope 1 says "every agent
run through an `ask_*` tool" and should say "every delegated agent except
music". Whether pinned music keeps `escalate` is out of M62's scope; record
it if the coordinator wants it looked at.

### 2.7 Streaming

A delegated run's tokens never reach the user: `run_delegated` collects them
(`agents.py:1467-1478`); only the coordinator's own events are yielded
upward. The coordinator's text in the round that called `ask_*` is retracted
before the tool runs (`agents.py:1211-1215`). So no new retract handling:
`run_delegated` drops its collected text on `escalated`. Unlike the pinned
path (`main.py:568-573`, where pinned tokens before `escalate` are already on
the wire), nothing streamed has to be taken back.

### 2.8 Telemetry fields

Today `escalate` emits an `escalate` event and ends the agent span with
`[escalated] <note>` (`agents.py:1228-1229`); no span attribute. For
criterion 6, the criteria should name:
- on the `tool.ask_*` span: `kronk.handback = true`, `kronk.handback.from`;
  the note through `telemetry.text()` (it is model-written text; with
  `TELEMETRY_RECORD_TEXT` off it is dropped, `telemetry.py:199-204`), so the
  query must not depend on it;
- "what the coordinator did next" is known only later: on the root span at
  the end, `kronk.handback.next` = `ask_<name>` | `answered` | `refused`
  (a ban hit) | `forced` (round budget);
- the query: `{ span.kronk.handback = true }`.

`settings_view.py:106` describes `escalate` as "any pinned specialist
(top-level runs only)" and needs the delegated case.

## 3. One tool or two

Reuse `escalate`. Reason from the code: `run_stream` does not need to know
whether it is pinned or delegated. It already yields `escalated` and returns
(`agents.py:1224-1231`); the difference between the two paths is who consumes
the event: `main.py:534` (re-enter at the coordinator) or `run_delegated`
(return the note as the tool result). The change in `run_stream` is the
condition under which it is offered; the tool's description and
`ESCALATION_GUIDANCE` ("hand this request to the Kronk coordinator… part of
it needs data or tools outside your domain") fit both. A second tool would
duplicate the definition, the guidance, the branch and the event, and give
the 4B model a second name for the same act.

Two adjustments, both text: the comment above `ESCALATE_TOOL`
(`agents.py:638-647`, "the coordinator and ask_*-delegated runs never see
it") becomes wrong and must be rewritten; and the `note` description changes
per 1.2 (a), for both paths or delegated only.

Criterion 5 (prompts) is met by `ESCALATION_GUIDANCE`, which code appends
when the tool is offered (`agents.py:1041-1042`): one shared guidance, no
per-agent prompt edit. The live dev prompts carry nothing that contradicts
it (`home.md` and `coordinator.md` read; the coordinator's "never ask an
unrelated specialist" sits fine beside a re-pick).

## 4. A simpler design

The pieces above add up to:

1. `run_delegated(agent, task, context, allow_escalation=False)` passes the
   flag to `run_stream` and returns a hand-back distinctly on `escalated`.
2. The coordinator's loop holds `handed_back_by`; offers the hand-back to an
   `ask_*` while it is None, the coordinator run's `handback` flag is set,
   and the agent has no `no_answer`; refuses a re-send to `handed_back_by`
   with specific text.
3. `main.py` passes `handback=agent_escalation is None` to the coordinator.
4. Telemetry attributes (2.8); the `ESCALATE_TOOL` comment and settings view
   text.

No contextvar, no new tool, no prompt edits, no new event type, no shim
change. That is the design the criteria should name.

## 5. Findings, by file and line, and the change to the criteria

| # | Where | Finding | Change to the criteria |
|---|---|---|---|
| 1.1 | criteria, pass 1 | Solar case: the coordinator splits it itself (dev trace `fa63775c…`) | Replace with the mirror calendar config sentence (`86b3012e`) → devops; keep solar as no-regression |
| 1.2 | criteria, scope 3 / pass 3; `main.py:577-581` | Ban on the handing-back agent breaks the composite case; contradicts the pinned path's text | Keep the ban, note carries findings (`note` description); ban does not apply after a pinned escalation |
| 1.3 | criteria, pass 5 | "Unchanged" with no tolerance; the bench does not run delegated paths | +0.3 s p50 on the replay's delegated rows; hand-back cost ~+6 s stated |
| 1.4 | criteria, pass 2; `tests/voice_corpus.jsonl` | No delegated research/devops rows | Name the set: `route: direct`, `tier: kronk`, 33 rows |
| 1.5 | criteria, "Since these criteria were written"; `agents.py:1021-1025`, `1113` | Every-round offer is structural; the switch tests round 1 only; the switch is code | Unit test for round-2 after `continue_turn`; drop the switch or name its form |
| 1.6 | criteria, pass 4 | "Never a claimed success" is the model's reply | Split into code checks and the criterion 1 read |
| 2.1 | `main.py:625`, `agents.py:1240-1290` | State location unsaid | Coordinator-local + one `run_stream` parameter from `main.py`; pinned error does not count |
| 2.2 | `agents.py:1467-1484`, `1316`, `1354` | `run_delegated` turns `escalated` into a failure; `failed` triggers friendly phrasing | Hand-back result: `terminal=False`, `failed=False`, code-marked text; test covers all four consumers |
| 2.3 | `agents.py:1217-1231` | Same-round calls | State the order rule; no code |
| 2.4 | `agents.py:1391` | Coordinator's last round | Stated limit (66/66 one ask) |
| 2.6 | `agents.py:487-499`, `1034`; `main.py:514-517` | Music with `tools_required` gets a free exit | No hand-back offered to `no_answer` agents |
| 2.8 | `agents.py:1228`; `telemetry.py:199`; `settings_view.py:106` | No span attribute today; note is text | Name the attributes and the query; update settings view text |
| 3 | `agents.py:638-647` | One tool suffices | Reuse `escalate`; rewrite its comment |
