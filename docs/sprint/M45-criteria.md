# M45 pass criteria: llama.cpp b9611 to b12844 for the gemma server

Source: Drew, 2026-11-29, closing decision #128: "Queue the llama build and
see if we can get better performance. Restart when you need to." M44
stopped by its stop rule (`docs/sprint/M44-criteria.md`): the model rounds
are the largest slice of a music request and only the model server can cut
them.

Handoff line: the gemma server moves from llama.cpp b9611 (June) to b12844,
benched against b9611 on a spare port before the swap.

Plan doc: this file, and `docs/runbooks/major-upgrade.md` (the llama.cpp
steps). **Tier 3**: the server behind every agent but Talkie; it changes
a host unit. Design review, one build agent, one test agent, one fix round
by default.

## What the investigation found (coordinator, 2026-11-29, about 10:45 UTC)

- **Production runs b9611.** `llama-gemma4-e4b.service` runs
  `~/pai/pai_workspace/llama-cpp/llama-b9611-vulkan/llama-server` (the
  official Vulkan tarball, unpacked 2026-06-12) with gemma-4-E4B QAT
  UD-Q4_K_XL, the MTP drafter (`--model-draft … --spec-type draft-mtp`),
  `--ctx-size 32768 --cache-reuse 256 --swa-full --reasoning-budget 256
  --flash-attn on -ngl 99`, on 127.0.0.1:11438. LiteLLM (host network,
  `litellm/config.yaml`) is the only client; production and the dev pair
  both reach it. Talkie runs its own hand ROCm build and is not part of
  this.
- **Upstream is at b12844** (published 2026-11-29 10:02 UTC), 3,233 builds
  on. Its official `llama-b12844-bin-ubuntu-vulkan-x64.tar.gz` is 37,393,393
  bytes, GitHub digest
  `sha256:e5b2a641b37a56e5963d0954ed8d48765327f5f2d36205524835889a418a90fe`.
  The quarterly report (`docs/upgrades/2026-11-18.md`) named b12498 and
  said a build change is its own window with the model benches.
- **A b11413 source build sits on disk** (`llama-b11413-src`,
  `llama-b11413-vulkan`, 2026-10-05), not recorded in any doc as a
  candidate and never run by a unit. Not used: the official tarball is how
  b9611 came, and it carries a digest.
- **The model rounds are the slice.** The first spoken play after M44
  (Drew's test #123, 2026-11-29, production, verdict title_or_album): end
  of speech to playing 7,681 ms; coordinator round 1 2,165 ms (prompt
  1,388 ms for 2,294 tokens, `cache_n` 0), music round 1 1,516 ms (prompt
  709 ms for 1,108 tokens, `cache_n` 0); the play call 3,081 ms (MA and
  the player); `verify_lag` 2 ms. Dev, `m43-post3` (b9611): music round 1
  p50 1,731 ms.
- **Two known b9611 faults may wait on a build:** reasoning off breaks
  tool calls (leftover #124, M44 step 1), and "forcing full prompt
  re-processing (likely due to SWA)" on minute-apart pairs (decision
  #110). (Corrected after the review: #107 is the LiteLLM hook's merge,
  not the build; see the rulings.)
- **Memory:** 92 GB available; a second E4B server on a spare port fits
  (the runbook's step 0 and the coordinator bench's own port 11497).

## Scope

One change: the build under the gemma unit, same model files, same flags
unless the new build removed or renamed one.

1. **The candidate, off production.** The b12844 Vulkan tarball, digest
   checked, unpacked into a new directory
   `~/pai/pai_workspace/llama-cpp/llama-b12844-vulkan` (no old directory
   touched). Started as a plain background process (not a systemd unit)
   on 127.0.0.1:11497 with the unit's model, drafter and flags. A flag the
   new build refuses or renamed: its nearest equivalent, with the
   evidence (`--help`, the release notes or source), in the report.
2. **Same-regime A/B on that port, one server at a time:** the
   candidate, then b9611 from its own directory on the same port with the
   same flags, so neither shares the GPU with the other and production's
   server is never benched.
   - `scripts/coordinator_model_bench.py` (gemma-4-e4b on 11497):
     correctness totals, leaks, median generation tok/s, per server.
   - The music agent, direct: its real system prompt and tool menu
     (imported from `orchestrator/agents.py` and the dev live config, not
     copied), `tool_choice` as Kronk sends it, the requests of the
     `m43-post3` corpus rows (at least 20), each server: rows with a
     `play_music` call, calls written as text, round time, llama.cpp
     `timings` (prompt_ms, predicted_ms, prompt_n, cache_n).
   - Cache: the M37 pairs (a no-history home request and a coordinator
     request, each sent twice about a minute apart, as `M37-build.md`
     did) per server: `cache_n` / `prompt_n`, and the count of "forcing
     full prompt re-processing" lines in that server's log.
   - Reasoning off, measurement only: the music agent requests again with
     `chat_template_kwargs: {"enable_thinking": false}` on each server:
     rows with a call, calls as text, round time. Nothing in Kronk changes
     for it (a later item, tenet 9).
   - What Kronk reads from the server still comes: the streamed `timings`
     object (`docs/features/music-measurement.md`; the M42 review names
     `server-task.cpp`), `/props` fields `scripts/llama_props_export.py`
     reads, `/health`, and the startup time from start to `/health` 200.
3. **Repo:** `systemd/llama-gemma4-e4b.service` (the reference copy) points
   at the new directory, flags as decided; docs that name the running
   build (README model table, the feature docs that say b9611 as the
   current build, `scripts/upgrade_rules.toml` comment if it names one),
   past tense left as written. Any bench script change lands with a test.
4. **The swap (the coordinator's, after the build's figures pass the keep
   rule):** the house quiet (every `assist_satellite` idle, no
   `media_player` playing, no spoken request in the last five minutes);
   the installed unit's `Environment=LD_LIBRARY_PATH` and `ExecStart`
   both to the new directory,
   `systemctl --user daemon-reload`, `restart llama-gemma4-e4b`; `/health`
   200; both production shim paths with a non-music request. Rollback: both
   lines back to `llama-b9611-vulkan`, daemon-reload, restart.
5. **After the swap, the test (dev pair, ordinary use first):** see the
   criteria.

## Out of scope

- Talkie's server; the model files; any flag change that is not forced
  by the new build (a flag to try is its own step).
- Reasoning off in Kronk, any cache placement change (#107), any LiteLLM
  change: measured here, decided after.
- `scripts/pipeline_bench.sh` (it clears chat history; the music bench,
  the coordinator bench and the voice replay cover the model's
  behaviour).

## Decisions (coordinator, 2026-11-29)

- **Drew's "restart when you need to" is the window** for the unit swap
  and a rollback, under the quiet-house check above. No HA or MA restart.
- **The official tarball, not a source build.** Same provenance as b9611;
  the digest is the check. Newest build at the time of writing; the build
  agent takes b12844, not whatever is newest when it runs.
- **One server on the bench port at a time.** A/B on the same port and
  flags; the production server keeps serving the house throughout.
  Production traffic during a bench run shares the GPU: the report notes
  any production request in its window (the production unit's journal)
  and reruns the rows that overlap.
- **The build agent may start and stop `llama-server` processes on 11497**
  (plain processes, not units) and download that one tarball from
  github.com. It does not edit the installed unit or restart any llama
  unit.
- **Before figures for the test** are taken by the build agent on dev
  while b9611 still serves: `python3 scripts/voice_replay.py --label
  m45-pre` (dry-run gated, silent). The music bench's before is
  `m43-post3` (b9611, the same code on every dry-run path; M44 step 2
  touched only the real-play verify).

## Expected latency (tenet 12)

No figure to promise: 3,233 builds carry Vulkan, MTP and cache changes
whose effect on this GPU is not known. The bar is nothing slower: each
model round's p50 no worse than b9611's. Where a gain could come from:
prompt processing (1,388 ms of the coordinator round for 2,294 tokens with
nothing cached) and cache reuse (#107, #110).

## Wall-clock waits

The cache pairs wait about a minute each (four pairs per server, about ten
minutes in all). The bench runs take roughly half an hour per server.
None in the swap beyond the server's load.

## Keep rule (decides the swap)

The candidate goes in only if, against b9611 on the bench port:

1. coordinator bench correctness total no lower and leaks no higher;
2. music agent: rows with a `play_music` call no fewer, calls as text no
   more;
3. music round and coordinator-bench median round time no worse than 5%
   at p50, and prompt tok/s no worse than 5%;
4. `timings`, the `/props` fields and `/health` present as Kronk reads
   them;
5. the unit's flags start it, or the report names a forced equivalent the
   coordinator accepts.

Otherwise no swap; M45 ends with the report and nothing deployed.

## Pass criteria

1. **The build is what it says:** the tarball's sha256 equals the digest
   above; `llama-server --version` reports b12844; the old directories are
   untouched.
2. **The A/B is in the report:** every figure of scope 2, both servers,
   with n per row, and the keep rule's verdict per line.
3. **Ordinary use on dev after the swap (the test agent):** with nothing
   playing and `MUSIC_DRY_RUN=1`: the music bench (`music_stages.py
   bench`, as `m43-post3` ran) against `m43-post3`: no more no-call rows,
   no more regressions, model round p50s; three typed plays in one chat
   session, the second after an earlier exchange (the M44 hang case); one
   request through each dev shim (`/dev/voice/api/chat`, `/dev/api/chat`);
   a non-music question on each agent that shares the server (home,
   research, coding, devops, the coordinator alone).
4. **The voice corpus:** `voice_replay.py --label m45-post` against
   `m45-pre`: no row that passed fails, except the flappers in
   `scripts/upgrade_rules.toml`.
5. **Telemetry still reads the server:** a dev request's span carries
   `timings` (the music measurement fields); `/services` and the props
   export show the new build.
6. **Tests and suite:** `./scripts/run_tests.sh` passes before any commit
   of code.
7. **Docs as scope 3,** and the feature doc that holds the server's
   description records b12844 with the A/B figures.

## At promotion (the coordinator's)

- The swap is already live (scope 4); promotion records it: no Kronk
  container changes unless a repo file deployed with the release changed
  (then tag `item-M45`, `deploy_tag.sh plan`, `deploy`).
- Production: `/health` on 11438, both shim paths with a non-music
  request, the production journal free of new errors over the first hour.
- No music request to production by the coordinator. Drew's spoken test
  after the swap: one "Okay Nabu" music request and one question.
- The first production plays read with `music_stages.py report --since
  <swap time>`: model round p50s against the M44 figures above.

## Rulings on the design review (coordinator, 2026-11-29)

`docs/sprint/M45-review.md`. Claims 1.1 and 2.1 checked against the code
(`systemd/llama-gemma4-e4b.service:11`, RUNPATH `$ORIGIN`;
`litellm/hooks.py:40-46`, `orchestrator/agents.py:835-842`). These rulings
override the scope above where they differ.

- **1.1 accepted.** Both unit lines move and roll back together. Every
  bench process runs with `LD_LIBRARY_PATH` set to its own directory; the
  report shows the library paths from `/proc/<pid>/maps` for the
  candidate, the b9611 bench server and production after the swap.
- **1.2 accepted.** Round time is the median `elapsed_s` over probe runs
  from the JSON. Prompt rate comes from a cold set: 10 coordinator
  requests per server with a nonce at the head of the system message.
- **1.3 accepted: noise bands.** Keep rule 1 passes when no probe is more
  than 1 run below its b9611 count and the total is within 2; the same
  band for the music probe's call count (total within 2, no probe set more
  than 1 below). A larger drop reruns both servers once before the
  verdict. The 5% of keep rule 3 is on per-token rates (cold prompt,
  generation); round-time p50 is reported beside output tokens per round.
- **1.4 accepted.** A production request overlapping the coordinator
  bench reruns that server's whole bench, or is noted for the coordinator
  to judge.
- **1.5 accepted.** Criterion 5's "show the new build" becomes `/props`
  `build_info` on 11438 and `systemctl --user show -p ExecStart -p
  Environment llama-gemma4-e4b`. No export change.
- **1.6 accepted.** The music probe's tasks are the 77 `m43-post3` rows
  ruled `music/music`, with their recorded `text_sent`.
- **1.7 accepted.** `--version` reports 12844.
- **2.1 accepted.** Every direct request (music probe, cache pairs, cold
  set) is shaped by `hooks._normalize` (imported, not copied), and the
  music probe streams as `llm.stream` does. #107 is struck from the
  build's faults; the merge is recorded against decision #107 for its own
  item (out of scope here, tenet 9).
- **2.2 accepted.** The report diffs the startup log's slot and cache
  lines between the builds (slots, `n_ctx` per slot, unified KV, SWA,
  cache-ram, checkpoints) and `/props` `total_slots`, and names every
  difference, `checkpoint_min_step` (256 to 8192) among them.
- **2.3 accepted.** Keep rule 5 adds `draft_n > 0` on every generating
  round; acceptance (`draft_n_accepted / draft_n`) per server.
- **2.4 accepted.** Keep rule 4 is judged on the streamed music probe.
  `POST /apply-template` for one coordinator and one music request,
  diffed between the builds.
- **2.5 accepted.** The cache pairs interleave a home and a coordinator
  conversation; `cache_n` / `prompt_n` and the re-processing log lines per
  server. Report-only.
- **2.6 accepted.** The music probe adds M44's two history requests ("play
  that album in the kitchen", "play some jazz in the kitchen", rebuilt as
  `M44-e2e.md` did), 5 tries each per server, `max_tokens` 600; they count
  toward keep rule 2.
- **2.7 accepted.** The keep rule is an AND, with the bands above. Cache
  and reasoning-off figures are report-only and decide nothing.
- **2.8 accepted.** A failure of criterion 3, 4 or 5 that survives the one
  fix round rolls the unit back.
- **3 accepted: idle check.** `gpu_busy_percent` and power for 60 s with
  each bench server loaded and idle, and on production an hour after the
  swap. An idle candidate busier than b9611 by more than 10 points, or
  holding a high clock, fails the keep rule (the reason the unit is on
  Vulkan).
- **4, the music probe in `coordinator_model_bench.py`: accepted** as the
  plumbing (one script, one port map, one test file).
- **4, drop reasoning off: partly.** Measured on the candidate only
  (b9611's figures are M44's): the 77 rows and the two history requests,
  once, report-only. It tells Drew whether a reasoning-off item is worth
  queueing; it decides nothing in M45.
