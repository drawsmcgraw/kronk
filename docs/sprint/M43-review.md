# M43 design review

Reviewer: design review agent, 2026-11-28. Read: `docs/sprint/M43-criteria.md`,
`docs/plans/MUSIC_ONE_PATH_PLAN.md`, WORKFLOW.md step 3, and the code the
criteria name. Read-only outside the repo: the LiteLLM v1.88.1 package inside
`kronk-litellm-1` (`docker exec … grep/sed`), the llama.cpp b9611 binaries
(`strings`) and the b11413 source tree beside them, the
`llama-gemma4-e4b` journal (chat format lines only), and the Home Assistant
2026.5.4 package inside `homeassistant`. No request to LiteLLM, llama.cpp,
either orchestrator, tool_service or HA; no Tempo query; the voice-run
record was not opened.

## Verdict

**Build with named changes** (listed at the end). The shape is right and
scope 4 is the smallest loop change. Two findings change what gets built:

1. **The incident sentence will not carry its room to Kronk.** The
   blueprint's `kronk_text` trusts the `area_or_player_name` slot, which in
   the incident holds "Water by Bob Dylan". The hand-off text is the bare
   sentence, so Kronk plays the right song on its default player, not in
   the kitchen. Criterion 2 assumes a text the blueprint does not produce.
2. **The candidate round reopens the free-text exits.** Round 2 with no
   tool call, a duplicate call, or the forced-synthesis round after the
   budget all let the model's own text be spoken after a candidate list.
   That is decision #40's false "Playing…" on the new path. Making every
   music round `required`, and giving the music agent a code-written answer
   in place of forced synthesis, closes all three. It also simplifies scope 5.

## The coordinator's six questions

### 1. Does `tool_choice: "required"` reach llama.cpp and get honoured?

**LiteLLM v1.88.1 passes it unchanged.** The model is `openai/gemma-4-e4b`
with `supports_function_calling: true` (`litellm/config.yaml:2-7`). In the
image, `tool_choice` is in the OpenAI provider's supported-params list
(`/app/litellm/llms/openai/chat/gpt_transformation.py:156`), and
`_map_openai_params` copies any supported param as it is (`:207-211`).
`validate_chat_completion_tool_choice` returns a string untouched
(`/app/litellm/utils.py:8112-8113`). The one place LiteLLM pops
`tool_choice` is for providers without function calling
(`utils.py:3977-3983`, Ollama), which does not apply. `drop_params: true`
drops only unsupported params. `"auto"` takes the same path today.

**llama.cpp b9611 parses it and runs the Gemma 4 handler that enforces it.**
The b9611 source is not on disk. The binary carries
`common_chat_tool_choice_parse_oaicompat` and the string "required"
(`libllama-common.so.0.0.9611`), the server carries "tool_choice param
requires --jinja flag" (`libllama-server-impl.so`; tools work today, so
jinja is on), and the live journal shows every request using
`Chat format: peg-gemma4`. b9611's libllama-common contains
`common_chat_params_init_gemma4` and the `'<|tool_call>call:'` literal, the
same PEG handler as the newer tree. In b11413
(`llama-b11413-src/common/parsers/gemma4.cpp`), `required` sets the
tool-call repeat's minimum to 1 (`:271`), returns `start + thought +
tool_call` with no free-text branch (`:275-277`), and turns the grammar
non-lazy (`:296`). Reasoning is still allowed before the call, so
`--reasoning-budget 256` is unaffected.

What is not proven: that b9611's copy of that function has the same three
lines. The parse and the handler exist in b9611. I can't read its body.
Criterion 5's "the request as llama.cpp logs it" can't be met: the unit runs
without verbose logging (`~/.config/systemd/user/llama-gemma4-e4b.service`
has no `-v`), and changing the unit is out of bounds for agents. A single
ordinary try can't tell "honoured" from "the model called a tool anyway".
**Change:** criterion 5 states the check as two direct LiteLLM calls with
the music agent's tool menu and a user message with nothing to play ("hello
there"): `required` returns a tool call, `auto` returns text. No tool is
executed, nothing plays. Without that, the fixed-sentence guard stands alone
and the report says so, as scope 5 already provides.

Side note for the builder: llama.cpp defaults `parallel_tool_calls` to the
template's capability (`tools/server/server-common.cpp:1321` in b11413), so
a round can hold two `play_music` calls. Scope 3's "first call of a turn"
and "second undecided search is terminal" already cover that. Say it in the
unit tests.

### 2. Is "a terminal tool's result may say not-terminal" the smallest loop change?

Yes. The terminal branch is one `if fn_name in agent.terminal_tools`
(`orchestrator/agents.py:1010`); a `ToolResult` field read there is a
two-line change, and `run_delegated`'s terminal relay (`:1001-1006`,
`:1153`) needs nothing because a candidate round stays inside the music
agent's own run. Name the field so its default keeps every existing result
terminal (for example `continue_turn: bool = False` on
`tools.ToolResult`, `tools.py:499-504`), and the loop must keep the
`ToolResult` rather than unpack it to text at `:978-979`.

A second, non-terminal search tool is worse against Drew's words. With
`find_music` + `play_music` the 4B model is free to search first on every
request, which adds a round to every play. Drew asked for one play tool that
searches and a second round only when the search can't decide. One tool
with a candidate result does exactly that.

What scope 4 leaves undecided is **where the turn's state lives.** Scope 3
needs two per-turn facts: which candidates were offered, and whether an
undecided search already happened. `tools.execute(name, args)`
(`tools.py:1057`) is stateless, and `tool_service` should stay stateless. A
ContextVar set inside `run_stream` (an async generator) leaks into the
caller's context. **Change:** the loop creates one small per-run object
(for example `tools.Turn`) and passes it to `execute`. Only `play_music`'s
handler reads or writes it, so the loop stays free of music logic. Decide
this in the criteria. A builder left alone will put the URI check in the
loop.

### 3. Does anything rely on a missing prompt file being an error?

Yes. Four things:

- `tests/test_config_loader.py:108` `test_missing_prompt_file_is_an_error`
  asserts the error. It becomes the warning test. Keep a test that a
  present, invalid file is still an error.
- **The startup fallback.** A load with any problem makes the whole config
  fall back to built-in defaults at startup (`config_loader.py` docstring,
  "Rules", first point). Today, a tag that adds an agent and deploys
  against `kronk-config/prod` would be refused by `deploy_tag.sh plan`
  (`config_check.py` runs the tag's loader). If it got through anyway,
  production would start on every code default, with every live prompt and
  tuning edit ignored. Scope 7 removes that hazard for prompts. It is the
  stronger reason for the rule, and the criteria should say so.
- **`/settings` shows the source per load, not per file.**
  `settings_view.py:237` sets `prompt_source` from `cfg.source`, so a
  defaulted `music` prompt in a `files` load would read "file". The loader
  needs to record which prompts it defaulted (a set on `Config`), and the
  view reads that.
- **`/settings` cannot create the file today.** For an absent file the
  view sends `blob: None` (`settings_view.py:214`). The save computes the
  current blob as `blob_sha(b"")` (`settings_save.py:210`), so
  `base_blob != current_blob` (`:213`) and the save is refused as a
  conflict (409). Absent and absent must compare equal. Also, a prompt file
  must open with a `<!-- header -->` (`config_loader.py:377-378`), so the
  editor for an absent prompt must start from the release's shipped
  `config/prompts/music.md`, header included, not from the bare default
  text.

`scripts/config_check.py` already prints loader warnings
(`config_check.py:37-38`, `:67`) and `deploy_tag.sh` prints its output
(`deploy_tag.sh:131-133`), so the plan output gets the warning once
`load()` puts it in `cfg.warnings`.

**Rollback.** While `prompts/music.md` is absent, rollback to item-M42 is
clean. The tag's `_strays` only errors on a prompt file it doesn't know
(`config_loader.py:479-482`). Once anyone saves the music prompt on
production `/settings`, rollback to item-M42 is refused by the plan check
("unknown prompt file"). The same holds for a `music:` line in live
`tuning.yaml`: `MaxRounds` is strict (`config_loader.py:143-153`, `_Strict`),
so M42's loader rejects the key. Neither is wrong, but the promotion's
rollback note must name both and the undo (`git rm` or a revert commit in
the live directory). Narrower rules I considered, a per-agent "may be
absent" list or tag-aware loading, add ceremony and protect nothing the
warning doesn't. Keep scope 7 as written.

Scope 7 is silent on one case: `/dev/settings` must not offer to save the
music prompt during build and test. A save would put the file in
`kronk-config/dev` (a live directory edit, out of scope) and stop dev
measuring the code default.

### 4. Does removing `play_music` from home break anything?

- **`music_another` direct call: no.** `_direct_dispatch` runs
  `tools.execute` with no agent tool list (`main.py:459-466`,
  `:750-783`); the route only labels the `tool_call` event. It never reaches
  the candidate path (kind `another` doesn't resolve a name).
- **M36 history: no.** `sessions.specialist_turns` is not agent-specific
  (`sessions.py:113`). "Play that album in the basement" matches the music
  rule and goes to the music agent with the same turns.
- **Weather context: correct as is.** It's injected only for `home`
  (`agents.py:773`); the music agent shouldn't get it.
- **Telemetry and reports: nothing keys on agent `home` for music.**
  `music_stages.py` names LLM stages by the nearest `agent.*` span
  (`:134-136`, `:155`), so the post-bench shows `llm_music_round_1` where
  the pre-bench shows `llm_home_round_1`. No tool joins the two by row;
  criterion 3's token comparison is the test agent joining the two JSON
  files on `id`. Say so. `voice_tracer.is_music_run` keys on the tool name,
  not the agent (`voice_tracer/main.py:405-409`). The Grafana dashboards
  don't name `home`.
- **Tests that will fail, and need a ruling:**
  - `tests/test_m21_pins.py` pins home's rendered prompt, every agent's
    tool menu (home's, and the coordinator's `ask_home` description), the
    set of agents and the tuning values against fixtures written once at
    M21 (`tests/fixtures/m21/README.md`: "Do not regenerate"). M43 changes
    all four. M36 and M37 kept the fixtures and taught the test their
    delta; that does not scale to a new agent and a rewritten home prompt.
    **Change:** the criteria rule how. My recommendation: rewrite the three
    fixtures in the build commit, README naming M43 and why, and the build
    report lists the variant keys whose hash changed (only `home*`, the
    coordinator scenarios that carry home's menu, and the new `music*`).
  - `tests/test_voice_corpus.py:33-37` has its own rule→route table;
    `music_url`, `music_another` and `music` change there too.
  - `tests/test_config_loader.py` checks `MaxRounds` field names against
    `AGENTS` (`MaxRounds` docstring, `config_loader.py:144-146`).
- **Coordinator prompt: nothing names `play_music`.** Shipped and live
  `coordinator.md` say "music" among household data (`:14`) and send
  playback to `ask_home` (`:19`), which stays right.
- **The one real risk.** Live `home.md` keeps its `play_music`
  instructions (the decision). If the coordinator sends a play to
  `ask_home`, home calls `play_music`, the loop rejects it (`agents.py:932-944`),
  and the next round is free text, which can claim it played. Pinned
  plays no longer reach home, so this happens only through the
  coordinator. **Change:** criterion 6 adds a small check: three messy play
  sentences (route `direct`, rule `messy`) on dev reach `ask_music`, not
  `ask_home`, and `tool_rejected` with `agent=home, tool=play_music` is
  counted across the after-runs. Escapes are counted, not fixed in this
  item unless they happen.

### 5. The blueprint input in HA 2026.5.4

**`default: []` works.** `BlueprintInputs.inputs_with_default` fills a
missing input from its `default` when the key is present (`CONF_DEFAULT in
blueprint_input`, a membership test, not truthiness;
`homeassistant/components/blueprint/models.py:156-167`). `validate()`
raises `MissingInput` only for an input with no default (`:169-174`). The
default isn't checked against the selector (`schemas.py:84`,
`cv.match_all`). So the existing automation, whose stored inputs lack
`kronk_plans_types`, loads with `[]`. Without the default it would fail to
load, so the default is load-bearing; the test should assert it.
`automation.reload` resets the blueprint cache
(`components/automation/__init__.py:405-407`), so `docker cp` plus reload
picks up the file with no restart, as the criteria say. Read it through a
variable (`plans: !input kronk_plans_types`), then `trigger_id in plans`.
`!input` cannot appear inside a template.

**Skipping the playlist library lookup for a planned type is right.** The
lookup (`mass_assist_kronk.yaml:425-450`) exists only to decide play here
or hand to Kronk. For a planned type the answer is already Kronk.
Smallest edit: add `and trigger_id not in plans` to the lookup's condition,
and `or trigger_id in plans` to the hand-off condition at `:454`. That
reuses the existing `conversation.process` step, so the tracer's
`handed_to_kronk` outcome needs no change (`voice_tracer/convert.py:339-342`
keys on any `conversation` call).

**`kronk_text` breaks the incident (finding 1).** Rung 1 is
`{%- if area_or_player_name -%}{{ trigger.sentence }}`
(`mass_assist_kronk.yaml:415`). The track sentence's slot is a wildcard
after "in|on|using [the]" (`:205`), so "Spirit on the Water by Bob Dylan"
fills it with "Water by Bob Dylan". The hand-off is the bare sentence;
`conversation.process` carries no device; Kronk plays on
`MUSIC_DEFAULT_PLAYER`. Every title holding " on ", " in " or " using ",
the types this rollout turns on, hits rung 1 the same way. **Change:** for
the hand-off text, rung 1 applies only when the named target resolved
(`player_entity_id_by_player_name or player_entity_id_by_area_name` not
empty); otherwise fall through to rungs 2-5. A correctly named room is
unchanged, and the bogus slot is still in the sentence for the model to
read whole. `tests/test_blueprint_handoff.py` gets the incident sentence
from the kitchen satellite and asserts the text ends "in the Kitchen".
Criterion 2's hand-off text is then what the blueprint sends.

**`audiobook` should not be offered.** `play_music`'s `media_type` enum has
no audiobook (`tools.py:263-266`), and the resolver searches artist, album,
track, playlist (`tool_service/main.py:2216`). Handing audiobooks to Kronk
would break them. Drop it from the input's options, or keep it and exclude
it from the leftover's second stage by name. Also, "artist … using radio
mode" loses `radio_mode` on the Kronk path (no such tool argument). That is
for the second stage, not now; name it in the leftover.

The test harness renders the blueprint's variables through a stand-in
template engine (`tests/test_blueprint_handoff.py:12-18`,
`tests/ha_template_env.py`). Criterion 9's "parses as HA reads it" means
that stand-in plus YAML with `!input`, not HA's engine. Fine, but the
branch choice is an action condition, which the harness doesn't evaluate
yet. The builder extends it to render the two `if` templates. Say so.

### 6. Will the M42 measurement misread runs after the hand-over?

Not misread, but mixed. A planned track or album becomes path
`blueprint_then_kronk` (`convert.py:409-412`) with no
`ha.music_assistant.play_media` span, so no `blueprint_attempt` stage
(`music_stages.py:306-311`). That is correct. The `blueprint_then_kronk`
bucket in `summarize` (`music_stages.py:391-392`) then mixes planned
hand-offs with today's catch-all, loose and failed-play hand-offs, which
take different routes (often the coordinator). Before/after p50s for
"handed off" stop comparing like with like. And the leftover's rule ("three
real handed-off track or album runs read played == asked") has no field to
select on: the row carries the trigger only inside the `blueprint_attempt`
stage (`:311`), which planned runs lack. **Change:** `measure_run` puts
`bp.trigger_id` on the row (`bp_trigger`) and `summarize` splits
`blueprint_then_kronk` by planned versus other. That's a few lines in
M42's script with a unit test; it belongs in M43 because M43 creates the
mix.

The bench is unaffected: it posts to `/dev/voice/api/chat` directly and
never passes through the blueprint. `bench_verdict` reads the last
`music.dry_run` span (`music_stages.py:579-590`), so a candidate turn's
pick is what gets graded.

## Criteria that cannot be checked as written

- **Criterion 2, "the tool_service request line".** The line logs
  `query`, `media_type`, `player`, `shuffle` and not `artist`
  (`tool_service/main.py:1610-1611`). Either the line gains `artist=`
  (one-line change, named in scope 2), or criterion 2 reads the
  `tool.play_music` span's input, which carries the model's arguments
  (`agents.py:963`). Do both.
- **Criterion 2's hand-off text** is not what the blueprint sends for the
  incident (finding 1). It becomes checkable once rung 1 is fixed.
- **Criterion 5, "the request as llama.cpp logs it".** Not logged at the
  unit's level, and agents may not change the unit. Use the paired
  required/auto check in question 1.
- **Criterion 6, "taste … still run with no model".** The `taste` rule has
  no direct call; it pins home and runs a model round
  (`routing.py:416-417`). Write "taste still pins home" instead.
- **Criterion 8, "`deploy_tag.sh plan` for the tag".** The tag exists only
  at promotion, and agents don't run deploy. It's the coordinator's check
  at promotion. Move it there. The build agent runs `config_check.py
  --code <tree> --dir <copy of prod>`, which is the same check.

## Cases the scope leaves undecided

1. **The `/music` interface for candidates and picks.** Today
   below-threshold answers 502 with a sentence (`tool_service/main.py:1678-1679`),
   and `MusicRequest` has no URI field (`:1306-1315`). A `music_resolve.Query`
   only takes a URI from a pasted YouTube Music link (`music_resolve.py:167-171`);
   `library://album/42` as `query` would be searched as text. Decide: an
   opt-in request field (for example `candidates: int`, default 0) that
   makes below-threshold return 200 with `status: "undecided"` and the
   ranked list (`Resolution.ranked` exists, `music_resolve.py:363`), plus a
   pick field that plays a given URI and media type with resolve skipped and
   verify kept. Opt-in, so `/music/voice` (`main.py:1851-1864`), direct
   dispatch and the M11 shadow see today's behaviour byte for byte.
2. **Pick by index, not URI.** The model copying a URI like
   `ytmusic://album/MPREb_…` from a tool result is the weakest step on a 4B
   model, and the "only offered URIs" check exists only because it can copy
   wrong. Number the candidates 1-5 and let `play_music` take `pick: 1..5`.
   The handler maps it through the turn's state, so an unoffered item
   can't be expressed at all. "Pick by URI" is the plan's wording, not
   Drew's; his condition, a second round only when the search can't decide,
   holds either way. Recommended.
3. **What a refused pick says.** Scope 3 says "refused" but not whether
   it's terminal. Make it terminal with the same "I couldn't tell which one
   you meant…" sentence; a second chance is a third round.
4. **Round 2 with no tool call, a duplicate call, the forced round.** With
   `max_rounds.music = 2`, the exits after a candidate list are: a round-2
   text reply (spoken as is, `agents.py:875-895`); round 2 repeating round
   1's arguments (`DUPLICATE_CALL_TEXT`, `:951-952`, not terminal, so the
   loop ends and forced synthesis speaks free text, `:1046-1121`); and
   round 2 with any other non-terminal call. Each can say "Now playing".
   See the simpler design below.
5. **`query` holding the artist too.** With `artist` passed, `normalize`
   sets name = text = query (`music_resolve.py:182-183`), and the search
   variants become just that text (`:403`). A model that sends query "Spirit
   on the Water by Bob Dylan" and artist "Bob Dylan" scores worse than
   either form alone. Decide: the tool strips a trailing " by <artist>" from
   `query` when it matches `artist`, with a unit test. The tool
   description says "query is the title or name, never the artist".
6. **The fixed sentence's cause.** "I didn't catch what to play." is
   already tool_service's stripped-request refusal (`agents.py:140`,
   `tool_service/main.py:1693`). Same words for two causes is fine for the
   listener; tenet 7 needs a distinct event (`music_no_tool_call`, with the
   model's text through `telemetry.text`) so the two are told apart in one
   step.
7. **The shadow on a candidate turn.** Each `/music` call schedules an M11
   shadow record (`tool_service/main.py:1562-1581`), so a candidate turn
   writes two for one utterance. Harmless if the pick request carries a
   marker the shadow skips; decide which, or accept and say so in
   `music-measurement.md`.
8. **`music.yaml` thresholds.** Candidates appear when best <
   `resolver.play_min_score`. Say whether candidates below
   `hint_min_score` are listed. I'd list only those at or above it, the
   same floor as "The closest I found was". Below it, the answer is
   today's "not found".

## A simpler design for scopes 3 to 5

Make **every music-agent round `tool_choice: "required"`** and give the
agent **a code-written answer in place of forced synthesis**, two
`AgentConfig` fields (for example `tools_required: bool`, `no_answer:
str`). Then:

- no round can speak model text. Each exit is a terminal `play_music`
  result, `escalate` (pinned runs), or the agent's fixed sentence;
- the round-1 special case in scope 5 disappears;
- the duplicate-call and budget-exhausted exits in case 4 above end on the
  fixed sentence (after a candidate round, the "I couldn't tell … the
  closest were A by X and B by Y" sentence, built from the turn's state);
- the generic loop gains two fields, not a music branch.

The cost is that the music agent can never ask a clarifying question in its
own words. The code-written "I couldn't tell… the closest were…" sentence
already does that job, and it can't lie. With question 1's check
failing, the same fields still hold: the no-tool-call guard catches what
the grammar didn't force.

## Named changes for the criteria

1. Blueprint rung 1 of `kronk_text` applies only when the named target
   resolved; a test with the incident sentence from the kitchen satellite
   (finding 1).
2. Every music round `required`; a fixed, code-written answer in place of
   forced synthesis and for a round with no tool call (simpler design).
   Scope 5 rewritten to match.
3. Per-run turn state passed to `tools.execute`; `play_music` alone uses
   it (question 2). The `ToolResult` field defaults to terminal.
4. `/music` gains an opt-in candidate mode and a pick-by-URI request field,
   both unused by `/music/voice`, direct dispatch and the shadow (case 1).
5. Pick by index 1-5, not by URI (case 2), or state why the URI stays.
6. Refused pick is terminal; candidates listed only at or above
   `hint_min_score`; a query's trailing " by <artist>" is stripped when it
   equals `artist`; a distinct event for the no-tool-call sentence (cases
   3, 5, 6, 8).
7. Scope 7 adds: the per-file default set on `Config` for `/settings`; the
   absent-file base-blob fix in `settings_save`; the editor for an absent
   prompt starts from the shipped file; no save of the music prompt on
   `/dev/settings` during build and test.
8. A ruling on `tests/test_m21_pins.py` fixtures (question 4).
9. `music_stages.py` carries `bp_trigger` on the row and splits
   `blueprint_then_kronk` into planned and other (question 6).
10. `audiobook` out of `kronk_plans_types`, or named out of the second
    stage; `radio_mode` named in the second-stage leftover (question 5).
11. Criterion fixes: 2 reads the `tool.play_music` span input and an
    `artist=` request line; 5 uses the paired required/auto check; 6 says
    taste pins home; 6 adds the messy-to-`ask_music` check and the
    `tool_rejected` count; 8's `deploy_tag.sh plan` moves to promotion.
12. The promotion's rollback note names the two things that block rollback
    to item-M42 once they exist live, `prompts/music.md` and a `music:`
    line in `tuning.yaml`, and their undo.
