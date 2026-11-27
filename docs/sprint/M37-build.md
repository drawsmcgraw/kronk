# M37 build report: the clock moves to the end of the prompt

Build agent, 2026-11-27. Criteria: `M37-criteria.md` (its Rulings hold);
design: `M37-review.md`. Dev pair only; production untouched (no deploy,
no tag, no production request). `scripts/pipeline_bench.sh` not run.

## Verdict

Built as ruled. The suite passes. The time is right on every path
(25 of 25). Home pairs with the conversation resent pass criterion 2:
9 of 10 cached 4,040 of 4,061, against 893 before. The tenth is explained
below, and the clock didn't cause it.

**One finding against the design, and a question (end of this file).**
The coordinator pairs the ruling adds ("what time is it, Kronk", a
minute apart, no history) **fail the bar**: 1,413 of 2,099 cached, bar
2,039. The cause is the shape, not the text. With no earlier turns the
time message directly follows the system message, and llama.cpp (b9611)
then reuses only up to the end of the system text, so the tool block is
evaluated again. The same requests with one earlier exchange cache 2,100
of 2,121. Home with no history loses the same way: 1,811 of 4,012.
Kronk's bytes are identical across the minute except the time message,
and llama-server's own rendering of them shares 2,080 of 2,101 tokens.
The server keeps less than the prompts share. The review measured only
the with-history case (its point 3), so this didn't show there. Most
spoken requests arrive with no history, so the gain the item was ordered
for still misses the commonest voice request. It's better than before,
because the date, prompt and weather block now stay cached, but it's
short of the bar.

## What was built

`orchestrator/agents.py`:

- `TIME_MESSAGE_TEXT = "[The local time is {clock}.]"` and
  `time_message(instant)`, beside `kronk_facts()`; `_clock(instant)` is
  the one formatter ("4:02 PM EST", the house's zone, M35's form).
- `kronk_facts(instant=None)` states `- Today is Friday, November 27,
  2026.` and no time of day. The rest of the block is unchanged.
- `run_stream` reads `_utc_now()` once per run. It passes that instant
  to `kronk_facts` and to `time_message`, and appends the time message
  once, after `history_messages` and just before the request, before the
  loop. Later rounds append after the request. The forced final round
  reuses the list, so the message is never sent twice. The user message
  is the request byte for byte.
- `weather_context()` states "fetched at 3:49 PM EST" from tool_service's
  `fetched_at` (already in `/weather/cached`). If that field is missing
  it falls back to now minus `age_s`. Both callers are unchanged.

`orchestrator/settings_view.py`: a "Time message" row among the loop
texts (text and where). The "Ambient facts" and "Weather context" notes
are corrected. Live on dev, `GET /dev/api/settings`:
`{'name': 'Time message', 'where': 'orchestrator/agents.py
TIME_MESSAGE_TEXT', 'text': '[The local time is {clock}.]', ...}`.

Tests:

- `tests/test_m37_time_message.py` (new, 23 cases), criterion 1 as
  ruled. For the coordinator, a pinned specialist and a delegated
  specialist: the system text holds the date and no time of day, and the
  time message sits second to last. It stays put and appears exactly once
  in every call of a run that uses every tool round and then the forced
  final round. Talkie's run gets it. One instant
  (2026-11-28 04:59:59.9 UTC, a second clock read past midnight) gives
  "Friday, November 27, 2026" and "11:59 PM EST" from one read. A minute
  later, everything before the time message is identical, tools
  included, for home, coordinator and Talkie. The weather block gives
  the same text as the minutes pass, uses the fallback without
  `fetched_at`, and shows EDT in summer. Through the app (`/message`,
  `/api/chat`, `/voice/api/chat`; coordinator and home routes), the
  pipeline span, the agent span, the router's input, the `request`
  event and the session store hold the request text, and the generation
  span holds the messages sent, the time message included. Mutation
  checks: without the insert, 18 failed and 4 errored (with the M21
  pins); with a second clock read, 2 failed.
- `tests/test_m21_pins.py` (as M36 did): fixtures not regenerated. The
  test checks the time message is second to last and reads
  `[The local time is 9:05 AM EST.]`. It then puts the old clause
  (`; the local time is 9:05 AM EST`) and the old weather age
  (`fetched 10 minutes ago`) back before hashing. All 9 pass, so those
  two clauses are the only change to any pinned text.
- `test_m35_house_time.py`: each case checks the date line and the time
  message for their own form, then joins them into M35's line, so every
  expected string stays as written. `test_m36_specialist_turns.py`: the
  time message is expected between the turns and the request.
  `test_spoken_reply.py`: its `kronk_facts` stand-in takes the instant.

Docs: `docs/features/voice-pipeline.md` (a new "The clock sits at the
end of the prompt" bullet beside Ambient context, with the no-history
gap stated, and a Blog hooks line); `model-locks.md` and
`agents-as-tools-routing.md` (their "changes every minute" sentences,
now past tense with the gap).

## Criterion 2: cache across the minute (dev, after)

Dev pair rebuilt 16:31 EST. Requests through `/dev/api/chat`, 70 s
send to send. No `/api/status` call. No production gemma traffic in the
windows: 0 production `agent_round` events from 21:32 to 21:58 UTC.
"First-round s" is the `agent_round` duration (prompt eval plus
generation; uncapped, so it is mostly generation). "Eval" is the
server's prompt eval for that round from the llama-gemma4-e4b journal.

### Home, Boston follow-up with the conversation resent (16:32 to 16:45 EST)

Pair k is request k−1 then request k. Bar: prompt − 60 = 4,001.

| Pair | Sent | Cached / prompt | First-round s | Eval | Request s | Note |
| --: | :-- | --: | --: | :-- | --: | :-- |
| 1 | 16:34:03 | 4,040 / 4,061 | 2.76 | 21 tok | 2.79 | answered without get_weather |
| 2 | 16:35:13 | 4,040 / 4,061 | 1.90 | 21 tok, 66.6 ms | 4.73 | |
| 3 | 16:36:23 | 4,040 / 4,061 | 2.78 | 21 tok | 5.72 | |
| 4 | 16:37:33 | 4,040 / 4,061 | 1.46 | 21 tok | 4.23 | |
| 5 | 16:38:43 | 4,040 / 4,061 | 2.81 | 21 tok | 20.64 | get_weather: api.weather.gov did not answer, 15.01 s |
| 6 | 16:39:53 | 4,040 / 4,061 | 2.46 | 21 tok | 5.54 | |
| 7 | 16:41:03 | 4,039 / 4,061 | 3.12 | 22 tok | 3.15 | answered without get_weather |
| 8 | 16:42:13 | 4,040 / 4,061 | 2.92 | 21 tok, 65.2 ms | 23.93 | get_weather `httpx.ConnectTimeout`, 15.01 s; ended on the forced round |
| 9 | 16:43:23 | **1,802 / 4,061** | 2.04 | 2,259 tok, 1,433 ms | 4.66 | see below |
| 10 | 16:44:33 | 4,040 / 4,061 | 2.50 | 21 tok, 64.4 ms | 5.37 | |

9 of 10 at or above the bar. Medians: first round 2.63 s, request
5.05 s (two of the ten include a 15 s weather timeout). Every met pair
evaluated 21 or 22 tokens, about 65 ms. `forcing full prompt
re-processing` lines in the window: **0**. No dev weather refresh in the
window (the next was 21:49:11 UTC).

**Pair 9.** Request 8's `get_weather` for Boston hit
`httpx.ConnectTimeout` to api.weather.gov (tool_service-dev log,
21:42:31 UTC). The model tried twice more, and the run ended on the
forced no-tools round (`synthesis_forced`, prompt 2,070). The slot then
held a prompt with no tool block, and request 9 shared 1,802 tokens
with it. The cause is the weather timeout and the forced round, not the
clock. Named, not counted.

**Before** (`M37-review.md` point 3, not re-run): 893 of 4,049 in each of
rounds 1 to 3, first rounds 2.67, 4.04, 4.25 s (`max_tokens` 200);
`M36-promote.md`: the whole request 8.08 s a minute later against 5.0 s
in the same minute. In tokens: about 3,156 evaluated each time, roughly
2 s at the 1,550 tokens/s the journal shows. After: 21 tokens, 65 ms.
The first-round seconds don't fall by that much, because generation
dominates an uncapped round and varies run to run (the review's
`max_tokens` 200 runs measured 1.35 to 1.71 s for this form).

### Coordinator, "what time is it, Kronk", no history (16:45 to 16:56 EST)

Bar: 2,099 − 60 = 2,039.

| Pair | Sent | Cached / prompt | First-round s | Eval | Request s |
| --: | :-- | --: | --: | :-- | --: |
| 1 | 16:46:36 | 1,413 / 2,099 | 1.12 | 686 tok, 486.7 ms | 1.13 |
| 2 | 16:47:46 | 1,413 / 2,099 | 0.59 | 686 tok | 0.61 |
| 3 | 16:48:56 | 1,413 / 2,099 | 1.00 | 686 tok | 1.02 |
| 4 | 16:50:06 | 676 / 2,098 | 1.34 | 1,422 tok, 847 ms | 1.37 |
| 5 | 16:51:16 | 1,412 / 2,098 | 0.89 | 686 tok, 486.5 ms | 0.92 |
| 6 | 16:52:26 | 1,412 / 2,098 | 1.10 | 686 tok | 1.14 |
| 7 | 16:53:36 | 1,412 / 2,098 | 0.93 | 686 tok | 0.97 |
| 8 | 16:54:46 | 1,412 / 2,098 | 1.64 | 686 tok | 1.66 |
| 9 | 16:55:56 | 1,412 / 2,098 | 0.92 | 686 tok | 0.96 |

**0 of 8 counted pairs meet the bar.** Pair 4 straddles the dev weather
refresh (21:49:11 UTC; 676 cached, the weather block changed). Shown,
not counted. `forcing full prompt re-processing` lines from 21:45:26 to
21:57:49 UTC: 1. No pair shows its signature (0 cached), and the voice
and Talkie runs share the window.

On the voice shim, ten requests 8 s apart (16:55:58 to 16:57:12): 2,144
of 2,145 inside a minute (7 of 10). At each minute turn, 1,459 of 2,145
(16:56:06 and 16:57:02). The first was 1,404 after the typed run. The
shortfall is 686 tokens in both mounts: 1,459 − 1,413 = 46 is the
spoken-reply line at the end of the system text.

### Why: the time message directly after the system message

- Kronk's side is right. A probe in the dev container (llm.stream
  patched, nothing written, no model call) ran `_run_pipeline` for this
  request at 16:50 and 16:51. The messages JSON first differs at
  character 5,215 of 5,283, inside the time message. The tools JSON is
  identical.
- llama-server's rendering is right. `POST /apply-template` and
  `/tokenize` on 127.0.0.1:11438 (render only, no generation) with those
  exact messages and tools: 2,101 tokens each, common prefix 2,080. In
  both shapes the time message renders as its own `<|turn>system` after
  the tool block.
- The server keeps less. The journal for pair 5:
  `selected slot by LCP similarity, sim_best = 0.673 ..., f_keep =
  0.654` on a slot holding 2,157 tokens, i.e. about 1,411 kept, then
  `prompt eval ... / 686 tokens`. No context checkpoints (`--swa-full`;
  the journal lists `checkpoints: 0`).
- The shape decides it. Same agents, one variable, 70 s apart, 17:01 to
  17:06 EST:

  | Request | History | Pairs | Cached / prompt |
  | :-- | :-- | :-- | :-- |
  | coordinator "what time is it, Kronk" | one exchange | 2 | 2,100 / 2,121, 2,100 / 2,121 (eval 21 tok) |
  | home "what's the weather tonight" | none | 2 | 1,811 / 4,012, 1,811 / 4,012 (eval 2,201 tok, 1.41 s) |

  With an earlier exchange between them the coordinator passes. With
  none, home fails the way the coordinator did.

Why llama.cpp b9611 matches only to the end of the system text when two
system messages lead the list, I didn't establish. No b9611 source is
on the box. The b11413 source nearby has gemma4 workarounds and a
system-merge helper, but it's a different build, and it is not
evidence. The server's settings are out of M37's scope.

## Criterion 3: the time is right (dev)

Wall clock in the house's zone at send and reply, against the answer.
All answers say EST.

| Path | Request | Right | Answers (all in the minute sent or replied) |
| :-- | :-- | --: | :-- |
| `/dev/api/chat` | "what time is it, Kronk" | 10 / 10 | 4:45, 4:46, 4:47, 4:48, 4:50, 4:51, 4:52, 4:53, 4:54, 4:55 PM EST, sent 16:45:26 to 16:55:56, one each |
| `/dev/voice/api/chat` | "what time is it, Kronk" | 10 / 10 | 4:55, then 4:56 ×7, then 4:57 ×2; sent 16:55:58 to 16:57:10 |
| `/dev/api/chat` | "ask talkie what time it is" | 5 / 5 | "It is 4:57 PM EASTERN standard time", "… eastern standard time", "It is 4:57 PM EST.", "… EASTERN STANDARD TIME", "… Eastern Standard Time."; sent 16:57:14 to 16:57:46 |
| `/dev/api/chat` with one exchange | "what time is it, Kronk" | 3 / 3 | 5:01, 5:02, 5:03 PM EST |

Talkie went through route `talkie`, and the coordinator requests
through route `direct` (rule default). The date was not provable now.
The window is 19:00 to midnight EST (M35's ruling), and the runs ended
at 17:06. `test_one_instant_gives_the_date_and_the_time_at_midnight`
stands in. Two voice answers added the date unasked ("Today is Friday,
November 27, 2026."), and it was right. The M35 corpus rows are in the
suite's layer one and pass.

## Criteria 4, 5, 7

Not this agent's. The silent replay after (4) and `pipeline_bench.sh`
(5) are the coordinator's. 7 is at promotion.

## Suite

`./scripts/run_tests.sh` on the committed tree (c2459a2), exit 0:

```
-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
===== 8616 passed, 3 skipped, 62 xfailed, 6 warnings in 219.03s (0:03:39) ======
```

A run with this report still untracked failed one test,
`test_m34_work_db.py::test_criterion_2_every_difference_from_the_old_reader_has_a_class`
(`{'GONE': ['items[M37].steps[M37-build.md]']}`). That test compares the
working tree's files with an import at HEAD, so an uncommitted
`docs/sprint/` file is a difference. It passes once the file is
committed, as above. It isn't a regression, but it will catch any
coordinator who runs the suite with a step file still uncommitted.

## Found in passing (not M37)

- `tool_error` for `get_weather` carries `"error": ""` on an
  `httpx.ConnectTimeout` (pairs 5 and 8). `str()` of that exception is
  empty, so the event names no cause (tenet 7). Incident-doc material,
  not a roadmap line, if the coordinator wants it.
- Home answered "what's the weather there tonight" without calling
  get_weather twice in eleven (pairs 1 and 7; pair 7: "I do not have
  real-time weather data for Boston"). M36's measured rate was 6 of 6
  with a call. Eleven sends are not a measurement; it's noted for the
  replay.

## Question for the coordinator

The ruled form leaves the no-history request (most speech, and every
coordinator pair criterion 2 adds) re-evaluating its tool block across a
minute: about 686 tokens and 0.49 s on the coordinator, about 2,200
tokens and 1.4 s on home. Before M37 home evaluated about 3,156 (893 of
4,049 cached); the coordinator's before was not measured. How do we treat
criterion 2's coordinator bar?

1. Accept as is: with-history requests meet the bar, no-history
   requests gain part of it, and the coordinator bar is reworded to
   "with history".
2. A follow-up on the form for the no-history case (for instance, the
   time message after the request, or another role), measured on both
   models as the review did. Talkie's 0 of 3 rules out the head of the
   user message.
3. Find why llama.cpp b9611 keeps less than the rendered prefix when two
   system messages lead. That's a llama.cpp investigation, out of M37's
   scope.

I stopped here: committed as built, nothing changed for the finding.
