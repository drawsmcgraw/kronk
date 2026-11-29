# M45 build report: llama.cpp b12844 against b9611 on the bench port

Build agent, 2026-11-29, 10:56 to 11:45 UTC. Criteria: `M45-criteria.md`,
its rulings overriding the scope; review: `M45-review.md`. The installed
unit, the production server on 11438 and every production route were not
touched. No systemd unit was started. `scripts/pipeline_bench.sh` was not
run.

## Verdict

**Every keep line passes, line 1 only on the rerun.** On the first runs the
candidate scored 51/59 on the coordinator battery against b9611's 57/59,
outside ruling 1.3's band (`composite_hottub` 1/3 against 3/3). Both servers
reran the battery once, as the ruling says: b12844 54/59, b9611 52/59, worst
probe −1. Pooled over both runs it is 105/118 against 109/118. I judged
line 1 on the rerun. Whether the pooled four is acceptable is the
coordinator's call.

The commit with the unit's reference copy is separate (`3c6e764`), so it
can be taken or dropped.

What the build changes, by the numbers (b12844 against b9611):

- Cold prompt (nothing cached): 3,363 against 1,578 tok/s (+113%), 447
  against 951 ms for about 1,500 tokens. This is the gain the item was
  after. The cache pairs re-process whole prompts at the same rate: home
  3,150 tokens in about 905 against 1,830 ms, coordinator 1,467 in about
  425 against 890 ms.
- Generation: +3.8% to +4.1% per token. MTP drafted every generating
  round on both builds.
- Music round 1 p50: 1.71 against 1.73 s, with 214 against 196 output
  tokens. The music prompt is about 1,300 tokens, almost all cached
  between rows, so the prompt gain hardly shows in this probe. It does
  show on the first round of a conversation (production #123: 709 ms for
  1,108 tokens with `cache_n` 0).
- The coordinator battery writes longer replies on b12844, and round time
  follows: p50 1.44 against 1.00 s (118 against 101 output tokens) on the
  first runs, 1.08 against 1.02 s (126 against 111) on the reruns.
  Per output token b12844 is faster (9.0 against 9.5 ms). Ruling 1.3 makes
  this report-only.

Two things the coordinator needs before the swap:

1. **b12844 no longer logs "forcing full prompt re-processing" at the
   unit's verbosity.** b9611 printed it as a warning; b12844 prints it at
   info level only with `-lv 4`. The fault itself is unchanged (below). Once
   swapped, a journal count of these lines reads 0 whether the fault
   happens or not. Decision #110's evidence moves from the journal to
   `timings.cache_n`. The feature doc says so in the unit commit. No Kronk
   code parses the line (`scripts/m9_lock_bench.py` greps the journal for
   errors only).
2. **Startup lines that look like errors and are not:**
   `E llama_init_from_model: failed to initialize the context:
   Gemma4Assistant requires ctx_other to be set (this warning is normal
   during memory fitting)` and `W resolve_fused_ops: Flash Attention over
   K/V rows not supported, set to disabled`. The post-swap "journal free of
   new errors" check should expect both. Flash attention itself stays
   enabled (`llama_context: flash_attn = enabled` at `-lv 4`). What is
   disabled is one fused operation the Vulkan backend lacks.

## Job 1: the build

- `~/pai/pai_workspace/llama-cpp/llama-b12844-bin-ubuntu-vulkan-x64.tar.gz`,
  37,393,393 bytes, sha256
  `e5b2a641b37a56e5963d0954ed8d48765327f5f2d36205524835889a418a90fe`,
  equal to the digest in the criteria.
- Unpacked with `--strip-components=1` into the new
  `llama-b12844-vulkan` (62 files, flat, like `llama-b9611-vulkan`). No
  other directory there was touched. Every tar member sat under
  `llama-b12844/`, with no `..`.
- `llama-server --version`: `version: 1.1.0-dev (build 12844, commit
  db1165480)`. b9611: `version: 9611 (02182fc5b)`. RUNPATH `$ORIGIN` on
  both.
- Flags: each of the unit's twelve (`-m --host --port -ngl --flash-attn
  --ctx-size --cache-reuse --swa-full --reasoning-budget --model-draft
  --gpu-layers-draft --spec-type`) is in b12844's `--help`, and `draft-mtp`
  is in `--spec-type`'s list. Nothing was renamed or refused, so there is
  no forced equivalent (keep line 5).

## Job 2: bench code

`6230f93` (subject with the handoff line): `scripts/coordinator_model_bench.py`
gains flags `--base` (the battery as before, and the default when no flag
is given), `--music`, `--cold`, `--cache`, `--render`, `--reasoning-off`.
Each direct request comes from the orchestrator's own
`agents.run_stream`, with `llm.stream` stubbed to capture round 1. The stub
raises a `BaseException`, so no tool runs and no metrics row is written.
The request is shaped by `litellm/hooks.py` `_normalize` (imported, with
the `litellm` base class stubbed as `tests/test_hooks.py` does), then
streamed and parsed by `llm._stream_body` with `llm.LLM_SERVICE_URL`
pointed at the bench port. `chat_template_kwargs` is added for the
reasoning-off pass by wrapping that function's `AsyncClient` for the
call. Prompts come from `../kronk-config/dev` (read only). The dev prompts
are byte-identical to `config/prompts`. `music.md` is absent there, so
the built-in default is used, as on dev.

- Music probe: the pinned music agent as `main._run_pipeline` runs it
  (`allow_escalation=True`, so the tools are `play_music` with `pick`, plus
  `escalate`; `tool_choice` `"required"`). Tasks: the 77 `m43-post3` rows
  with rule `music/music` and their `text_sent`, under the voice deadline
  (25 s, `voice.deadline_s`), with no `max_tokens` (none is set for music).
  Plus M44's two history requests, 5 tries each, `max_tokens` 600. Their
  history is `sessions.specialist_turns` of the session's first exchange
  (`m44-s1-e2e` rows 829–830 in `data/dev/sessions.db`: "play Modern Times
  by Bob Dylan" and its failure reply), which both hung requests carried.
  The no-history shape reaches the server as `[system, user]` (the hook
  merges the time message into the system text). With history it is
  `[system, user, assistant, system(time), user]`.
- Cold set: 10 coordinator requests ("What time zone is Denver in?") with
  `[bench nonce <uuid4>]` at the head of the system message. `cache_n` was
  0 on all 20 (both builds).
- Cache pairs: home "what's the weather tonight" and coordinator "what
  time is it, Kronk" (M37's two no-history requests), interleaved, 3 sends
  each 60 s apart, so 4 counted pairs per server. The home agent's cached
  weather block is left out (it would be a tool_service read). It sits in
  the system text and moves no cache boundary. The coordinator gets no
  weather block either, so its prompt is 1,467 tokens rather than
  production's about 2,294.
- Render: `POST /apply-template` for one coordinator and one music request
  at a fixed instant (2026-11-29 15:00 UTC).
- The battery records `draft_n` and `draft_n_accepted`, and the scoreboard
  adds median round time, median output tokens and drafted rounds.

Tests: `tests/test_m45_bench_direct.py`, 17 cases, no sockets
(`httpx.MockTransport`, fake streamers). `./scripts/run_tests.sh`: 8,934
passed, 3 skipped, 62 xfailed, **1 failed**. The failure fails the same way
at `fb64762` without this change. It is the coordinator's ROADMAP line, not
the bench:

    FAILED tests/test_m32_step2_fix1.py::test_every_other_shipped_entry_links_what_its_lead_names
    E         {'The play verify sees the player start at once': {'lead names': ['M44',
    E                                                                           'M44-step2'],
    E                                                            'links': ['M44']}}

## Job 3: the servers, one at a time on 127.0.0.1:11497

Each ran as a plain `setsid nohup` process with the unit's model, drafter
and flags (port aside), and `LD_LIBRARY_PATH` set to its own directory.
Logs are in `~/.local/state/kronk-agents/llama-b{12844,9611}-bench-11497*.log`.
Order: b12844 (bench), b9611 (bench, battery rerun), b12844 (battery
rerun), b12844 with `-lv 4` (startup lines and cache pairs only; it changes
logging, not behaviour). Nothing listens on 11497 now.

### Start, libraries, props

| | b12844 | b9611 |
|---|---|---|
| start to `/health` 200 | 9.59 s first (cold), 2.35 s on both later starts | 2.34 s |
| libraries from `/proc/<pid>/maps` | all nine llama/ggml/mtmd `.so` from `llama-b12844-vulkan` (`libllama.so.1.1.0`, `libggml.so.1.1.1`, …) | all nine from `llama-b9611-vulkan` (`libllama.so.0.0.9611`, `libggml.so.0.15.1`, …) |
| `/props` `build_info` | `b12844-db1165480` | `b9611-02182fc5b` |
| `total_slots` | 4 | 4 |
| `default_generation_settings.n_ctx` | 32768 | 32768 |
| `model_alias` | `/opt/models/google/gemma-4-E4B-it-qat-UD-Q4_K_XL-202607.gguf` | `gemma-4-E4B-it-qat-UD-Q4_K_XL-202607.gguf` |
| sampling (`SAMPLING_KEYS` of the props export) | identical: temperature 1.0, top_k 64, top_p 0.95, min_p 0.05, … , reasoning_format none | |
| other `/props` keys | adds `model_ftype`, `ui_agent`; drops `webui`, `webui_settings` | |
| param defaults that differ | `dry_penalty_last_n` 64 (b9611 −1); adds `adaptive_target` −1, `adaptive_decay` 0.9 (DRY is off: `dry_multiplier` 0) | |

`model_alias` changes from the file name to the full path. It reaches only
`data/llama_props.json`. `orchestrator/servers.py` takes the model from
argv, so nothing Kronk shows changes. Production's `/health` and `/props`
are not read here; that is the coordinator's check after the swap.

### Startup slot and cache lines

| line | b12844 (`-lv 4`) | b9611 (default) |
|---|---|---|
| slots | `n_parallel is set to auto, using n_parallel = 4 and kv_unified = true`; `initializing, n_slots = 4, n_ctx_slot = 32768, kv_unified = 'true'` | `n_parallel is set to auto, using n_parallel = 4 and kv_unified = true`; `initializing slots, n_slots = 4` |
| `n_ctx` per slot | `new slot, n_ctx = 32768` ×4 | the same |
| SWA | `using full-size SWA cache` (model and drafter) | the same |
| cache-ram | `prompt cache is enabled, size limit: 8192 MiB` | the same |
| checkpoints | `context checkpoints enabled, max = 32, min spacing = 8192` | `… max = 32, min spacing = 256` |
| idle slots | `idle slots will be saved to prompt cache and cleared upon starting a new task` | the same |
| MTP | `adding speculative implementation 'draft-mtp'`; `n_max=3, n_min=0, p_min=0.00, n_embd=2560, backend_sampling=1`; `gpu_layers=99, cache_k=f16, cache_v=f16, ctx_tgt=yes, ctx_dft=yes` | the same lines and values |
| chat template | `thinking = 1`; adds `preserve_reasoning kwarg: not supported by template` | `thinking = 1` |
| flash attention | `flash_attn = enabled`; `Flash Attention over K/V rows not supported, set to disabled` (a fused op) | no fused-op line |

The one setting difference is the checkpoint spacing, 256 to 8192, as
review 2.2 said. Under `--swa-full` production's journal shows
`checkpoints: 0` on every cached prompt, and neither build made a
checkpoint here, so I take it to be inert. At default verbosity b12844
prints none of the slot, cache, checkpoint or MTP lines above, and none of
the `saving idle slot`, `looking for better prompt` or `cache state` lines
production's journal carries per request.

### Template render (`POST /apply-template`)

Requests and renders are identical byte for byte between the builds:
coordinator 6,500 characters, music 5,204. The PEG rewrite of gemma4
tool-call parsing doesn't touch the render. Streamed parsing is judged in
the music probe.

### Idle (60 s, 1 Hz, `/sys/class/drm/card1/device/gpu_busy_percent`, hwmon10 `power1_input` (PPT), `freq1_input` (sclk))

| state | busy % mean / max | power W mean (min–max) | sclk MHz |
|---|---|---|---|
| baseline, production only (11:09) | 0 / 0 | 9.15 (8.09–10.08) | 600 throughout |
| b12844 loaded, idle (11:11) | 0 / 0 | 9.01 (8.04–10.03) | 600 throughout |
| b9611 loaded, idle (11:20) | 0 / 0 | 8.86 (8.01–11.01) | 600 throughout |

The candidate holds no clock and spins nothing: idle check passes.

### Production overlap (ruling 1.4)

`journalctl --user -u llama-gemma4-e4b`, `launch_slot_` lines: 0 in
every bench window (b12844 11:12:24–11:19:49, b9611 11:21:49–11:29:03,
b9611 rerun 11:29:25–11:31:05, b12844 rerun 11:31:15–11:32:56, b12844
verbose cache pairs 11:33:26–11:35:30). No rerun needed. The dev replay
(job 4) ran after all of them.

## The figures

Bench files in `docs/bench/`: `coord_bench_2026-11-29_061224_m45-b12844`,
`…_062149_m45-b9611`, `…_062925_m45-b9611-rerun`,
`…_063115_m45-b12844-rerun`, `…_063327_m45-b12844-verbose-cache`
(`.json` raw, `.md` scoreboard).

### Coordinator battery (non-streamed, as the bench has always run it)

| run | base (28) | hard (21) | absent (10) | total | leaks | p50 gen tok/s | p50 round s (51 single-round runs) | p50 out tok | p50 reasoning chars | drafted / acceptance |
|---|---|---|---|---|---|---|---|---|---|---|
| b12844 | 25 | 16 | 10 | 51/59 | 0 | 114.8 | 1.44 | 118 | 404 | 51/51, 0.534 |
| b9611 | 28 | 19 | 10 | 57/59 | 0 | 110.6 | 1.00 | 101 | 294 | 51/51, 0.553 |
| b9611 rerun | 26 | 16 | 10 | 52/59 | 0 | 111.4 | 1.02 | 111 | 331 | 51/51, 0.563 |
| b12844 rerun | 27 | 17 | 10 | 54/59 | 0 | 115.7 | 1.08 | 126 | 333 | 51/51, 0.545 |

Probes below full, per run:

- b12844: no_spurious 4/5, markdown_list 1/2, composite_solar 4/5, date_math 1/3, exact_words 2/3, composite_hottub 1/3.
- b9611: date_math 2/3, exact_words 2/3.
- b9611 rerun: no_spurious 4/5, markdown_list 1/2, date_math 1/3, exact_words 2/3, composite_hottub 1/3.
- b12844 rerun: no_spurious 4/5, date_math 1/3, exact_words 1/3.

b9611's rerun dropped 5 from its own first run, so I read the first-run
gap as mostly noise. On every run b12844 writes more reasoning and more
output tokens on the battery. Its median composite time was 3.9 s against
3.9 s (base) and 6.1 against 6.9 s (hard).

### Music probe (round 1, streamed, `tool_choice` `"required"`)

| set | build | n | `play_music` call | call as text | text beside a call | deadline | timings present | p50 s | p90 s | p50 out tok | p50 prompt_ms | p50 prompt_n / cache_n |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 77 corpus rows | b12844 | 77 | 77 | 0 | 0 | 0 | 77 | 1.71 | 2.71 | 214 | 29.4 | 16 / 1,284 |
| | b9611 | 77 | 77 | 0 | 3 | 0 | 77 | 1.73 | 3.06 | 196 | 40.7 | 16 / 1,284 |
| "play that album in the kitchen" (history) | b12844 | 5 | 5 | 0 | 0 | 0 | 5 | 2.42 | 2.50 | 262 | 20.9 | 1 / 1,335 |
| | b9611 | 5 | 5 | 0 | 0 | 0 | 5 | 2.63 | 3.20 | 296 | 20.0 | 1 / 1,335 |
| "play some jazz in the kitchen" (history) | b12844 | 5 | 5 | 0 | 0 | 0 | 5 | 1.60 | 2.61 | 208 | 19.6 | 1 / 1,335 |
| | b9611 | 5 | 5 | 0 | 0 | 0 | 5 | 1.27 | 1.50 | 136 | 19.8 | 1 / 1,335 |
| all | b12844 | 87 | 87 | 0 | 0 | 0 | 87 | 1.71 | 2.70 | 214 | 29.2 | |
| | b9611 | 87 | 87 | 0 | 3 | 0 | 87 | 1.68 | 3.06 | 192 | 40.5 | |

p50 generation 122.8 against 118.0 tok/s. Drafted 87/87 on both;
acceptance 0.626 against 0.609. All ten history tries on both builds
resolved "that album" to `query` "Modern Times", `artist` "Bob Dylan",
`media_type` album, and "some jazz" to `kind` genre, `query` "jazz" (twice
"some jazz" on each build). b9611's three "text beside a call" rows still
called `play_music`, with text in content too
(`eval-play-pink-floyd-on-sonos-move`: a JSON block;
`eval-play-pink-floyd-on-the-blue-group`: the call in template syntax;
`m14-lookalike-panic-at-the-disco`: the tool description echoed). The
music agent never speaks content, so none of the three would have reached
a speaker.

### Cold coordinator prompt (n = 10 per server)

| | p50 prompt tok/s | p50 prompt_n | p50 prompt_ms | max cache_n |
|---|---|---|---|---|
| b12844 | 3,362.7 | 1,501.5 | 446.8 | 0 |
| b9611 | 1,578.0 | 1,500.0 | 951.1 | 0 |

### Cache pairs (report only)

| server | conversation | send 1 / 2 / 3: cache_n of total | prompt_ms 1 / 2 / 3 |
|---|---|---|---|
| b12844 | home | 0/3,150, 0/3,150, 0/3,150 | 985, 904, 904 |
| | coordinator | 0/1,467, 0/1,467, 0/1,467 | 435, 426, 425 |
| b12844 `-lv 4` | home | 0/3,150 ×3 | 923, 906, 907 |
| | coordinator | 0/1,467 ×3 | 424, 421, 427 |
| b9611 | home | 0/3,150 ×3 | 1,983, 1,827, 1,838 |
| | coordinator | 0/1,467 ×3 | 947, 887, 896 |

Not one counted pair reused anything on either build. Each send is a
"selected slot by LRU, n_tokens = 0" (the idle slot was saved and cleared
when the other conversation ran), then a prompt-cache restore, then
"forcing full prompt re-processing due to lack of cache data". The cached
prompt isn't a full prefix of the new one, because the merged system
message carries a new minute. "Forcing full prompt re-processing" lines:
b9611 5 in its run (the four second sends, 11:27:56 to 11:29:00, plus home
send 1 at 11:26:59, after the cold set); b12844 0 at default verbosity
(not printed); b12844 at `-lv 4` 4, on the four second sends. Decision
#110 is unchanged by the build. Each re-process costs about half as long
on b12844.

### Reasoning off (b12844 only, report only)

`chat_template_kwargs {"enable_thinking": false}` over the same 87:

| set | n | call | as text | text beside a call | deadline | p50 s | p90 s | p50 out tok |
|---|---|---|---|---|---|---|---|---|
| 77 corpus rows | 77 | 77 | 0 | 0 | 0 | 0.27 | 0.34 | 33 |
| that album (history) | 5 | 5 | 0 | 0 | 0 | 0.24 | 0.34 | 31 |
| some jazz (history) | 5 | 5 | 0 | 0 | 0 | 0.22 | 0.26 | 28 |

Acceptance 0.808, generation 155 tok/s. On b9611 with reasoning off M44
found 16 of 103 rows without a call and 5 of 12 history tries failing
(`M44-e2e.md`); none of that showed here. With reasoning off, "that album"
came back as `query` "Modern Times", `media_type` album with no `artist`
on 5 of 5, against `artist` "Bob Dylan" with reasoning on, and 2 of 10
history tries had no `player`. Whether a reasoning-off item is worth
queueing: on this evidence, yes. Round 1 drops from about 1.7 s to 0.27 s.
It's direct to the server, though, not through LiteLLM and the voice
path, and decides nothing here.

## Job 4: the before figure

`python3 scripts/voice_replay.py --label m45-pre` on `kronk-dev`, 11:36:42
to 11:41:18 UTC, production on b9611. Checked first: `MUSIC_DRY_RUN=1` on
`kronk-tool_service-dev-1`; `/dev/api/status` `music_dry_run: true`; no
`media_player` playing (`assist_satellite.satellite1_d8d1bc_assist_satellite`
`unavailable`, the rest idle); `--check-only` passed. Its stray result file
`docs/bench/voice_replay_2026-11-29_113636_replay.json` was removed.
Result: `{'pass': 139, 'xfail': 22, 'skip': 5, 'xpass': 2, 'fail': 1};
executed 73, checked read-only 91; players unchanged (16 checked)`, exit 1.
The fail is `inc-1119-get-a-grit-aerosmith-basement` `[ha.trigger
catchall]`, a row checked read-only against HA's sentence triggers, which
no model sees. The xpasses: `m19-what-happens-if-i-ask-kronk-to-pause`,
`inc-1121-fatboy-slim-heard-as-two-sentences`. File:
`docs/bench/voice_replay_2026-11-29_113643_m45-pre.json`.

## Job 5: keep rule, line by line

| line | rule (with the rulings) | b12844 | b9611 | verdict |
|---|---|---|---|---|
| 1 | battery: no probe more than 1 below, total within 2, leaks no higher; a larger drop reruns both once | first: 51/59, worst probe −2 (`composite_hottub`); rerun: 54/59, worst −1 (`exact_words` 1/3 vs 2/3), leaks 0 | first: 57/59; rerun: 52/59, leaks 0 | **PASS on the rerun** (first run outside the band; pooled 105/118 vs 109/118) |
| 2 | music `play_music` calls: total within 2, no set more than 1 below; calls as text no more | 87/87 (77, 5, 5); as text 0 | 87/87 (77, 5, 5); as text 0 | **PASS** |
| 3 | per-token rates no worse than 5% (cold prompt, generation); round p50 reported with output tokens | cold prompt 3,362.7; battery gen 114.8 (rerun 115.7); music gen 122.8 | 1,578.0; 110.6 (111.4); 118.0 | **PASS** (+113.1%, +3.8% / +3.9%, +4.1%). Round p50: music 1.71 vs 1.73 s (214 vs 196 tok); battery 1.44 vs 1.00 s (118 vs 101), rerun 1.08 vs 1.02 s (126 vs 111) |
| 4 | `timings` on the streamed music probe, `/props` fields, `/health` | `timings` on 87/87 finish chunks, all seven keys; `/props` `n_ctx`, `total_slots`, `model_alias`, sampling keys present; `/health` 200 | the same | **PASS** (`model_alias` is now the full path; nothing in Kronk reads it but the export file) |
| 5 | the unit's flags start it, or a forced equivalent; `draft_n > 0` on every generating round; idle no busier than b9611 by 10 points, no high clock | started on the unit's flags unchanged; drafted 87/87 music, 51/51 battery (both runs), 10/10 cold, 6/6 cache; idle 0% busy, 9.01 W, 600 MHz | 87/87, 51/51, 10/10, 6/6; idle 0%, 8.86 W, 600 MHz | **PASS** |

All five lines pass, so job 6 ran.

## Job 6: the reference unit and docs (`3c6e764`, separate)

- `systemd/llama-gemma4-e4b.service`: `Environment="LD_LIBRARY_PATH=…/llama-b12844-vulkan"`
  and `ExecStart=…/llama-b12844-vulkan/llama-server`, flags unchanged.
  The tests that read `systemd/` pass (1,041).
- `docs/features/model-locks.md`: the interleaving gotcha names b12844
  (b9611 did the same) and says the re-processing line is no longer in
  the journal at the unit's verbosity.
- Left as written: README's model table, which names no build
  (`systemd/` is the reference there); `voice-music-control.md:159` and
  `voice-pipeline.md:84`, which name b9611 in past tense;
  `scripts/upgrade_rules.toml`, which names no build. Criterion 7 (the
  feature doc records b12844 with the A/B figures) belongs after the swap.

## Unsettled

- **Line 1's reading.** Passed on the rerun; the first-run gap was 6,
  pooled 4. b9611 alone moved 5 between its two runs, ten minutes apart.
- **Longer battery replies on b12844** (+17 output tokens and +110
  reasoning characters at p50 on the first runs, +15 and +2 on the
  reruns). Ruling 1.3 makes it report-only. The criteria's "nothing
  slower" bar for each model round holds for the music round, not for the
  coordinator battery's first run (1.44 vs 1.00 s). The production
  reading after the swap (`music_stages.py report`) will settle the
  coordinator round on real traffic.
- **Journal evidence after the swap:** the default verbosity drops the
  per-request cache lines and the re-processing warning (see the
  verdict). `-lv 4` restores them. That's a flag change, out of scope here
  and its own decision.
- The 9.59 s first start of b12844 was cold. Both later starts took
  2.35 s. A swap is a first start of that binary under the unit, so
  expect up to about 10 s before `/health` answers.
