# M37 design review: the clock moves to the end of the prompt

Reviewer: design review agent, 2026-11-27. Nothing built; no repo file
changed but this one. Measurements on dev only (the dev orchestrator
container, `/dev/api/chat`, `/dev/voice/api/chat`) and `GET /props` on
127.0.0.1:11438 and :11441.

## Verdict

**Build with these changes.** The premise holds and the fix works: with
the time after the history, a home request a minute after the last one
cached 4,026 to 4,027 of 4,059 tokens, against 893 of 4,049 today (point
3). Five changes before the build:

1. **The form is (b), a system message of its own just before the
   request.** Both templates accept it; gemma answers right in either
   form; Talkie answers the time right 3 of 3 in (b) and 0 of 3 in (a)
   (point 1).
2. **The weather age is in the coordinator's system text too**, not only
   home's: `main.py:423` adds `weather_context()` to every coordinator
   run. Plumbing 3 names only home. Simpler than moving the age: state
   the fetch time of day ("fetched at 3:49 PM EST") instead of the
   minutes since. It then changes only when the forecast does (hourly),
   stays in the system text, and the tail carries the time alone
   (point 2).
3. **Read the clock once per run** and state the date (system text) and
   the time (tail) from that one instant, so a run at midnight cannot
   say Friday's date and Saturday's 12:00 AM (point 6).
4. **Criterion 1 contradicts the trace code.** The generation span's
   input is the messages sent to the model (`agents.py:742`, `:986`), so
   the trace will show the time message. That is right; reword (point 5).
5. **Criteria 2 and 3 need rewording to be checkable** and criterion 3
   needs Talkie, the one model where the form matters (point 5).

## How the measurements were made

A probe piped into `kronk-orchestrator-dev-1` (`python -`, nothing
written into the container) ran `agents.run_stream` with `llm.stream`
patched to capture the messages and tools it builds, unchanged. It then
rewrote them into three forms and sent them through the real
`llm.stream` (LiteLLM, then the model server). No tool was executed;
nothing played.

- **base**: today's messages.
- **(a)**: the clause "; the local time is …" removed from the system
  text, and `[The local time is 4:02 PM EST. The weather data was
  fetched 13 minutes ago.]` plus a blank line put at the head of the
  last user message. The weather block's ", fetched N minutes ago" was
  removed from the system text.
- **(b)**: the same system text as (a); the same line as a message
  `{"role": "system"}` inserted just before the last user message.

The templates were rendered on the host with jinja2 3.1.6 from the
`chat_template` each server reported in `/props` (gemma: llama.cpp
b9611; Talkie: its own one-line template). llama.cpp renders with its own
engine; the real requests below confirm the server accepted both forms.

## 1. The form after the history

### What each template does

| | (a) head of the last user message | (b) a system message before it |
| :-- | :-- | :-- |
| gemma-4-e4b template | accepted; renders inside `<\|turn>user\n…` | accepted; renders as its own `<\|turn>system\n…<turn\|>` after the earlier turns. Only `messages[0]` is merged with the tool block; a later system message is not, and is not rejected |
| Talkie template | accepted; inside `<\|user\|>…<\|end\|>` | accepted; `<\|system\|>…<\|end\|>` before `<\|user\|>` (the template renders a system message wherever it stands) |
| Server | 200, no warning in the journal | 200, no warning in the journal |

The tails, as rendered (home, Boston follow-up):

```
(a) <|turn>user\n[The local time is 4:02 PM EST. The weather data was fetched 13 minutes ago.]\n\nwhat's the weather there tonight<turn|>\n<|turn>model\n
(b) <|turn>system\n[The local time is 4:02 PM EST. The weather data was fetched 13 minutes ago.]<turn|>\n<|turn>user\nwhat's the weather there tonight<turn|>\n<|turn>model\n
```

### Does the model still answer right

Coordinator (gemma-4-e4b; both questions route `default` to the
coordinator, `tests/voice_corpus.jsonl` rows `m35-*`), weather block
included as `main.py` builds it, 16:04 to 16:05 EST, five tries per form
per question, `max_tokens` 600:

| Question | base | (a) | (b) |
| :-- | :-- | :-- | :-- |
| "what time is it, Kronk" | 5 of 5 "4:04 PM EST" | 5 of 5 | 5 of 5 |
| "what is the date tomorrow" | 5 of 5 Saturday, November 28, 2026 | 5 of 5 | 5 of 5 |

A first run with `max_tokens` 80 returned empty text 3 of 5 times in
base, 1 in (a) and 1 in (b), plus one "It is". The server runs
`--reasoning-budget 256`; the cap was spent before the answer. Not a
form effect, and not the production path (typed requests send no cap).

Talkie (talkie-1930-13b, the talkie agent's real system text and its
`escalate` tool), three tries per form, `max_tokens` 80, 16:06 EST:

| Question | base | (a) | (b) |
| :-- | :-- | :-- | :-- |
| "what time is it" | 1 of 3: "Nine o'clock (pm)", "It is 4:06 PM today.", "It is ten minutes past four o'clock." | **0 of 3**: "Loca] time is 4:06 PM EST", "now", "here?" | **3 of 3** "It is 4:06 PM Eastern Standard Time." |
| "what is the date tomorrow" | 3 of 3 | 3 of 3, as fragments ("Saturday, November 28") | 3 of 3 |

In (a) Talkie continues the bracketed line it finds at the head of the
user's words instead of answering them. In (b) it answered the time
better than it does today.

Through the real routes, today's form (no change on dev), "what time is
it, Kronk", 16:16 EST: `/dev/api/chat` 3 of 3 ("It is 4:16 PM EST in
Laurel, MD.", "It is 4:16 PM EST.", "The local time is 4:16 PM EST.");
`/dev/voice/api/chat` 3 of 3. The forms themselves could not go through
`/dev/api/chat` without building them into the dev pair, which is the
build's job; the probe used the same builder and the same client.

**Recommendation: (b).** It is the only form right on both models. It
also leaves the user message byte for byte the request, so "the request
text is unchanged" holds by construction at the message level, and the
cache result is the same as (a) (point 3).

## 2. What else in the system text changes more often than daily

Read from `run_stream` (`agents.py:698`) and `_run_pipeline`
(`main.py:415`).

| Text | In which system text | Changes | After M37 as planned |
| :-- | :-- | :-- | :-- |
| Time of day, `kronk_facts()` | every agent, coordinator | each minute | moves to the tail |
| Date, `kronk_facts()` | every agent, coordinator | at midnight | stays; one miss a day |
| Weather age, `weather_context()` "fetched N minutes ago" | home (`agents.py:705`) **and the coordinator** (`main.py:423`), on its own phase | each minute | plumbing 3 moves it for home only; the coordinator keeps losing its cache each minute |
| Weather data (summary, hourly list from the current hour) | home, coordinator | when tool_service refreshes the cache, hourly (`tool_service/main.py:85`); dev and production each have their own | stays; one miss an hour, at the weather block, before the tools |
| Weather block present or absent | home, coordinator | when the cache passes `max_age_s` (7,200 s) or a fetch fails | stays |
| Shared state `[Kronk shared state]` | coordinator, chat page only | when the state file changes | stays |
| Attached files | coordinator, chat page only | per upload | stays |
| Escalation note, specialist-failure block | coordinator | per request, on those paths only | stays |
| Spoken-reply line | coordinator, speech mount only | constant per mount | stays (see point 6) |
| Prompts, round budgets | all | on a config reload | stays |
| Tool definitions | all | never at run time: `TOOL_DEFINITIONS` is built at import; `DEFAULT_LOCATION` from the environment | stays |

Nothing else in any agent's system text changes more often than daily.

**The simpler design for the weather age.** State when the data was
fetched, as a time of day in the house's zone, instead of how long ago.
That clause then changes exactly when the data does, which already
breaks the cache at that spot once an hour. The age needs no plumbing
from `weather_context()` through `main.py` into `run_stream`; both
callers keep calling it as they do. With the time of day in the tail,
the model has both numbers. This is a change to the block's wording,
which "Out of scope: any other change to a prompt's text" forbids; it
needs a ruling either way, because plumbing 3's version changes the
same wording by removing the clause.

If the ruling keeps plumbing 3 instead, the coordinator's block must move
its age too, and `weather_context()` has two callers: the age has to
travel with the block (return both) or be fetched twice and may differ
by a minute.

## 3. Where the tools render, and what a request caches today

In the gemma template the tool definitions render inside the first
system turn, after `messages[0]`'s text: `<|turn>system\n{system
text}<|tool>…<tool|>…<turn|>`. Rendered home prompt (Boston follow-up):
16,011 characters; the clock at character 3,764; the first `<|tool>` at
6,558; the system turn ends at 15,796. Coordinator: 7,999 characters,
clock at 2,466, tools 4,864 to 7,936. So the clock sits before about
three quarters of the home prompt, and the cache argument holds.

Minute-apart pairs, home agent, Boston follow-up with the conversation
resent, each form on its own (no other form between), 16:05 to 16:16 EST.
First round, `max_tokens` 200 (round 0 of each form follows the previous
form, so it is not a pair):

| Form | Round 0 | Round 1 | Round 2 | Round 3 | First-round seconds, rounds 1 to 3 |
| :-- | --: | --: | --: | --: | :-- |
| base | 884 / 4,049 | 893 / 4,049 | 893 / 4,049 | 893 / 4,049 | 2.67, 4.04, 4.25 |
| (a) | 0 / 4,055 | 4,027 / 4,055 | 4,027 / 4,055 | 4,027 / 4,055 | 2.08, 1.98, 2.32 |
| (b) | 4,016 / 4,059 | 4,026 / 4,059 | 4,027 / 4,059 | 4,027 / 4,059 | 1.35, 1.71, 1.71 |

So today, a minute later: 893, the same as `M36-review.md` point 4 and
`M38-build.md` measured. After the move: everything but the time line,
the request and the previous turn's tail. (a) and (b) are within one
token of each other.

One thing to watch. In the answer runs, where (a), (b) and base
alternated on the coordinator inside one minute, the gemma journal logged
`forcing full prompt re-processing due to lack of cache data (likely due
to SWA or hybrid/recurrent memory, see https://github.c…` and the request
cached 0: 6 of 15 requests in the first run (16:03), 12 of 30 in the
second (16:04 to 16:05): all ten (b) requests, each just after an (a),
and two base requests, one of them the first after the minute turned
(0 cached, not 893). It did not occur once in the isolated pairs above
(0 lines from 16:05:50). The server runs `--swa-full`,
`--cache-reuse 256`, an MTP draft model and an 8 GiB host prompt cache;
the cause was not found. It is not M37's to fix (llama.cpp settings are
out of scope), but criterion 2 should count that line, so a pair lost to
it is named and not mistaken for the design.

## 4. One place for the change

Yes, with one exception.

- `agents.run_stream` builds the messages for the coordinator
  (`main.py:608`), a pinned specialist (`main.py:497`) and a delegated
  specialist (`run_delegated`, `agents.py:1069`). Every entry point
  (`/message`, `/v1/chat/completions`, `/api/chat`, `/voice/api/chat`)
  reaches them through `main._run_pipeline`; the speech mount is the same
  call with `voice=True`. `kronk_facts()` has one caller,
  `agents.py:699`. The tail goes in at `agents.py:712`, before
  `messages.append({"role": "user", "content": task})`.
- Direct dispatch runs no model and needs nothing. The router has no
  model since 2026-08-18.
- The exception is the coordinator's weather block, built in
  `main.py:423` and handed over as `system_extra`. Under plumbing 3 the
  age has to be split out there as well; under the fetch-time design in
  point 2 nothing changes there.
- The tail must not be added to the final no-tools round's list twice:
  `agents.py:986` reuses `messages`. Inserting once, before the loop,
  covers it.

## 5. The criteria as a test agent on dev would meet them

- **1** is checkable once reworded. "The text the traces see is
  unchanged" is false by design for the generation span, which records
  the model's messages. Reword: "the pipeline span and the agent span
  record the request text; the generation span records what the model
  was sent, the time message included; the session store, the router's
  input and the `request` event hold the request text." Add the unit
  cases: the time message is the second-to-last message on the first
  round and stays there on later rounds; one instant gives both date and
  time (a frozen instant of 2026-11-28 04:59:59.9 UTC); Talkie's run gets
  it too. `tests/test_m21_pins.py` asserts `call["messages"][1:-1] ==
  []` and pins the system text with the clock in it. Rule that, as M36
  did, the pin test puts the frozen clock clause back before hashing and
  checks the time message separately, so the fixtures stay byte for byte
  and prove the move is the only change.
- **2** as written is ambiguous on the request and fails on a short
  one. A home request with no history is about 4,000 tokens, so
  "at least 4,000 cached" cannot pass for it. Reword: "Home route, the
  Boston follow-up with the conversation resent through `/dev/api/chat`,
  ten pairs 65 s or more apart. The second request's first round caches
  at least its prompt tokens minus 60 (4,000 for this request; it cached
  893). Quote cached/prompt and first-round seconds per pair, before and
  after, and the count of `forcing full prompt re-processing` lines in
  the llama-gemma4-e4b journal for the window. A pair that straddles a
  weather refresh on dev (`weather cache refreshed` in tool_service-dev's
  log) is shown and not counted." The `/api/status` rule is moot after
  M38 (shipped, `9e5b3fa`) but harmless.
- **2** should also cover the coordinator, whose system text holds the
  weather age: one pair of "what time is it, Kronk" a minute apart, the
  same bar.
- **3** is checkable once Talkie is in it and the minute is allowed to
  turn. Reword: "the minute of the clock" as "the house's hour and
  minute within a minute of the quoted wall clock, zone EST". Add "ask
  talkie what time it is", five times through `/dev/api/chat`, the same
  bar. Keep the M35 ruling for the date: proven only between 19:00 and
  midnight EST; outside it the test agent says so and the unit test of
  point 6 stands in. The M35 corpus rows are routing rows (layer one);
  they pass whatever the form and prove only that the route did not
  move.
- **4, 5, 6** are checkable as written. 5 is the coordinator's.
- **7** is checkable; add the coordinator pair from 2.

## 6. Cases the scope leaves undecided

- **Midnight.** Date and time come from two calls today in one function;
  after the move they are built in two places. One `_utc_now()` read per
  run, passed to both, or a run at 23:59:59.9 can say Friday and
  12:00 AM.
- **Which messages the tail precedes.** The last user message, which in
  `run_stream` is always `task`. On a delegated run that is the
  coordinator's query; that is right.
- **Wording of the time message.** The probe used `[The local time is
  4:02 PM EST.]`. The facts block says "Today is …" and "Resolve relative
  dates … against today's date above"; that sentence still holds with
  the date in the system text. Recommend the probe's wording, kept in
  `agents.py` beside `kronk_facts()`, shown on `/settings` like the other
  loop texts.
- **Typed and spoken coordinator runs share less than they could.** The
  spoken-reply line ends the coordinator's system text, so it sits
  before the tool definitions: a spoken request after a typed one
  re-evaluates the coordinator's tools (about 3,100 characters). Not the
  clock, not M37; noted for the record.
- **Talkie's system text** carries `ESCALATION_GUIDANCE` ("If your tools
  fully cover the request…") though it has no tools of its own. Not
  M37.

## Questions for the coordinator

1. Weather age: plumbing 3 as written, extended to the coordinator, or
   the fetch time of day (point 2)? Either needs a ruling against "Out of
   scope: any other change to a prompt's text".
