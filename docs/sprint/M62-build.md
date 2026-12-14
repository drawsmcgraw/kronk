# M62 build: a delegated agent hands an ask it cannot do back to the coordinator, once

Build agent, 2026-12-14. Built to `docs/sprint/M62-criteria.md`, "Rulings on
the design review" (R1 to R12) and "Pass criteria as ruled"; design from
`docs/sprint/M62-review.md` section 4.

Commits: `d95507f` (before replay), `4edf394` (code, tests, feature doc),
and this report (with a one-line doc fix, below).

## Job 0: the before replay (criterion 2)

- Dev pair checked before the run: `kronk-orchestrator-dev-1` and
  `kronk-tool_service-dev-1` created 2026-12-14 12:05 UTC; every file in
  both images' `/app` compared byte for byte with the tree at `1de7b7f`:
  0 differences (the commits after the build, `82cb796` to `1de7b7f`,
  touched no orchestrator or tool_service file after the image was made;
  the image's corpus copy equals `tests/voice_corpus.jsonl`).
  `MUSIC_DRY_RUN=1` in both containers.
- Rows: `expect.route == "direct"` and `expect.tier == "kronk"`: **35** at
  `1de7b7f` (the review counted 33 at 379a255; 3 are xfail).
- Command: `python3 scripts/voice_replay.py --label m62-pre` with one `--id`
  per row.
- Result file: `docs/bench/voice_replay_2026-12-14_123258_m62-pre.json`
  (commit `d95507f`).
- Outcome: `{'pass': 17, 'skip': 15, 'xfail': 2, 'xpass': 1}; executed 20,
  checked read-only 0; players unchanged (16 checked)`. 14 of the 15 skips
  are "fuzzy local match ... while a player is active; not executed" (a
  player was playing); 1 is `inc-1017-try-playing-it-ytm` (needs history).
  The after run's executed set depends on whether a player plays then: the
  test agent compares row by row on the rows both runs executed.

## Job 1: what was built

### `orchestrator/agents.py`

- **Comment above `ESCALATE_TOOL`** rewritten (`agents.py:639-662`): one
  tool, two consumers (pinned run re-enters at the coordinator; delegated
  run hands back through `run_delegated`), once per request, the order rule
  within a round (R9), the `offered` check for an unoffered call (R7).
- **`note` description** (R2), one definition for both paths
  (`agents.py:680`): "One sentence: what you found, with any figures your
  tools returned, and the part of the request you cannot do."
- **Loop texts** (`agents.py:781-805`): `HANDBACK_RESULT_TEXT` (R8, the
  coordinator's `ask_*` result: code-marked, quotes the note, says
  `ask_<agent>` is not available again), `HANDBACK_REFUSED_TEXT` (R2, the
  ban), `HANDBACK_NO_ANSWER_TEXT` and `FRIENDLY_HANDBACK_NO_ANSWER` (R6,
  the code-written ending after a hand-back, naming the ask).
- **Helpers**: `_handback_next` (`agents.py:1014`), the coordinator's first
  move after a hand-back; `_handback_ending` (`agents.py:1024`), the
  ending through `errors.failure_text` with event `handback_no_answer`.
- **`run_stream(..., handback: bool = False)`** (`agents.py:1042`, R7),
  docstring entry beside the event list. Run-local state at
  `agents.py:1167-1170`: `handed_back_by`, `handed_back_ask`,
  `handback_round`, `handback_next`. No contextvar.
- **The offer** (`agents.py:1384`): `offer = handback and handed_back_by is
  None and not sub.no_answer` (R7, R10), passed to
  `run_delegated(..., allow_escalation=offer)`. The tool list is built once
  per run and sent every round, so the offer holds on every round of the
  delegated run, including after `continue_turn` (ruling on M61 1.4).
- **The hand-back result** (`agents.py:1388-1396`): on a note,
  `handed_back_by` is set, `result = HANDBACK_RESULT_TEXT`, `failed` and
  `delegated_terminal` stay False (so no `terminal_passthrough`, no
  `FRIENDLY_TOOL_PHRASING`), event `handback`, span attributes (R11).
- **The ban** (`agents.py:1328-1343`): a call to `ask_<handed_back_by>`
  in the same round or a later one is refused before it runs:
  `HANDBACK_REFUSED_TEXT`, event `handback_refused`, a `tool.ask_*` span
  with `kronk.handback.refused = true` (not marked ERROR). It sits after
  the `offered` check and before the duplicate-call check, so an identical
  re-send gets the refusal, not the duplicate text.
- **What the coordinator did next** (`agents.py:1245-1246`, `1491-1492`,
  `1566-1574`): set on the first round after the hand-back's round, or
  `forced` at forced synthesis; written at the end of the coordinator's run
  as `kronk.handback.next` on `agent.coordinator`, with event
  `handback_next`; `none` if the run ended first (error, deadline).
- **Endings that name the ask** (`agents.py:1270`, `1533`, `1560`): an
  empty reply, a scrubbed forced synthesis, and an empty forced synthesis
  after a hand-back end on `_handback_ending` instead of the empty-reply
  marker or "I ran out of research steps".
- **`Delegated` and `run_delegated`** (`agents.py:1580-1626`): a NamedTuple
  `(text, terminal, failed, handback)`; `run_delegated(...,
  allow_escalation=False)` passes the flag to `run_stream` and returns
  `Delegated("", False, False, note)` on `escalated`, dropping the collected
  text (R8). `run()` returns `.text`.

### `orchestrator/main.py`

- `agent_escalation` is declared before Phase 2 (`main.py:499`), so it
  exists on the direct route too; the coordinator call passes
  `handback=agent_escalation is None` (`main.py:636`). A pinned error
  leaves it None (R7). The pinned path's escalation text, which tells the
  coordinator `ask_<agent>` still answers its own domain, is unchanged:
  with `handback=False` no ban can arise (R2).

### `orchestrator/settings_view.py`

- `escalate`'s "offered to" (`settings_view.py:106-109`) names pinned
  specialists and ask_* specialists except `no_answer` ones until the
  request's hand-back. The escalation guidance's note covers both. The
  three hand-back texts are listed with the loop texts
  (`settings_view.py:145-154`).

### Telemetry (R11)

On the coordinator's `tool.ask_<agent>` span: `kronk.handback = true`,
`kronk.handback.from = <agent>`, `kronk.handback.note` via
`telemetry.text()` (absent with `TELEMETRY_RECORD_TEXT` off). On
`agent.coordinator`: `kronk.handback.next` = `ask_<name>` (or another
tool's name) | `answered` | `refused` | `forced` | `none`. Query
`{ span.kronk.handback = true }`, which reads no text.

## Job 2: tests

`tests/test_m62_handback.py`, 24 tests (fakes, the `no_network` fixture, no
sockets). The fake model tells runs apart by the tools offered.

Criterion 3, once by code:
- second hand-back not offered: `test_a_second_handback_is_not_offered`
  (`:138`; also checks `ESCALATION_GUIDANCE` is absent);
- re-send refused with the specific text: `:151` (next round), `:161` (same
  round);
- after a pinned escalation no delegated run is offered it and home is not
  banned: `:225`, through `/api/chat`; and an unoffered `escalate` is
  rejected, not handed back: `:174`;
- after a pinned error the coordinator's delegation may hand back: `:237`;
- `no_answer` agent not offered: `:189` (music);
- round-2 hand-back after `continue_turn` reaches the coordinator: `:198`.

Criterion 4, not spoken:
- `run_stream` events carry no note: `:250`, and R8's result shape on both
  styles (`:119`: exact text, no friendly rider, not terminal);
- through the pipeline on `/voice/api/chat`, `/api/chat`, `/message` and
  `/v1/chat/completions`: `:256` (the brief asked for the two shims; the
  other two cost nothing to add);
- code-written endings name the ask: `:266` (voice friendly, `/api/chat`
  debug), `:275` (forced synthesis).

R11: `:323` (attributes with recorded text off and on), `:338`
(`answered`, `refused`), `:347` (no hand-back, no attributes).

Each rule was undone once in the code and the file run (scratch copies,
restored and compared byte for byte after). Every mutation failed at least
one test: offer ignores `handed_back_by` (1 test), ban removed (3),
`no_answer` offered (1), `failed=True` on the hand-back (1, the friendly
case), `terminal=True` (21), `main.py` always `handback=True` (1),
`handback=False` after a pinned error (1), `run_delegated` ignoring
`escalated` (14), no ending on an empty round (2), no ending at forced
synthesis (1), escalate honoured in round 1 only (1), no span attribute
(2), wrong `next` (3).

Existing tests changed:
- `tests/test_retract.py:112`, `tests/test_error_surfacing.py:552`,
  `tests/test_m43_music_agent.py:268`, `:780`: unpack four fields.
- `tests/test_m21_pins.py`: the pins caught the `note` description change
  on every menu that offers `escalate` (5 pipeline variants, 2 menus).
  Fixtures not regenerated (their README says so); `_pre_m62_tools` puts
  the old description back and fails if `escalate` changed otherwise, as
  M43 and M48 did; docstring paragraph added.
- `tests/test_agentic_loop.py`: docstring of
  `test_escalate_tool_only_offered_on_top_level_runs` corrected.

## Job 3: docs

`docs/features/agents-as-tools-routing.md`: update note at the top, section
"The hand-back (work item M62)" (`:119`) with the rules R2, R7 to R10, the
cost, and "Finding a hand-back" (`:187`) with the attributes, the events and
the Tempo queries. In this report's commit the existence query was changed
from `!= ""` to `!= nil` (both parse on Tempo 3.1.1; `nil` is the TraceQL
form for "attribute present").

## Job 4: suite

`./scripts/run_tests.sh`, last line:

    9496 passed, 3 skipped, 33 xfailed, 6 warnings in 234.85s (0:03:54)

## Job 5: dev rebuild and the one live check

`docker compose --profile dev up -d --build tool_service-dev
orchestrator-dev`: orchestrator-dev rebuilt and recreated, tool_service-dev
unchanged (no tool_service change). The new image holds
`HANDBACK_RESULT_TEXT`; `MUSIC_DRY_RUN=1` in both; dev `/api/status`
reports `music_dry_run: true`.

One request, `POST http://localhost/dev/api/chat`, "Check the configuration
of the calendar widget on the magic mirror": rid `106cd484`, trace
`2ef83b58a81e70b7b77f8d5264ba0a1a`, 3.3 s.

**It never reached the coordinator.** `route_shortcut` rule `mm_ops` pinned
it to devops (routing.py:432, the mirror-word rule, in place since July).
devops called `remote_exec` (`cat /home/pi/MagicMirror/config/config.js`
on `magicmirror`); dev tool_service answered `HTTP 404: unknown host
'magicmirror' — known hosts: (none configured)`, so nothing reached the
Pi; devops replied it could not access the host. No hand-back was offered
(pinned run, `escalated: false`). The hand-back end to end was not seen
live; per the brief, one try only.

Why the ruled sentence does not go through the coordinator: production's
`86b3012e` was not that sentence. From production's events and its trace
`d60a563f1df78517330ebf069331264a` (2026-12-05 14:24, web UI): the turn
before (`eda25565`, 36 s earlier) asked about the mirror not showing a
calendar (`messy` → coordinator, answered without a tool); the request
itself was "Check the config in the home automation system", which routed
`direct`; the coordinator wrote "Check the configuration of the calendar
widget on the magic mirror in the home automation system." as `ask_home`'s
query. The review took home's query for the user's words.

**For the coordinator (criterion 1):** as ruled, all three tries will be
pinned to devops by `mm_ops` and never reach home, so "handed back by home
in at least two of three" cannot be met by that sentence. Recommendation:
send the production shape to dev, a history turn about the mirror's
calendar and then "Check the config in the home automation system" (the
`/api/chat` shim takes the messages array; `voice_replay.py --history` does
the same). Second, dev's ops registry has no hosts, so on dev "answered by
devops" can only be devops saying it cannot reach the mirror; whether that
counts as answered is for the criteria.

## Criterion 4: where `/message` and `/v1/chat/completions` consume `run_stream`'s events

The coordinator's events reach the transports only through
`_run_pipeline`'s coordinator loop (`main.py:640-665`), which forwards
`narration`, `delegating` (as a stage), `token`, `retract` and an `error`
rendered as a token. The hand-back note is never any of these: it is a tool
message inside `run_stream`.

- `/message`: `main.py:824-840` (`stream()`), `token` at `main.py:835`,
  `retract` at `main.py:837`.
- `/v1/chat/completions`: `_kronk_pipeline_tokens` keeps only `token`,
  `retract`, `deadline` (`main.py:981`); `_openai_pipeline_stream` sends
  only `token` (`main.py:1004-1008`); the non-streaming branch collects
  those chunks (`main.py:1065-1078`).
- The two Ollama shims, for completeness: `_ollama_collect`
  (`main.py:1181-1186`) and `_ollama_speech_stream` (`main.py:1271-1291`).

## Decisions the criteria left to me

1. **`run_delegated` returns a NamedTuple** `Delegated(text, terminal,
   failed, handback)` rather than a separate return type; four call sites
   in tests unpack four fields.
2. **What "next" records**: the coordinator's first move on the first round
   after the hand-back's round (a call later in the hand-back's own round
   was decided before the note was seen). A tool other than `ask_*` is
   recorded by its name (`news_brief`); `none` if the run ends first.
3. **The ban is checked before the duplicate-call check**, so an identical
   re-send gets the specific refusal.
4. **A refused call is not `failed`** and its span is not ERROR: the
   friendly "tell the user it didn't work" rider would push an apology
   over a re-pick.
5. **Which code-written endings name the ask**: the empty reply, the empty
   forced synthesis and the scrubbed forced synthesis. A model-server error
   after a hand-back keeps today's error path (rendered by `main.py`, rid
   included): it is a failure of the server, not "no agent could do it".
   The ask named is the query the coordinator sent the agent that handed
   back, cut to 200 characters.
6. **`ESCALATION_GUIDANCE` unchanged.** It still says "a one-sentence note
   of what you CAN provide and what you cannot"; the `note` description now
   asks for figures too. The two read together; changing the guidance is a
   prompt change on pinned runs as well, and R12 named no edit to it.
7. **No ROADMAP or criteria edit**: those are the coordinator's.

## Questions

None for Drew. Criterion 1's live sentence is a finding for the
coordinator, above.
