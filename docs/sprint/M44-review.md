# M44 step 1 design review: the music agent answers without reasoning

Reviewer, 2026-11-28. Read: `docs/sprint/M44-criteria.md`,
`orchestrator/llm.py`, `orchestrator/agents.py`, `orchestrator/config_loader.py`,
`config/tuning.yaml`, `orchestrator/telemetry.py` (`child_generation`),
`orchestrator/settings_view.py` and `config_files.describe_keys`,
`tool_service/main.py` `ask_style_or_named`, `litellm/config.yaml`,
`litellm/hooks.py`, `orchestrator/main.py` (routed agent and direct
dispatch), the live `kronk-config/{prod,dev}/tuning.yaml`. No code changed.

**Verdict: the design works.** The key reaches llama.cpp on a streaming
request with tools and `tool_choice: "required"` (section 3). Two criteria
need rewording before the build (1.1, 1.2); the rest are notes.

## 1. Criteria that cannot be checked as written

1.1 **The music agent has no forced-synthesis call.** `agents.py:1127-1131`:
an agent with `no_answer` (music, `agents.py:330`) ends an exhausted budget
on its code-written sentence and returns before the forced call at
`agents.py:1153`. Scope 2 ("each round and the forced-synthesis call") and
scope 4 ("round 1, round 2 and forced synthesis") name a call that never
happens for music.
*Change:* scope 4 tests music round 1 and round 2 (round 2 needs a stubbed
`play_music` returning candidates, `continue_turn`), and tests the forced
call on another agent name set to `thinking: false` in a temp config
directory with `max_rounds: 1` and a stubbed tool-call round. Scope 2 keeps
"every model call" as the rule for any agent; it is one code path.

1.2 **"The bench shows which calls had it" (scope 3) has no reader.**
`scripts/music_stages.py:159-161` reads `kronk.round` and `kronk.phase`, not
any new attribute. Either add `kronk.thinking` to the stage row (a code
change in `scripts/`, in scope only if the criteria say so) or drop "and the
bench" and let the trace carry it.
*Change:* drop "and the bench" from scope 3; criterion 1 already checks
the trace. The bench's `output_tokens` p50 dropping from 186 is the signal.

1.3 Criterion 2's p90 threshold is written as a difference. State it: at
most 1,953 ms.

1.4 Criterion 4, "(3, 0 recorded, 1)": "0 recorded" reads as "none
recorded" or "zero, as recorded". Say which.

## 2. Cases the scope leaves undecided

2.1 **Where the value is read.** Two precedents in `run_stream`:
`prompt_and_rounds` (`agents.py:525-536`) reads the per-request config but
only for registry agents; `voice.max_reply_tokens.for_agent(agent.name)`
(`agents.py:850`) reads it by name for any agent. Use the second: once per
run, from `config_loader.current()`, by `agent.name`. Then every round and
the forced call of one run agree across a mid-run reload, test-built agents
pick it up by name (needed for 1.1), and no `AgentConfig` field is added
(the M21 pin `tests/test_m21_pins.py:403-411` dumps AgentConfig fields per
agent; a field would need a pin update for no gain).
*Change:* add to Decisions: "read once per run by agent name, like
`max_reply_tokens`; no AgentConfig field".

2.2 **Coordinator → `ask_music` (run_delegated).** `agents.py:1046-1048`
runs the registry music agent through `run_stream`; with 2.1 it gets the
switch with no extra code. 26 of 103 bench rows go this way. *Change:* one
test in scope 4 goes coordinator → `ask_music` and checks the inner body
carries the key and the coordinator's does not.

2.3 **Routed / pinned music agent** (`main.py:480-500`,
`allow_escalation=True`, adds the escalate tool). Same path, covered by
2.1. Nothing to decide.

2.4 **Home agent's `play_music`** (a play the coordinator hands to
`ask_home`, M43 F3, `agents.py:308-310`). Home keeps reasoning: out of
scope by "any other agent". Those plays stay at today's speed and do not
count toward criterion 2's row set. *Change:* say so in Out of scope, so
the after-bench's home rows are not read as a miss.

2.5 **Direct dispatch** (`main.py:750-787`): a routing rule's tool call
with no model round. Nothing to send. Nothing to decide.

2.6 **Live directories lack the key.** Neither `kronk-config/prod` nor
`kronk-config/dev` `tuning.yaml` has `agent_loop.thinking`; they also lack
M43's `max_rounds.music: 2` and run on the built-in default today. So the
built-in default is what takes effect on deploy, as scope 1 intends, and
`/settings` shows the values as "code default". The rollback is adding a
`thinking:` block with `music: true` under `agent_loop`, not editing a
line. *Change:* scope 1's rollback text says "add", and names that the edit
on production is the operator's (a state-changing `/settings` save or a
commit in `kronk-config/prod`).

2.7 **Built-in default vs shipped file.** `config/tuning.yaml`'s header
promises "a key left out takes its built-in default, which is the value
written here"; `tests/test_config_loader.py:359-364` checks an empty file
equals `Tuning()`, but nothing checks the shipped file equals `Tuning()`.
*Change:* scope 4 adds `load(shipped).tuning.agent_loop.thinking ==
Thinking()` and extends `test_max_rounds_names_are_the_agents`
(`tests/test_config_loader.py:353`) to the new model's field names.

2.8 **Schema shape.** `MaxRounds` (`config_loader.py:146-164`) is
`default` plus `int | None` per agent. The new model mirrors it:
`default: bool = True`, per-agent `bool | None`, `music: bool | None =
False`. `_Strict` (`config_loader.py:139`) rejects `"false"` and `0` with
file and line, and unknown agent names as "unknown key". No new
validation code.

2.9 **`talkie` runs a different server** (`litellm/config.yaml:10-14`).
The schema will allow `talkie: false`; nobody has checked that template
with the kwarg. Out of scope; note in the feature doc that the switch was
measured on gemma-4-e4b only.

2.10 **`/settings`.** `describe_keys` (`config_files.py:533-561`) walks
nested models generically and the page prints values with
`JSON.stringify` (`static/settings.html:112`). A nested `thinking` block
shows with no extra work, as `false`/`true`, source "code default" until
a live file carries it.

2.11 **Span attribute.** `child_generation` maps `metadata` keys to
`kronk.<key>` (`telemetry.py:335-337`) and `_attr_value` keeps bools
(`telemetry.py:162`). Adding `"thinking": <bool>` to the metadata at
`agents.py:871` and `agents.py:1147` gives `kronk.thinking` on both calls.
No telemetry change.

## 3. Does the key reach llama.cpp? Yes

Nothing in the path rewrites it. `litellm/hooks.py:57-62` touches only
`data["messages"]`. `drop_params: true` (`litellm/config.yaml:16`) did not
drop it. The production precedent (`tool_service/main.py:2425-2431`) is
non-streaming with no tools, so it did not settle this case; the requests
below do.

Two requests (of three allowed), straight to
`http://127.0.0.1:8002/v1/chat/completions`, model `gemma-4-e4b`,
`stream: true`, `temperature: 0`, `tool_choice: "required"`, one tool
`play_music` (`query`, `media_type` enum, `area`), system "You play music.
Call play_music.", user "Play the song Spirit on the Water by Bob Dylan in
the kitchen". Figures from llama.cpp's `timings` on the finish chunk.

| | `chat_template_kwargs` | wall | `predicted_n` | `predicted_ms` | reasoning streamed | finish | tool call |
|---|---|---|---|---|---|---|---|
| 1 | `{"enable_thinking": false}` | 0.35 s | 35 | 187 | 0 chars | `tool_calls` | `play_music {"area":"kitchen","media_type":"track","query":"Spirit on the Water by Bob Dylan"}` |
| 2 | absent | 2.18 s | 294 | 2,019 | 885 chars `reasoning_content` | `tool_calls` | identical |

The grammar still forces the call with reasoning off, and `timings` still
rides on the finish chunk (M42's reader in `llm._stream_body` is unaffected).

## 4. A simpler design

None simpler that meets "byte for byte" for the other agents. The smallest
build: `llm.stream(..., thinking: bool = True)`, added to the `cap` dict
only when false, as `tool_choice` is (`llm.py:33-35`), and put into the
payload in `_stream_body` beside `max_tokens`; `run_stream` reads the value
once (2.1) and passes `thinking=False` only when false, so the true path's
call is unchanged at the call site, too. Three touched functions, one new
pydantic model, one tuning block. `llm.complete` (`llm.py:177`) has no
caller in `orchestrator/` or `tool_service/`; leave it alone.
