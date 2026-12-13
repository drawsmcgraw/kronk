# M60 build report

Build agent, 2026-12-13. Criteria: `M60-criteria.md` (Decisions and Review
rulings followed as written); review `M60-review.md`; before set
`M60-before.md`. No prompt and no live config directory was changed; no
prompt line was added.

## What changed, per file

- **`tool_service/main.py`**
  - `MA_READ_COMMANDS` gains `player_queues/get` (one queue, read only).
  - New: `MA_QUEUE_SOURCE` ("Music Assistant Queue"), `LISTED_STATES`
    (playing, paused, buffering), `NOTHING_PLAYING` ("Nothing is playing on
    any speaker."), `MA_STATION_READ_TIMEOUT_S` (0.3).
  - `playing_listed(state)`: HA state playing, paused or buffering, with
    `source == "Music Assistant Queue"` and an `active_queue`. A TV app on a
    Shield's MA entity is left out by these facts (review B1).
  - `queue_station_name(queue)` (pure): the station only when `sources` is
    exactly one item with `media_type == "radio"` and a name.
  - `queue_station(queue_id)` (async): `ma_read("player_queues/get")` under
    `asyncio.wait_for(…, 0.3)`, which bounds connect, auth and the call
    together. Returns (station or None, `named` | `none` | `failed` |
    `timeout` | `no_queue`); never raises; a failure or expiry is a warning
    ("… described without the station") and span `music.queue_station`
    carries `music.station_read`.
  - `describe_playing(state, label, station=None)`, still pure: with a
    station and a content id not under `/radio/`, "Playing: <title> by
    <artist>, on <station>, on <label>, from <service>." (service from the
    track's scheme, no "from the album"); everything else as before.
  - `POST /music/now_playing`: after the HA read, `queue_station` for a
    listed player (no MA call otherwise), then `describe_playing(state,
    label, station)`; answer gains `station`. Span `music.now_playing`:
    `music.station_named`, `music.station_read`.
  - New `GET /music/playing`: M56's `_fetch_players` (one template call);
    `/api/states/<e>` only for players the template has playing, paused or
    buffering (concurrent); `playing_listed` filters; `queue_station` only
    for listed players (concurrent, under span `music.playing` with
    `music.playing_count`, `music.stations_named`); label
    `_label([p], p["area"])`; sorted by label. Answer: `{"players":
    [{label, name, entity_id, state, station, station_read, detail}],
    "line": <details joined by a space, or NOTHING_PLAYING>}`. Nothing
    listed: one template render, no state read, no MA call. M56's
    `/music/players` is untouched.
- **`orchestrator/agents.py`**
  - `AgentConfig.playing_line` (default False); True on `COORDINATOR` and
    `AGENTS["home"]` only.
  - `PLAYING_TIMEOUT_S = 1.0`; `read_playing()` GETs `/music/playing` under
    `asyncio.wait_for(…, 1.0)`, checks the answer's shape, returns
    `PlayingRead(outcome, line, count, ms)`: `built` (players listed),
    `none` (the nothing sentence), `failed` (no line, warning "what the
    speakers play is unavailable; the run goes without it (<ms> ms): …").
  - `playing_request` ContextVar holding a `PlayingScope` (the result and an
    `asyncio.Lock`); `playing_for_run()` reads at the first flagged run in
    the request and hands later flagged runs the stored result. The first
    flagged run always reads before it delegates, so the lock only orders
    two that would start together; a run cancelled mid-read stores nothing
    and the next one reads. With no scope (a caller outside
    `_run_pipeline`), each run reads. (A first version started a task and
    awaited it through `asyncio.shield`; it added an event-loop turn even
    with the read stubbed and broke `test_m9_deadline`'s
    `test_a_completed_response_is_not_a_disconnect`, which counts on a
    stubbed pipeline never yielding. The lock is simpler and leaves no
    orphan task.)
  - `TIME_MESSAGE_TEXT` is `"[The local time is {clock}.{playing}]"`;
    `time_message(instant, playing=None)` puts " <line>" inside the
    brackets after the time. One message, as decided.
  - `run_stream`: a flagged run reads before the first LLM call and passes
    the line to the time message. Agent span: `kronk.playing`,
    `kronk.playing_count`, `kronk.playing_line` (with text recording on),
    and `kronk.playing_ms` on the run that read, `kronk.playing_reused` on
    one that reused.
- **`orchestrator/main.py`**: `_run_pipeline` sets a fresh `PlayingScope`
  beside `origin.said`/`origin.voice` and resets it in the same `finally`.
  Every transport (chat, both shims, OpenAI) goes through it, pinned home
  included.
- **`orchestrator/settings_view.py`**: the time message row's note names
  `{playing}`.
- **`tests/test_m60_playing.py`** (new, 39 tests, `no_network`): criteria 1
  and 2, below.
- **`tool_service/corpus_check.py`**: `READ_COMMANDS` (the corpus
  recorder's and replay's read set) gains `player_queues/get`;
  `tests/test_music_reads.py` holds it equal to `MA_READ_COMMANDS`.
- **`tests/conftest.py`**: an autouse fixture stubs `agents.read_playing`
  to "no line" with no request, unless a test is marked `playing_read`
  (marker registered there). Without it every suite test that runs the
  coordinator or home with no stubbed HTTP client sent the read to the
  network (a lookup of `fake-tools`), and `test_spoken_failures`'
  `test_mirror_refusal_is_spoken_unchanged` saw the read in a stub that
  must record no call. With it, every existing run's time message is the
  time alone, as before M60.
- **`tests/test_m37_time_message.py`**: the pinned `TIME_MESSAGE_TEXT`
  string now holds `{playing}` (one assertion).
- **Docs**: `docs/features/voice-music-control.md` (new section "What is
  playing, as a fact with every request", a blog hook);
  `docs/incidents/INVESTIGATION_2026-12-13_now_playing_wrong.md` (status
  line and a "Fix" section).

## Tests (criteria 1, 2 and 9)

`tests/test_m60_playing.py`:

- Criterion 1, tool_service: the exact line for kitchen (Pandora station,
  MA queue), office (paused album), basement (idle), Sonos (unavailable),
  Upper Shield (`source: disney+`, no `active_queue`, a title); only the
  kitchen and office listed; idle and unavailable never read; MA asked for
  the two listed queues only; nothing playing, and only the TV playing,
  give "Nothing is playing on any speaker." with no MA call; a player with
  no room is "the <name> speaker".
- Criterion 1, orchestrator: the coordinator's and home's time message is
  exactly `[The local time is 9:05 AM EST. <line>]` and the system text is
  unchanged; home with `allow_escalation` (the pinned path) and home routed
  through `_run_pipeline` carry it; music, research, coding, devops,
  assistant and Talkie never read and keep `[The local time is 9:05 AM
  EST.]`; a 503, a connection error, a bad body and a hang past the
  timeout give no line and the warning; `_run_pipeline` coordinator →
  `ask_home` → home reads once (one GET), both time messages carry the
  line, spans: coordinator `built`, count 2, `kronk.playing_ms` int; home
  `kronk.playing_reused`, no `_ms`; a failed read's span says `failed`;
  two requests read twice.
- Criterion 2: the station sentence (playing and paused); today's sentence
  without a station; a library album and a `/radio/` station keep today's
  sentences (the latter even when handed a station); the one-radio-source
  rule over six `sources` shapes (one radio, album, track alone, two
  radios, empty, nameless); `player_queues/get` is a read command; a failed
  station read and a hanging one (`asyncio.sleep(10)` in the mocked
  `ma_read`) give today's sentence, `station_read` `failed`/`timeout`, the
  warning, and the hanging case answers in under `PLAYING_TIMEOUT_S`;
  an album-started queue names no station; `GET /music/playing` and
  `POST /music/now_playing` give the same sentence, label and station for
  the kitchen, with the station read and with it failed; `now_playing` on
  the Shield's TV app never calls MA; `now_playing`'s span records
  `music.station_named` (through a span stand-in: tool_service's sampler
  keeps server-rooted traces only and the test app is not instrumented).

**They fail on the pre-build code.** Checked by `git stash` of the tracked
changes (the new test file is untracked, so it stayed), running
`tests/.venv/bin/python -m pytest tests/test_m60_playing.py`, then `git
stash pop`: **39 failed, 0 passed**. The first try errored at collection
(the module read `ts.MA_QUEUE_SOURCE` at import); the module now carries
the literal so each test fails on its own. Most fail on a missing name
(`playing_line`, `describe_playing`'s third argument, `queue_station_name`,
`MA_STATION_READ_TIMEOUT_S`, the 404 for `/music/playing`); the
time-message tests fail before reaching the message because the flag does
not exist.

**Suite.** `./scripts/run_tests.sh`, final tree: **1 failed, 9500 passed,
3 skipped, 65 xfailed** (240 s). The one failure:

```
FAILED tests/test_m34_work_db.py::test_criterion_2_every_difference_from_the_old_reader_has_a_class
E       AssertionError: {'GONE': ['items[M60].steps[M60-build.md]']}
```

It is this report being untracked: the test's old reader reads the working
tree's `docs/sprint/`, its import reads HEAD. With the report moved out of
the tree the test passes (`1 passed`); committed, the two agree. Every other
test passes.

The first full run (before the conftest fixture, the corpus read set and
the lock) had 5 failures, each fixed above: `test_music_reads`'
`test_the_read_set_is_the_one_the_snapshot_tests_use` (the corpus read set
lacked `player_queues/get`), `test_spoken_failures`'
`test_mirror_refusal_is_spoken_unchanged` (both shims; the stub recorded
the playing read), `test_m9_deadline`'s
`test_a_completed_response_is_not_a_disconnect` (the task's extra loop
turn), and the same `test_m34_work_db` one.

## Live, on dev (once)

Rebuilt with `docker compose --profile dev up -d --build tool_service-dev
orchestrator-dev` at 21:42 UTC; `MUSIC_DRY_RUN=1` in `tool_service-dev`
before the requests. Production containers untouched.

- `GET http://127.0.0.1:8103/music/playing`, five calls: 200 each,
  22.5, 12.1, 10.8, 11.8, 10.9 ms (curl total, host to container). Answer:
  one player, the kitchen, `station: "Groove Armada Radio"`,
  `station_read: named`, line "Playing: Drifting Away by Jens Buchert, on
  Groove Armada Radio, on the Kitchen speaker, from Pandora."
- One `POST /dev/v1/chat/completions`, "What time is it?" (rid `c9080d9d`,
  trace `017e20c1603fd7cdf3cb8e418ddba1c9`, route `direct`): answer "The
  local time is 4:43 PM EST." (no music in it), 1.45 s. Tempo:
  `agent.coordinator` carries `kronk.playing=built`,
  `kronk.playing_count=1`, `kronk.playing_ms=23` and `kronk.playing_line`
  (the line above); tool_service's `GET /music/playing` span 15.2 ms, its
  `music.playing` span (`music.playing_count=1`, `music.stations_named=1`)
  and `music.queue_station` 4.5 ms (`named`, Groove Armada Radio). The
  `llm.*` span's `kronk.input` is cut at 500 characters, so the time
  message itself is not in the trace (incident candidate 5, out of scope);
  `kronk.playing_line` on the agent span is the line that run sent.

Nothing else measured live; criteria 3 to 7's live counts are the test
agent's.

## The station read, by hand (read-only)

From inside `kronk-tool_service-dev-1` (its `MA_URL`,
`http://192.168.1.179:8095`, which is this host; its `MA_TOKEN`, never
printed), one websocket per read, `player_queues/get` and
`player_queues/all`. No player command.

**Time.** Fresh process, three runs: connect + auth 36.4-37.6 ms, the call
0.9-1.1 ms, total 37.4-38.7 ms. Split, one process, six reads in a row:
the first connect 34.6 ms (greeting 0.2, auth 2.6, call 2.0); after it
connect 0.5-1.2 ms, auth 0.9-1.4 ms, call 0.5-1.3 ms, total 2-4 ms.
tool_service is a long-lived process, so the 34 ms is paid once per
process; the 300 ms budget is 8 times the first and about 100 times the
rest.

**What `sources` held** (2026-12-13, about 22:00 UTC):

| queue | state | `sources` | current item |
|---|---|---|---|
| Home Assistant Voice 0ac919 (Kitchen) | playing | one item: `Groove Armada Radio`, `library://radio/302`, media_type `radio`, provider `library` (`radio_source: []`) | `pandora://track/TR:141411309` |
| Satellite1 d8d1bc (Office) | idle | one radio: `Justin Johnson Radio`, `library://radio/252` | a Pandora track |
| Home Assistant Voice 0ab117 (Basement Theater) | idle | one album: `SEA MONSTER`, `ytmusic…://album/…` | a YouTube Music track |
| Sonos Move Derp | idle | one album: `1995`, `ytmusic…://album/…` | a YouTube Music track |
| SHIELD, Upper Shield, XBR-49X800D, both MacBooks | idle | `[]` | none |

A station: one radio item. A library album: the house's queues hold no
library-album start today; the two album starts are YouTube Music albums,
one item with media_type `album`, which the rule never names. A track
played alone: no current queue shows one. Not played to find out (no
command to a player); whatever it holds (expected one `track` item), the
rule names a station only for one `radio` item, and the unit test covers
the track shape.

HA side, read-only (`/api/states` and 7 days of `/api/history`): every
player on MA's queue shows `source: "Music Assistant Queue"`, `app_id:
music_assistant` and an `active_queue` equal to the MA `queue_id`; the
Upper Shield's TV states (`disney+` 14, `youtube` 6, playing or paused)
carry the app as `source` and no `active_queue`.

## The line's size (the model's tokenizer)

`/tokenize` on llama-gemma4-e4b (127.0.0.1:11438,
`gemma-4-E4B-it-qat-UD-Q4_K_XL`), the time message `[The local time is
4:02 PM EST.]` is 13 tokens:

| playing | line tokens | time message | added |
|---|---|---|---|
| nothing ("Nothing is playing on any speaker.") | 7 | 20 | +7 |
| one, a station track (the kitchen sentence) | 20 | 33 | +20 |
| one, a paused album track (the office sentence) | 29 | 43 | +30 |
| three (station, album, paused album) | 86 | 99 | +86 |

Under criterion 5's 35 per playing player; the house's usual one or two
players stay under 60.

## Not settled

- A track played alone: `sources` not observed (above).
- `kronk.playing_ms` p50 over the after runs and `llama.prompt_n` before
  and after are criterion 5's, the test agent's.
- The span attribute is `kronk.playing_count` (the criteria name "the
  count of players listed" without a key).
