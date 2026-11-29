# M45 design review: llama.cpp b9611 to b12844 for the gemma server

Design reviewer, 2026-11-29. Read: `M45-criteria.md`, `docs/runbooks/major-upgrade.md`,
the unit (installed copy and `systemd/` are identical), `scripts/coordinator_model_bench.py`,
`scripts/music_stages.py`, `docs/features/music-measurement.md`, `orchestrator/agents.py`,
`orchestrator/llm.py`, `litellm/config.yaml`, `litellm/hooks.py`,
`scripts/llama_props_export.py`, `M37-build.md`, `M44-e2e.md`, `scripts/voice_replay.py`
header, `scripts/upgrade_rules.toml`. Ran `--version`/`--help`/`readelf` on the b9611
binary. The b12844 binary isn't on disk, so its `--help` wasn't checked. Upstream source
was read at tags `b9611` and `b12844` (raw.githubusercontent.com, `common/arg.cpp`,
`common/common.h`, `common/speculative.cpp`, `common/chat.cpp`,
`tools/server/server-task.cpp`, `server-common.cpp`, `server-context.cpp`). No request
went to any llama server, LiteLLM or Kronk route.

**Verdict:** the design holds with changes. Two of them have to land before the build
runs: the library path (1.1) and the LiteLLM message shape (2.1). Without 1.1 the swap
runs the new binary on the old libraries. Without 2.1 the direct probes measure a
request shape production never sends, and one of the three "faults waiting on a build"
isn't the build's fault.

## 1. Criteria that can't be checked as written, or contradict

1.1 **The unit pins the libraries too, and scope 4 changes only `ExecStart`.**
`systemd/llama-gemma4-e4b.service:11` sets
`LD_LIBRARY_PATH=…/llama-b9611-vulkan`. The binary's RUNPATH is `$ORIGIN` (`readelf -d`),
and `LD_LIBRARY_PATH` is searched before RUNPATH. A b12844 `llama-server` under that
line loads b9611's `libllama-server-impl.so`, `libllama.so` and `libggml*.so`. The same
applies to a bench process started "with the unit's flags" if the agent copies the
environment. Change: scope 1, 3 and 4 and the rollback name both lines (`Environment=`
and `ExecStart=`). The bench process runs with `LD_LIBRARY_PATH` set to its own
directory. The report shows `/proc/<pid>/maps` library paths for each server, the
candidate on 11497 and production after the swap.

1.2 **Keep rule 3's coordinator figures aren't in the bench output, and prompt tok/s
on a warm cache isn't a measurement.** The scoreboard has "med gen tok/s" and "med
composite s" (`coordinator_model_bench.py:486`). It has no median round time and no
prompt tok/s. `prompt_tps` is in each probe record's JSON (`:389`), but composite
records drop it (`:455-463`). Every probe resends the same system prompt, so after
the first request `prompt_n` is about the user message: m43-post3's `prompt_n` p50 is
18 (`docs/bench/music_stages_2026-11-28_m43-post3.json`). A rate over 18 tokens is
noise. Change: define "coordinator-bench median round time" as the median `elapsed_s`
over probe runs, from the JSON. Take prompt tok/s from a cold set: 10 coordinator
requests per server with a nonce at the head of the system message, which misses the
cache on either build. That is the figure behind the 1,388 ms for 2,294 tokens the item
is after.

1.3 **"No lower" on stochastic probes fails on noise.** Same build, same prompt, ten
minutes apart: base 28/28 then 27/28, hard set 14/21 then 15/21
(`docs/bench/coord_bench_2026-11-15_211110_m1-post.md`, `…_212044_m1-post-final.md`).
Gen tok/s across b9611 runs ranges 64.8 to 116.2 (same files, `m1-e2e-*`, `m1b-*`).
Change: keep rule 1 passes when no probe is more than 1 run below its b9611 count and
the total is within 2. A larger drop reruns both servers once before the verdict. Keep
rule 3's 5% applies to per-token rates (prompt on the cold set, generation). Round-time
p50 is reported beside output tokens per round, since a template change can move round
time by changing reply length.

1.4 **"Reruns the rows that overlap" (criteria line 123-125) can't be done for the
coordinator bench.** `main()` runs every probe (`:525-570`) and has no filter. Change:
for the coordinator bench, an overlap reruns that server's whole bench, or gets noted
and the coordinator judges it.

1.5 **Criterion 5, "`/services` and the props export show the new build":** neither
carries a build. The export writes `n_ctx`, `total_slots`, `model_alias` and sampling
from `/props` (`llama_props_export.py:163-165`), plus flags parsed from argv with argv[0]
skipped (`:75`). `/props` `build_info` is never read. Change: check `build_info` from
`GET /props` on 11438 and `systemctl --user show -p ExecStart -p Environment
llama-gemma4-e4b`. Or drop "show the new build" (adding a key to the export would be a
code change).

1.6 **"The requests of the m43-post3 corpus rows" is undefined for a quarter of
them.** 26 of 103 rows reached the music agent through the coordinator's `ask_music`
(rules `direct/default`, `direct/messy`, `direct/lead_in`). Their music task was a
query the model wrote, not the row text. Change: use the 77 rows m43-post3 ruled
`music/music`, with their recorded `text_sent` as the task. That still clears the "at
least 20".

1.7 Criterion 1: `--version` prints `version: 9611 (02182fc5b)`, so the check is
"reports 12844".

## 2. Cases the scope leaves undecided

2.1 **The LiteLLM hook rewrites the no-history request, and that's decision #107, not
b9611.** `litellm/hooks.py:40-46` merges consecutive same-role messages whenever the
list has no tool messages. `run_stream` sends `[system, time-system, user]` when there
is no history (`agents.py:835-842`). I checked it offline: a copy of `hooks._normalize`
with a stubbed `litellm` import returns one system message, `SYS\n\n[The local time is
…]`, then the user message. With history between them, the time message stays separate.
The template merges only `messages[0]` with the tool block (`M37-review.md:64`), so the
time text lands *before* the tool block. Each minute, everything after the system text
is evaluated again. That is #107's exact signature: no history 1,413 of 2,099 cached,
with history 2,100 of 2,121 (`M37-build.md:15-24`, `:191-194`). M37's render check went
straight to 11438 with Kronk's messages (`M37-build.md:179-182`), so it saw the
unmerged shape and couldn't find the cause. The music agent's round 1 has the same
shape. Its round 2 carries tool messages, so it goes through unmerged and its prefix
differs from round 1 before the tool block (inferred, not measured). Consequences for
M45:
- The investigation's "three known b9611 faults wait on a build" (lines 45-49) is two.
  Strike #107 from it.
- Direct probes on 11497 bypass the hook. Every direct music and cache request sends
  `hooks._normalize(messages)`, imported rather than copied. Otherwise the cache pairs
  measure a shape production never sends.
- The fix isn't M45's (LiteLLM change, out of scope, tenet 9). Record it against #107
  for the cache item.

2.2 **Silent default change:** `checkpoint_min_step` went from 256 to 8192
(`common/common.h` b9611:602, b12844:663). The unit doesn't set it. Under `--swa-full`
M37's journal showed `checkpoints: 0`, so it's probably inert, but nobody decided that.
Every flag the unit uses still exists in `arg.cpp` at b12844 with the same default:
`cache_reuse` 0, `swa_full` false, `cache_ram` 8192, `n_ctx_checkpoints` 32,
`kv_unified` false (auto with `-np` auto), `use_jinja` true, `reasoning_format`
deepseek, `flash_attn` auto, draft `n_max` 3. `--cache-ram` now reads "0 for decision
models" (`arg.cpp` b12844:1700). Gemma shouldn't be one, but only the log will say.
Change: the report diffs the startup log's slot and cache lines between builds (slots,
`n_ctx` per slot, unified KV, SWA, cache-ram, checkpoints) and `/props` `total_slots`.
Any difference is named.

2.3 **MTP is unconfirmed by the log on b12844.** `draft-mtp` is still in the type table
(`speculative.cpp` b12844:76). The "adding speculative implementation 'draft-mtp'"
line moved from `LOG_INF` (b9611:860) to a trace macro (b12844:1983). The drafter
GGUF dates from 2026-07, for b9611. `timings` carries `draft_n` only when it's above
zero (`server-common.cpp` b12844:162). Change: keep rule 5 adds `draft_n > 0` on every
generating round, and the report gives acceptance (`draft_n_accepted / draft_n`) per
server.

2.4 **Streamed parsing is the part that changed, and only the music probe can see
it.** Gemma4 tool-call handling was rewritten into a PEG format (`common/chat.cpp`
b12844:1119, `peg-gemma4`; 37 gemma4 mentions at b9611, 9 at b12844). Kronk streams
(`llm.py:75-84`). The coordinator bench doesn't (`coordinator_model_bench.py:360-370`).
The `timings` contract itself is unchanged in source: same names
(`server-common.cpp:147-167`), same placement on the last delta without
`include_usage` (`server-task.cpp` b12844:508-510, b9611:928-930), and the guard is
now `stats.is_set()`. The `/props` keys Kronk reads are all present
(`server-context.cpp` b12844:5661-5681). Change: the music probe streams as
`llm.stream` does and reads `timings` from the finish chunk. Keep rule 4 is judged on
that stream, not on a non-streamed response. Cheap extra: diff `POST /apply-template`
output for one coordinator request and one music request between the builds (render
only; both builds use the GGUF's template, since the unit has no
`--chat-template-file`).

2.5 **#110 can't show up with one client.** The re-processing comes from slot swaps:
idle slots saved and cleared when two conversations alternate (`model-locks.md:180-189`).
One client on 11497 gives 0 on both builds and tells you nothing. Change: the cache
pairs interleave a home and a coordinator conversation, as dev and production do.
Otherwise the report says #110 wasn't tested.

2.6 **History is where reasoning off broke, and the corpus excludes it.** `bench_rows`
drops rows with a history (`music_stages.py:529-530`). M44's failures were history
cases: off, 4 clean of 12 with history; 3 of 3 with none (`M44-e2e.md:69-75`). The M44
hang was a play after an earlier exchange. Change: the music probe adds M44's two
history requests ("play that album in the kitchen", "play some jazz in the kitchen",
rebuilt as M44-e2e did) for 5 tries each per server, with `max_tokens` 600. With
reasoning on these count toward keep rule 2. With reasoning off they're measurement
only.

2.7 **When the benches disagree:** the keep rule is an AND, so any failing line blocks
the swap. Say so, and apply the noise bands from 1.3 to both benches. Also say that the
cache and reasoning-off figures are report-only and decide nothing.

2.8 **A failure after the swap has no consequence written down.** Criteria 3-5 run on
the live server, and the rollback is described, but nothing triggers it. Change: if a
failure of 3, 4 or 5 survives the one fix round in the window, it rolls back.

## 3. Does the keep rule catch an ordinary-use regression?

No. It's one client, direct to the server, no LiteLLM, no history, no slot
interleaving, no streaming on the coordinator side, and nothing longer than a bench.
Ordinary use differs on every one of those: the hook's merged shape (2.1), slot swaps
between dev and production (2.5), plays after an exchange (2.6), streamed tool-call
parsing (2.4). There's also the reason the unit is on Vulkan at all, idle GPU spin and
hangs (unit lines 6-10, `INVESTIGATION_2026-06-09_hangs.md`). Nothing in M45 checks
idle behaviour.

Cheapest additions, none of which needs a new run:
- Shape and stream the direct probes as production does (`hooks._normalize`, streaming).
- Put the two M44 history requests in the music probe (20 requests per server).
- An idle check: `gpu_busy_percent` and power for 60 s with the candidate loaded and idle
  on 11497, then the same for b9611. Repeat on production an hour after the swap,
  beside the journal check.

The post-swap test (criteria 3-4) catches the rest on dev through LiteLLM, as long as
2.8 gives it a rollback trigger.

## 4. A simpler design

- **Put the music probe in `coordinator_model_bench.py`, not a new script.** That
  script already imports the agent registry, owns the 11497 port map, repeats probes and
  writes JSON and a scoreboard. A music probe set (the music agent's prompt and tool,
  `tool_choice: "required"`, streamed, shaped by `hooks._normalize`) plus a cold-prompt
  set makes one invocation per server, one scoreboard, one test file. Two scripts mean
  two transports to keep faithful.
- **Drop the reasoning-off measurement from M45.** It decides nothing here (out of scope,
  not in the keep rule), it doubles the music probe, and M44 already measured it on b9611.
  The later reasoning-off item measures it on whatever build is running then. That keeps
  M45 to the build alone.
