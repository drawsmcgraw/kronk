# M44 pass criteria: music speed, step 1 — the music agent answers without reasoning

Source: `docs/plans/MUSIC_ONE_PATH_PLAN.md` (agreed 2026-11-28), item
M44: "Read M42's breakdown, take the largest slice Kronk controls, one
change, bench before and after, keep or revert, repeat. Stop when what is
left is outside Kronk's control (speech, STT, HA) or the next change
costs more than it saves. ... A change that grows (a llama.cpp build)
becomes its own item. The end-to-end figure is a sanity check and a
regression alarm, not the goal." Drew, 2026-11-28 (M43's source): "i
accept the time penalty but we need lots of measurement so we can find
bottlenecks".

Handoff line: the music agent's model calls are sent with reasoning off,
set per agent in the live tuning, which takes about 1.3 s off a spoken
play.

Plan doc: this file. M44 runs as steps, one change each, each with its own
criteria, build and test (WORKFLOW.md step 4); this file is step 1 and the
stop rule for the rest. The plan says "tier by change". **Step 1 is tier
3** (it changes what the agent loop sends for one agent, on the voice
path): a design review before the build, a test agent, a fresh narrow
test after a fix round. One fix round by default. (The queue row says
tier 2, from before the change was chosen; this file is the ruling.)

## What the investigation found (coordinator, 2026-11-28, about 20:15 UTC)

Checked against the running system: production `kronk` containers on tag
item-M43; dev pair from the working tree, HEAD d0868d2; no code commit
since 12269bf, the commit `music_stages_2026-11-28_m43-post3` was benched
at (19:53 to 20:03 UTC); `kronk-config/dev` and `kronk-config/prod`
unchanged since 2026-11-24; `llama-gemma4-e4b` (b9611 Vulkan,
`--reasoning-budget 256`, MTP drafter) up since 2026-11-04 and shared by
both; `media_player.satellite1_d8d1bc` still `unavailable`, as during the
bench.

- **No real music run since M43.** `music_stages.py report --since
  2026-11-28T16:38:00Z` (production): 0 voice runs. Leftover #114 (the
  first real run carries the hand-off join) and #122 (three real handed-off
  track or album runs before rollout stage 2) still wait on household use.
  The breakdown below is the dev bench's.
- **The largest Kronk-side slice is the music agent's first model round.**
  `m43-post3`, 103 rows: `llm_music_round_1` p50 1,731 / p90 2,653 ms
  (n 99). Split from the bench JSON: prompt time is small (prompt cache
  hits, `prompt_n` p50 18), generation is the round: `predicted_ms` p50
  1,459 / p90 2,436 for `output_tokens` p50 186 / p90 299; the round's
  time outside llama.cpp's own timings is p50 44 ms. Every other Kronk
  stage on that bench is under 200 ms at p90 except the coordinator's
  round 1 (26 rows that reach the coordinator first, p50 2,297) and the
  music agent's round 2 (8 rows, p50 1,963). The same shape in `m43-post`
  and `m43-post2`, within 60 ms at p50.
- **Most of the output is reasoning.** A play_music call is about 30
  tokens. One request through LiteLLM with the music tool and
  `tool_choice: "required"`, "Play the song Spirit on the Water by Bob
  Dylan in the kitchen", temperature 0: with reasoning 1.84 s, 261 output
  tokens; with `chat_template_kwargs: {"enable_thinking": false}` 0.31 s,
  29 tokens; the same call both times (`play_music`, `media_type track`,
  `query "Spirit on the Water by Bob Dylan"`). M43's build saw the same
  (240 output tokens on one try, "most of it reasoning",
  `docs/sprint/M43-build.md`).
- **The switch is already used on production.** tool_service's
  style-or-named question sends the same `chat_template_kwargs` through
  the same LiteLLM (`config/music.yaml` `decision.model.thinking: false`:
  "0.3 s against 1.5 to 2.5 s, the same answer on 20 of 20 test requests
  (2026-11-17)"). The orchestrator sends nothing of the kind today: no
  `chat_template_kwargs`, `reasoning` or `enable_thinking` in
  `orchestrator/`.
- **Production's Kronk-path figures** (`music_stages_2026-11-28_prod-baseline`,
  before M43, home agent): `llm_home_round_1` p50 4,568; `verify` p50
  2,318 with `verify_lag` p50 1,003 / p90 1,004 (the poll's own time past
  the play call); `play_call` (Music Assistant) p50 1,313; `ma_searches`
  p50 758. The dev bench is a dry run and has no play, verify or playing
  figure. These are the candidates after step 1.

## Scope

1. A per-agent tuning value, `config/tuning.yaml`
   `agent_loop.thinking`, the same shape as `agent_loop.max_rounds`: a
   `default` and per-agent lines. `default: true`; `music: false`. Built-in
   default (code) the same, so the change takes effect with the deploy in
   live directories that lack the key (neither live `tuning.yaml` has an
   `agent_loop.thinking` block), and the rollback is adding one to the
   live file (`thinking:` with `music: true` under `agent_loop`, then
   `scripts/config_reload.sh prod`), no deploy. On production that edit is
   Drew's or the coordinator's (a `/settings` save or a commit in
   `kronk-config/prod`), never an agent's. Validated like every tuning key (unknown agent name,
   wrong type: an error naming file and line). Shown on `/settings`.
2. For an agent whose value is false, every model call it makes (each
   round and, for an agent that has one, the forced-synthesis call; the
   music agent has none, `agents.py` `no_answer`) is sent with
   `chat_template_kwargs: {"enable_thinking": false}`. For an agent whose
   value is true nothing is added: its request body is byte for byte what
   it is today.
3. The LLM call's span carries the value (`kronk.thinking`, bool), so a
   trace shows which calls had it. `music_stages.py` is not changed; the
   bench's `output_tokens` is the signal there.
4. Tests: the music agent's request body carries the key on round 1 and
   round 2 (a stubbed `play_music` answering with candidates); the forced
   call carries it for another agent name set to `thinking: false` in a
   temporary config with `max_rounds: 1`; coordinator → `ask_music`
   (`run_delegated`): the inner body carries the key, the coordinator's
   does not; the home agent's carries no `chat_template_kwargs`; the
   loader accepts the shipped file, `load(shipped).tuning.agent_loop.thinking
   == Thinking()` (shipped file and built-in default agree), the
   agent-names test that covers `max_rounds` covers the new model's
   fields, and a bad value is rejected with file and line.
5. Docs: `docs/features/voice-music-control.md` ("One music path") gets
   the setting, why, the measured before and after, and the rollback;
   `docs/features/config-directory.md` names the new key if it lists
   keys. The plan's status header and the ROADMAP line at promotion
   (the coordinator's).

## Out of scope

- Reasoning for the coordinator or any other agent (a later step, with its
  own quality test: the coordinator answers chat).
- `--reasoning-budget` or any llama unit flag; a llama.cpp build; the
  prompt cache (decisions #107, #110).
- The music agent's prompt, tools, round budget, `tool_choice`.
- The home agent's `play_music` (a play the coordinator hands to
  `ask_home`): home keeps reasoning. Such rows in the after-bench keep
  today's speed and are not read as a miss of criterion 2.
- Talkie: the schema allows `talkie: false`, but the switch was measured on
  `gemma-4-e4b` only; the feature doc says so.
- Leftovers #115, #116, #117, #120 (music correctness, not speed). #121
  (a 25 s round 1 with no tool call, 1 of 103) is watched in criterion 4,
  not fixed here.

## Decisions (coordinator, 2026-11-28)

- **Where the value lives.** Live tuning, per agent (tenet 8: live config
  for tuning; the same file and shape as the round budgets), not an
  `AgentConfig` field in code and not a LiteLLM model alias (an alias is a
  second model name for one server: model locks are taken by model name,
  `model_lock.for_model`, and `/resources` joins by name; least surprise).
- **Where it is read** (review 2.1): once per run, by agent name, from
  `config_loader.current()`, as `voice.max_reply_tokens.for_agent` is; no
  `AgentConfig` field. One run's rounds agree across a mid-run reload.
  `llm.stream` takes `thinking: bool = True` and adds the key to the
  payload only when false, as `tool_choice` is added; `llm.complete` is
  left alone (no caller).
- **The key name** is `thinking`, as in `config/music.yaml`
  `decision.model.thinking`, so one word means one thing across the
  services.
- **The before-figure is `m43-post3`**, not a new before-bench (WORKFLOW.md
  "Measure once"): same code, same config, same model server, same corpus,
  same `--no-area-room 'Basement Theater'`, satellite1 unavailable then
  and now. The test agent runs one after-bench. If any of those
  conditions has changed when it runs (it checks: `git log 12269bf..HEAD`
  for code outside this step, the config logs, the unit's start time,
  satellite1's state), it runs a before-bench too, on a build of
  `item-M43`, and says so.
- **Correctness is compared row by row on the dry-run reply** ("Dry run:
  would play the … on the … speaker"), against the same row in
  `m43-post3`, not on the bench's verdict counts: leftover #117 (any
  played station reads as `radio`) makes the verdicts unsafe to rely on.

## Expected latency (tenet 12)

Music agent round 1 from p50 1,731 to about 400 to 600 ms (one call: 1.84 s
to 0.31 s), round 2 likewise. A spoken play on the Kronk path about 1.2 to
1.4 s faster at p50; rows that reach the coordinator first save the same
on the music agent's part only.

## Wall-clock waits

- One after-bench on dev: about 10 minutes (103 rows; `m43-post3` took 10
  min 14 s).
- Re-runs of rows whose reply changed for the worse (criterion 3): three
  each, about a minute per row.
- A before-bench only if conditions changed: about 10 more minutes.

## Pass criteria

1. **The switch is sent where it should be.** On dev after the build, a
   play's trace shows the music agent's LLM spans with `kronk.thinking`
   false and llama.cpp's output tokens for round 1 under 60; a
   coordinator call and a home-agent call in the same session show
   `kronk.thinking` true and their request bodies carry no
   `chat_template_kwargs` (unit test for the body; the trace for the
   value).
2. **It is faster by enough to keep.** The after-bench's
   `llm_music_round_1` p50 is at least 700 ms below `m43-post3`'s 1,731
   (at most 1,031 ms) and its p90 at least 700 ms below 2,653 (at most
   1,953 ms). The
   bench's end-to-end latency p50 (the "(no area)" row, 2.44 s in
   `m43-post3`) is lower too; reported, not a threshold.
3. **It plays the same things.** Row by row against `m43-post3`, the
   dry-run reply's item and speaker are the same, or the difference is
   listed. Each row whose reply changed for the worse (the asked item in
   `m43-post3`, another now; a speaker lost; a play turned into a
   failure) is re-run three times with `--id`; it counts as a regression
   when it is worse in two of three. Pass: at most one regression in the
   103 rows, and none on a track or album row that named its title. Rows
   that changed for the better are listed too.
4. **No new kind of failure.** Rows ending with no `play_music` call, a
   `play_music` with no query, or a 400 from `/music`: no more than in
   `m43-post3` (3 with no `play_music` call; none with no query, as far
   as its rows record; 1 answered 400), each listed. No round-1 call over 10 s
   (leftover #121 was 25 s).
5. **Ordinary use on dev.** With nothing playing and `MUSIC_DRY_RUN=1`:
   three typed plays in a dev chat session, one of them a two-turn
   conversation ("play Modern Times by Bob Dylan", then "play that album in
   the kitchen"), answer as `m43-post3`'s rows of that kind did; one
   play through each dev shim path, `/dev/voice/api/chat` and
   `/dev/api/chat`, answers a dry-run reply.
6. **The rollback works without a deploy.** A unit test that a tuning file
   with `thinking: {music: true}` puts reasoning back on the music agent
   (no `chat_template_kwargs` in its body) after a reload. No live-config
   edit by an agent (guard rails).
7. **Tests and suite.** The step's tests pass and `./scripts/run_tests.sh`
   passes before the build commits.
8. **Docs** as in scope 5, with the after-bench's figures filled in by the
   test agent's report numbers at promotion (the coordinator's edit of the
   plan header and ROADMAP; the feature doc's figures may be the build's
   own dev check if the test has not run, marked as such).

The after-bench is written to `docs/bench/music_stages_<date>_m44-s1-post.md`
(and `.json`) and committed with the test report.

## Keep or revert, and the stop rule for M44

- **Keep** step 1 when criteria 2 and 3 pass. **Revert** when criterion 3
  fails: the switch is a live-config value, so the revert is
  `thinking.music: true` on production at once, and the code stays for a
  later try; a ruling here says which.
- **After step 1** the coordinator reads the breakdown again and takes the
  largest remaining slice Kronk controls, with production figures where
  household use has produced them (#114). Visible now, in order of size:
  the verify poll's own time (`verify_lag` p50 1,003 ms on production; a
  fixed ~1 s past the play call suggests the poll interval), the
  coordinator's round 1 on plays that reach it first (p50 2,297 ms, 26 of
  103 bench rows; reasoning off there touches every chat answer, so its
  own quality test), the MA searches (p50 758 ms on production).
- **M44 stops** when the largest remaining Kronk-controlled slice is under
  300 ms at p50 on production, or the next change needs a llama.cpp build,
  a unit flag, or an HA or MA change (those become their own items), or a
  step saves under 300 ms at p50. Speech, STT, HA's intent stage and Music
  Assistant's own play time are outside Kronk's control and are reported,
  not chased.

## At promotion (the coordinator's, named here)

- Suite on the tagged tree. The tag is `item-M44` when M44 ends with
  this step, `item-M44-s1` otherwise. Deploy as usual; both production
  shim paths checked.
- No music request to production by the coordinator (it would make
  sound). The first real play after the deploy is read with
  `music_stages.py report`: its music round 1 carries `kronk.thinking`
  false and its time. Drew's spoken test #123 ("Okay Nabu, play the song
  Spirit on the Water by Bob Dylan" in the kitchen) covers it; it is
  named in the report as Drew's.

## Rulings on the design review (coordinator, 2026-11-28)

`docs/sprint/M44-review.md`: the design works; the key reaches llama.cpp
on a streaming request with tools and `tool_choice: "required"` (2.18 s,
294 tokens with reasoning; 0.35 s, 35 tokens without; the same call).
Every finding taken, each checked against the code it names:

- 1.1 (no forced call for music), 1.2 (no bench reader), 1.3, 1.4: scope
  2, 3, 4 and criteria 2, 4 reworded above.
- 2.1 (read once per run by name; no AgentConfig field; the `llm.stream`
  shape from section 4): added to Decisions.
- 2.2 (`run_delegated` test), 2.7 (shipped file equals the built-in
  default; agent-names test): added to scope 4.
- 2.4 (home agent's plays), 2.9 (Talkie): added to Out of scope.
- 2.6 (the rollback adds a block; on production it is not an agent's):
  scope 1 reworded.
- 2.3, 2.5, 2.8, 2.10, 2.11: nothing to decide; the build follows them.

## Rulings on the test (coordinator, 2026-11-28)

`docs/sprint/M44-e2e.md`: FAILS, graded the same. Criteria 2 (p90 23,490
ms against at most 1,953), 3 (8 regressions against at most 1) and 4 (16
rows with no `play_music` call against 3; 8 with no query against 1; 15
round-1 calls over 10 s against 1) fail; criterion 5 fails in ordinary
use (a typed play in a chat session with history ran 90 s, 2 of 2). Each
of the test's findings 1 to 4 happens in the bench data or ordinary use.
The p50 did drop as expected (1,731 to 724 ms; a clean call about 0.5 s).

- **Revert, no fix round.** The cause is the model and server, not the
  build: with `enable_thinking: false`, gemma-4-E4B on llama.cpp b9611
  still opens a thought on some calls, writes the call as text in Gemma's
  call syntax, and the `tool_choice: "required"` grammar does not hold it
  (finding 5). A fix inside Kronk would be prompt work or a cap that bounds
  the time but not the missing call (tenet 5). By this file's stop rule a
  change that needs a llama.cpp build is its own item. A fix agent reverts
  `a62d328` whole (code, tests, `config/tuning.yaml`, the two docs'
  paragraphs) and adds one short paragraph to
  `docs/features/voice-music-control.md` saying what was tried, the
  figures, and why it was reverted, pointing at this report. Production
  never ran the build (it runs item-M43), so nothing live changes. Step 1
  is not promoted, tagged or deployed.
- **The check of the revert.** The code after the revert must equal
  item-M43's for every path the build touched (`git diff item-M43 --
  orchestrator config tests` empty); the fix agent runs the suite. A
  fresh test agent would test item-M43's tested code again, so none is
  run; this is stated to Drew in the report.
- **Recorded:** a leftover for the llama.cpp-build question beside decision
  #110 (reasoning off breaks tool calls on b9611; retest on any new
  build); the bench's lack of a history row (finding 7) and the missing
  output tokens on a cancelled round (finding 6) as leftovers.
- **Next:** step 2, the play verify poll's fixed first sleep
  (`tool_service/main.py:2041`, `verify_lag` p50 1,003 / p90 1,004 ms on
  production), as split item `M44-step2` with its own criteria file.
