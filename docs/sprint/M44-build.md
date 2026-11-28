# M44 step 1 build: the music agent answers without reasoning

Build agent, 2026-11-28. Spec: `docs/sprint/M44-criteria.md` (scope 1 to
5, criteria 1, 6, 7; rulings on the design review), pointers from
`docs/sprint/M44-review.md`.

## What changed

- **Schema.** `orchestrator/config_loader.py:167` `Thinking`, beside
  `MaxRounds`: `default: bool = True`, one `bool | None` per agent and the
  coordinator, `music: bool | None = False`, `for_agent(name)` as
  `MaxRounds`'. Wired at `AgentLoop.thinking` (`config_loader.py:192`), so
  the key is `tuning.agent_loop.thinking`. No new validation code:
  `_Strict` rejects `'false'`, `0` and unknown names with file and line.
- **Shipped default.** `config/tuning.yaml:25-35`, a `thinking:` block
  under `agent_loop` (`default: true`, `music: false`), a comment on each
  key with the measured figures and the rollback. Equals the built-in
  default (test). Live directories untouched; neither has the block, so
  the built-in default is what runs on dev now and on production after
  the deploy.
- **`llm.stream`** (`orchestrator/llm.py:24`, `:40-41`) takes
  `thinking: bool = True` and forwards it to `_stream_body` only when
  false, as `tool_choice` is; `_stream_body` (`llm.py:58`, `:92-95`) adds
  `"chat_template_kwargs": {"enable_thinking": False}` to the payload only
  then. With true, the kwargs and the payload are as before. `llm.complete`
  untouched.
- **`run_stream`** (`orchestrator/agents.py:853-858`) reads the value once
  per run by `agent.name` from `config_loader.current()` and builds
  `think = {} if thinking else {"thinking": False}`, passed to the round
  call (`agents.py:884`) and the forced call (`agents.py:1160`). Both
  generation spans get `"thinking": <bool>` in their metadata
  (`agents.py:879`, `:1156`), so `child_generation` puts `kronk.thinking`
  on them. No `AgentConfig` field; `test_m21_pins` unchanged and passing.
- **Docs.** `docs/features/voice-music-control.md`, "One music path",
  a "Reasoning off" paragraph: the setting, why, the measured figures (the
  LiteLLM pair from the criteria and this build's dev check, marked as
  such), gemma-4-e4b only, the rollback, and that a `thinking:` block in
  `kronk-config/prod` makes a rollback to item-M43 or older refuse (unknown
  key) until the live commit is reverted. `docs/features/config-directory.md`
  names `agent_loop.thinking` beside `max_rounds` in its schema bullet (the
  doc lists no tuning keys otherwise).

Not changed: the music agent's prompt, tools, round budget, `tool_choice`;
any other agent's reasoning; llama units; `scripts/music_stages.py`.

## Tests

New, `tests/test_m44_thinking.py` (offline: one `httpx.AsyncClient`
stand-in serves the LiteLLM stream, telling agents apart by system
prompt, and tool_service's `/music`; the request body is asserted as
`_stream_body` builds it):

- `test_music_rounds_one_and_two_carry_the_switch`: round 1 search answers
  undecided with candidates, round 2 picks; both bodies carry
  `chat_template_kwargs`, both keep `tool_choice: "required"`.
- `test_the_home_agents_body_is_todays`: home's body keys are exactly
  `model, messages, stream, tools, tool_choice`.
- `test_coordinator_to_ask_music_carries_it_on_the_inner_calls_only`
  (`run_delegated`): coordinator body without the key, both music bodies
  with it.
- `test_the_forced_call_carries_it_for_an_agent_set_off`: temp tuning with
  `max_rounds.devops: 1` and `thinking.devops: false`, an unoffered tool
  call spends the round, the tool-less forced call carries the key.
- `test_music_true_in_a_reloaded_tuning_puts_reasoning_back` (criterion
  6): `thinking: {music: true}`, reload reports
  `agent_loop.thinking.music: False -> True`, no `chat_template_kwargs` on
  either music body.
- `test_llm_stream_passes_the_switch_only_when_off`.
- `test_the_llm_span_carries_the_value`,
  `test_the_forced_calls_span_carries_the_value`: `kronk.thinking` on the
  round spans and the forced span (in-memory exporter).
- `test_shipped_file_equals_the_builtin_default`,
  `test_a_bad_value_names_file_and_line` (`'false'`, `0`, a word),
  `test_an_unknown_agent_name_names_file_and_line`.

Changed:

- `tests/test_config_loader.py` `test_max_rounds_names_are_the_agents`:
  `Thinking`'s field names equal `MaxRounds'`.
- `tests/test_m43_music_agent.py`
  `test_every_music_round_is_required_and_other_agents_send_auto`: music's
  `llm.stream` kwargs now include `thinking: False`, the intended change.
- `tests/test_m43_music_agent.py` fixture `live_copy`: it builds "a live
  directory as today" from the shipped files by cutting `max_rounds.music`
  and asserts no `music:` line is left; it now cuts the `thinking:` block
  too, which the live directories also lack. Without that, three M43
  tests errored on the fixture's assert, not on behaviour.

Suite: `./scripts/run_tests.sh`: 8914 passed, 3 skipped, 62 xfailed
(3 min 51 s), before commit `a62d328`. A first run with this report
already in the tree, uncommitted, failed one test:
`tests/test_m34_work_db.py::test_criterion_2_every_difference_from_the_old_reader_has_a_class`,
`AssertionError: {'GONE': ['items[M44].steps[M44-build.md]']}`. The old
reader saw the working tree's report, the import at HEAD did not. With
the report moved out, the suite passed; with it committed, that test
passes (checked after this commit).

## Premise check on dev (step 5)

Dev pair rebuilt from the working tree (`docker compose --profile dev up
-d --build tool_service-dev orchestrator-dev`); `MUSIC_DRY_RUN=1` on
tool_service-dev. Player state read from HA before the play: no music
player playing; `media_player.upper_shield` and `upper_shield_2` showed
`playing` (the TVs; read only, nothing sent). The play named the kitchen
instead of the brief's basement theater, to keep clear of anything near a
TV; dry run either way.

| request (dev `/message`) | trace | span | `kronk.thinking` | output tokens | `llama.predicted_ms` | span ms | prompt / cached |
|---|---|---|---|---|---|---|---|
| "play the song Spirit on the Water by Bob Dylan in the kitchen" | `aaf3cb90627947f7be3f4fb4474bb936` | music round 1 (`plan_1`) | false | 31 | 181 | 994 | 1,299 / 0 |
| "what is the weather" | `eda63f04113b31eaacbde3159fcc1468` | home round 1 (`plan_1`) | true | 144 | 1,571 | 4,171 | 4,140 / 0 |
| same | same | home round 2 (`synthesis`) | true | 93 | 1,015 | 1,550 | 4,862 / 4,140 |

Reply to the play: "Dry run: would play the track Spirit On The Water by
Bob Dylan on the Kitchen speaker. Nothing was sent to the speaker." Whole
request 1.65 s. One call, so no figure here is a bench figure; the music
span's 994 ms is mostly a cold prompt (0 cached), generation is 181 ms.

## Not settled

- The forced call never passes `max_tokens` (before this step too); not
  touched.
- Talkie with `thinking: false` is unchecked, as the criteria say.
- The two dev requests used session `m44-build-check` in
  `data/dev/sessions.db`.
