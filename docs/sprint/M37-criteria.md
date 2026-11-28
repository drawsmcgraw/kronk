# M37 pass criteria: the clock moves to the end of the prompt

Source: decision #95, from `M36-review.md` point 4: "The clock in every
prompt sits at token 893 of about 4,230, so the model's prompt cache is
emptied every minute. Move it to the end as its own item (latency), or
leave?" Drew, 2026-11-26: "Item: move it".

Handoff line: the time of day leaves the system text and goes just
before the request, so a request a minute after the last one reuses the
cached prompt instead of evaluating about 3,300 tokens again.

Plan doc: this file. Tier 3 (every agent's prompt; the agent loop): a
design review, build, one test, a fresh narrow test after any fix.

## What the investigation found (coordinator, 2026-11-26)

- `orchestrator/agents.py` `kronk_facts()` writes "Today is …; the local
  time is 8:14 PM EST." to the minute (M35: the house's zone).
  `run_stream` builds the system text as the agent's prompt, then
  `kronk_facts()`, then the escalation text, any extra, and for `home`
  the weather block. The chat template renders the tool definitions
  after the system text (`M36-review.md` point 4), so a change at token
  893 discards the cache for the rest of the system text and every tool
  definition.
- Measured on dev after M36 (`M36-promote.md`), home route, the Boston
  follow-up through `/dev/api/chat`: same minute, the first round
  cached 4,183 of 4,184 tokens and took 2.46 s; a minute later it cached
  893 of 4,184 and took 4.95 s. The whole request: 5.0 s against 8.08 s.
  Speech is a request that usually comes minutes after the last one, so
  it pays the cold cost most of the time.
- The date changes once a day; only the time changes each minute.

## Plumbing (coordinator's decisions, open to the review)

1. The date stays in `kronk_facts()`. The time of day leaves the system
   text and goes after the history, just before the request, in the copy
   of the messages sent to the model only. The text the router, the
   session store, the logs and the traces see is unchanged.
2. The form (a line at the head of the last user message, or a message
   of its own before it) is the review's to measure against the chat
   template llama.cpp applies to `gemma-4-e4b`, and Talkie's. Whichever
   it is, it is one function used by every path that calls
   `kronk_facts()`.
3. The home weather block's age ("fetched N minutes ago",
   `agents.weather_context`, `age_s // 60`) changes the system text once
   a minute on its own phase, as the clock does (`M38-build.md` point 6:
   it cost a measured run its cache, 1,086 of 4,073 cached). It is the
   same variable, text that changes each minute inside the system text,
   so it moves with the clock: the weather data stays in the system
   text, its age goes after the history beside the time. The review
   measures that nothing else in any agent's system text changes more
   often than daily.

## Criteria

1. Unit: for the coordinator, a pinned specialist and a delegated
   specialist, the system text holds the date and no time of day; the
   time is in the agreed place, after the history; the request text the
   router and the session store see is unchanged.
2. On dev, home route, ten pairs of requests a minute or more apart,
   with no `/api/status` call between them (one empties the cache:
   `M38-criteria.md`): the first round of the second request caches at
   least 4,000 tokens (it cached 893); first-round times and request
   times quoted, before and after.
3. The time is still right, ten times each through `/dev/api/chat` and
   `/dev/voice/api/chat`: "what time is it, Kronk" (typed; a spoken one
   is answered by Home Assistant) gives the minute of the clock; "what
   is the date tomorrow" after 19:00 EST gives the next local day; the
   M35 corpus rows pass.
4. The voice corpus and the silent replay before and after: no row
   changes route or tool.
5. `pipeline_bench.sh` on dev before and after (the coordinator's):
   every prompt answers; medians within noise or better.
6. The suite passes; last lines quoted.
7. By the coordinator at promotion, on production: a time question on
   both shims; two home requests a minute apart, the second's first
   round cached at least 4,000 tokens.

## Out of scope

- The weather data's own place (only its age moves, plumbing 3).
- Any other change to a prompt's text.
- llama.cpp's cache settings.

## Rulings

- 2026-11-27, coordinator, on the design review (`M37-review.md`: build
  with these changes). All taken; where the text above differs, this
  holds.
  - **The form** (review 1): the time is a message of its own,
    `{"role": "system"}`, inserted once in `run_stream` just before the
    request (after the history; before the loop, so the final no-tools
    round does not get it twice). Wording: `[The local time is 4:02 PM
    EST.]`, kept in `agents.py` beside `kronk_facts()` and shown on
    `/settings` like the other loop texts. The user message stays the
    request byte for byte. Both chat templates accept it; Talkie
    answered the time 3 of 3 in this form and 0 of 3 at the head of the
    user message.
  - **The weather age** (review 2; this ruling overrides plumbing 3 and
    "Out of scope: any other change to a prompt's text" for this one
    clause): the weather block states when its data was fetched, as a
    time of day in the house's zone ("fetched at 3:49 PM EST"), in place
    of "fetched N minutes ago". The clause then changes only when the
    data does (hourly), the block stays in the system text, and both its
    callers (home in `run_stream`, the coordinator in `main.py`) are
    unchanged. The tail carries the time alone.
  - **One instant per run** (review 6): `_utc_now()` read once per run
    and passed to the date in the system text and the time in the tail.
  - **Criterion 1** as review 5 rewords it: the pipeline and agent spans,
    the session store, the router's input and the `request` event hold
    the request text; the generation span records what the model was
    sent, the time message included. Unit cases added: the time message
    second-to-last on the first round and still there on later rounds;
    one instant gives both (a frozen 2026-11-28 04:59:59.9 UTC); Talkie's
    run gets it. `tests/test_m21_pins.py`: as M36 did, the test puts the
    frozen clock clause back before hashing and checks the time message
    separately, so the fixtures stay byte for byte.
  - **Criterion 2** as review 5 rewords it: the Boston follow-up with the
    conversation resent through `/dev/api/chat`, ten pairs 65 s or more
    apart; the second request's first round caches at least its prompt
    tokens minus 60 (it cached 893); cached/prompt and first-round
    seconds per pair, before and after; the count of `forcing full
    prompt re-processing` lines in the llama-gemma4-e4b journal for the
    window (a pair lost to it is named, not counted against the design;
    its cause is not M37's); a pair across a dev weather refresh shown
    and not counted. Plus the coordinator: "what time is it, Kronk" in
    pairs a minute apart, the same bar.
  - **Criterion 3** as review 5 rewords it: the house's hour and minute
    within a minute of the wall clock, zone EST; "ask talkie what time
    it is" five times through `/dev/api/chat`, the same bar; the date
    proven only between 19:00 and midnight EST (M35's ruling), the unit
    test of the midnight instant standing in outside it.
  - **Criterion 7** adds the coordinator pair.
  - Not M37, noted (review 6): the spoken-reply line sits before the
    coordinator's tool definitions; Talkie's system text carries the
    escalation guidance though it has no tools.
- 2026-11-27, Drew, on `M37-build.md`'s question (no-history requests
  keep the cache only to the end of the system text: home 1,811 of
  4,012, coordinator 1,413 of 2,099): "Ship it, stop". Criterion 2's
  coordinator bar is read with history (2,100 of 2,121 cached, met);
  the no-history case is accepted as a partial gain (every case faster
  than before, none slower) and goes to Drew as an open decision: a
  placement for the no-history case, or a llama.cpp investigation.
