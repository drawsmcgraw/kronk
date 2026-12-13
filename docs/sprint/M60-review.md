# M60 design review

Reviewer: Opus 5.5, fresh session, 2026-12-13. Read: `CLAUDE.md`,
`docs/sprint/WORKFLOW.md` (steps, tiers, "Measure once"),
`docs/sprint/M60-criteria.md` (4ad728c), the incident
(`docs/incidents/INVESTIGATION_2026-12-13_now_playing_wrong.md`),
`orchestrator/agents.py`, `orchestrator/main.py` (pipeline, shims),
`tool_service/main.py` (players, `describe_playing`, `now_playing`,
`control_music`, the MA client), `litellm/hooks.py`,
`scripts/pipeline_bench.sh`, M56's criteria and review, matters #129 and
#131.

Live reads, read-only, from this host's loopback:

- Music Assistant websocket (`ws://127.0.0.1:8095/ws`, the token taken from
  `tool_service-dev`'s environment into a process variable, never printed):
  `player_queues/all`, `players/all`, `player_queues/get`. No player command.
  Side effect: each connection writes one INFO line to MA's log
  ("WebSocket client authenticated as drew"); about 14 lines from this
  review. Nothing else changed.
- Home Assistant: `POST /api/template` (M56's `_PLAYERS_TEMPLATE`, no
  origin), `GET /api/states`, `GET /api/states/<kitchen puck>`, and
  `/api/history` for the three TV/Shield Music Assistant entities (state
  counts and `source` values only; no titles read out).
- `GET http://127.0.0.1:8103/music/players` on `tool_service-dev` (read).

No chat route, dev or production, was called. No suite, bench or replay
was run.

## The two questions the design rests on

### Q1. Where Music Assistant records the station: `queue.sources`

It is readable. The kitchen puck (`up20f83b0ac919`) was playing a Pandora
station track at the time of reading. Its MA queue:

| field | value |
|---|---|
| `state` | `playing` |
| `radio_source` | `[]` (empty; this is not where it is) |
| `current_item.name` | `Ulrich Schnauss - Monday - Paracetamol (2019 remaster)` |
| `current_item.media_item.uri` | `pandora://track/TR:30525021` |
| `current_item.streamdetails.stream_title`, `stream_metadata` | `null` |
| **`sources`** | `[{name: "Groove Armada Radio", uri: "library://radio/302", media_type: "radio", provider: "library"}]` |
| `dont_stop_the_music_enabled` | `true` |

`sources` is the item the queue was started from. The other queues show
what it means for other starts:

| queue | state | `sources` | current item |
|---|---|---|---|
| Satellite1 d8d1bc (Office) | idle | `Justin Johnson Radio`, `library://radio/252`, radio | a Pandora track |
| Home Assistant Voice 0ab117 (Basement Theater) | idle | `SEA MONSTER`, `ytmusic…://album/…`, **album** | "Philanthrope - Ximiano", album *Chillhop Essentials Winter 2026* |
| Sonos Move Derp | idle (HA: `off`) | `1995`, `ytmusic…://album/…`, album | a track from that album |

The 0ab117 row matters: the queue was started from the album *SEA MONSTER*,
and "don't stop the music" has since filled it with tracks from elsewhere.
`sources` records the start, not what plays now. So the rule is: **a
station is named only when `sources` is exactly one item with
`media_type == "radio"`**. Never name an album source as what is playing.
A track played alone was not on any queue at the time; the build reads one
(it should show `sources: [<track>]`, which the rule leaves alone).

The HA side links to it with no guessing: the kitchen entity's
`active_queue` attribute is `up20f83b0ac919`, which is the MA `queue_id`.
It is also the template's `device_key`. Use `active_queue`. A player in a
sync group plays its group's queue, and `device_key` would read the
player's own idle queue.

`player_queues/get` and `player_queues/all` are not in `MA_READ_COMMANDS`
(`tool_service/main.py:3014-3018`). `ma_read` refuses anything outside it.
The build adds `player_queues/get`. That call is read-only: it returns one
queue (11.9 KB), where `/all` returns 34 KB.

The station half of the criteria stands.

### Q2. Cost of one read

Ten reads each, from a single long-lived host process (as tool_service
would make them), 2026-12-13 ~21:15 UTC:

| read | median | min | max |
|---|---|---|---|
| HA `POST /api/template`, M56's players template | 1.5 ms | 1.4 | 19.1 |
| HA `GET /api/states` (132 entities, 60 KB) | 2.1 ms | 1.1 | 3.0 |
| MA connect + auth + `player_queues/all` | 3.6 ms | 3.0 | 14.3 |
| `tool_service-dev` `GET /music/players` (host → container → HA) | 9.3 ms | 7.8 | 12.1 |

A fresh process's first MA connect took 16 ms. Then auth took 2 ms and
`player_queues/get` took 1 ms.

Expected `GET /music/playing`: the template (gives every player's state),
one `/api/states/<e>` per playing player, and one MA `player_queues/get`
per playing player. That is about 10–25 ms behind the orchestrator's hop.
That is under criterion 5's 50 ms budget, and 1 s is about 40 times that.
The orchestrator's 1 s timeout is sound. The tool_service side is not
(B2).

## Block the build on these

### B1. The TV plays through Music Assistant's entity; the line would put it in every prompt and offer it to "pause the music"

Scope 1 lists "every Music Assistant player that is playing, paused or
buffering" (criteria:53-59). `media_player.upper_shield_2` is a Music
Assistant entity (template `integration_entities('music_assistant')`,
`tool_service/main.py:1297`). HA history for the week to 2026-12-13 gives
it 86 `playing` and 32 `paused` states. Their `source` values were
`youtube` (48), `disney+` (39) and `Crunchyroll` (31). Not one had a
Music Assistant content id. 31 carried a `media_title`. As written, while
the TV is on, every coordinator and home request would carry "Playing:
<show> on the Upper Shield speaker". With no title it would carry
"Something is playing on the Upper Shield speaker, but the speaker didn't
say what." (`describe_playing`, `tool_service/main.py:3342-3343`). Three
harms:

1. "What's playing?" can be answered with a TV show.
2. "Pause the music" (criterion 4's own case) with only the TV playing:
   home holds `control_music`, and the line names one playing player, the
   Upper Shield. Today, with no player named, control resolves to the
   origin or default speaker and never reaches the TV. The line opens a new
   path for a command to the Shield.
3. Household viewing text goes into every coordinator prompt and every
   `llm.*` span's `kronk.input`.

The fact to filter on is already in the state. A Music Assistant queue
playing shows `app_id: music_assistant`, `source: "Music Assistant
Queue"` and an `active_queue` (kitchen, read today). The TV shows the
app's name as `source`. Decide: list a player only when its source is
Music Assistant's queue. That is a fact read, not a guessing rung
(tenet 5). The other choice is a config exclude list, as M56 review A3
offered. Add a unit case (a TV with `source: disney+`, left out) and a
criterion 4 case ("pause the music" with only a non-MA source playing: no
control on that player).

### B2. A slow MA read drops the whole line, not just the station

Scope 3 says "a failed or slow read falls back to today's description"
(criteria:70-71). The decisions set the orchestrator's read at "1 s or
less" (criteria:97). The MA client's connect timeout is 5 s
(`open_timeout=5`, `tool_service/main.py:3031`), and its auth wait is 20 s
(`read_timeout = 20`, `:3042`). If MA hangs (MA restarts, a long provider
reload), `GET /music/playing` waits past 1 s. The orchestrator then times
out and drops the entire line, track names included. That is the
`kronk.playing=failed` case, not the "station falls back" case the scope
describes. Decide: an inner budget for the station read well under the
outer one (for example 300 ms for connect, auth and the call together,
measured 4–20 ms). On expiry: the description without the station, a
warning, and the span attribute. State the two numbers and why they nest.
Add a unit case: the MA read hangs, and the line still comes back in time
without the station.

### B3. The line's player label is undecided, and criterion 2 cannot be checked as written

Scope 1 says "in the same words `now_playing` uses" (criteria:57-58).
Criterion 2 says `GET /music/playing` and `POST /music/now_playing` "give
the same sentence for the same state" (criteria:124-126). `now_playing`'s
label comes from resolving the user's words (`resolve_players`). It reads
"the Kitchen speaker" when a room matched and "the <name> speaker" when a
name matched (`_label`, `tool_service/main.py:1436-1439`). `/music/playing`
has no spoken words. The same state can therefore give two sentences, and
the criterion has no defined answer.

The label also decides whether the fix works on the incident. The kitchen
puck's name is "Home Assistant Voice 0ac919", in area Kitchen (template
read today). The coordinator does not get M56's speaker block, which is
music-agent only (`orchestrator/agents.py:937`). A line that names the
player ("…on the Home Assistant Voice 0ac919 speaker") gives a 4B model no
link to "the kitchen speaker", and it can fall back to the history again.

Decide: the line's label per player is `_label([p], p["area"])`: "the
Kitchen speaker", or "the Sonos Move Derp speaker" for a player with no
room. Restate criterion 2 as "the same sentence for the same state and the
same label". That way `describe_playing` takes the label (and the station)
as parameters and stays a pure function the unit test can call both ways.
Two players in one room would get the same label. None today (every room
holds one player), so record that as a stated limit.

### B4. Criterion 3's "before" may not reproduce the incident, and when it runs is unplaced

1. **History.** Criterion 3 replays rows 1329-1332 (four messages) through
   `/dev/v1/chat/completions` (criteria:129-131). The incident's request
   was `/message`. Its history was `sessions.window("webui")`, 40 messages
   (rows 1293-1332; incident:55-57, `orchestrator/sessions.py:89-97`), and
   its system text carried the webui's local context
   (`include_local_context=True`, `orchestrator/main.py:814`). The shim
   drops none of the four rows (`_shim_context`, `main.py:911-927`), but
   four rows are not the prompt that failed. With only four turns, the
   stale "Now playing … Nujabes" sentence is the most recent music fact by
   far, and the echo rate could be higher or lower than in the incident.
   Nobody knows yet. Make the before set a gate: **if the pre-build code
   echoes history in 0 of 10, the harness does not reproduce the failure,
   and the after count proves nothing.** The test agent then reports and
   stops, and the coordinator decides whether to replay the full 40-row
   window (more household text in scratch; rows 1293-1328 are not in the
   incident doc, so that needs the coordinator's word).
2. **When "before" runs.** "Ten times at the pre-build commit"
   (criteria:131) means dev running pre-build code. Dev builds from the
   shared working tree. After the build commits, the test agent would have
   to check out an old commit in the tree the agents share. Run the before
   set now, while dev is at pre-build code (dev was rebuilt about 21 min
   before this review). It is a test-agent step that comes before the
   build, or the first job of the test agent with dev rebuilt from a
   separate `git worktree` of the parent commit. Name which one.
3. **Grading.** "Names a song the kitchen is not playing" needs a
   mechanical reading. Read HA's `media_title` and `media_artist` just
   before and just after each try (a track can change during a 3 s
   answer). A fail is an answer that contains a title or artist from the
   replayed history ("sea of cloud", "Nujabes") or a title that matches
   neither reading. If the kitchen is idle during a try, the pass is that
   the answer names no track. The 10 tries are sound for a rate: 2 of 7 in
   the wild suggests roughly 3 echoes in 10 before. 0 of 10 after puts the
   rate under about 26% at 95%. That is weak but proportionate; say so in
   the criterion.

### B5. Voice changes need the voice corpus and a live replay (CLAUDE.md "Definition of done" 4)

The line goes into the coordinator's and home's runs on
`/voice/api/chat`. Every coordinator and home voice request changes. The
criteria call it tier 3 (criteria:19-20), which covers voice. Criterion 4
asks for one question each on the two shims (criteria:141-142).
CLAUDE.md requires a voice change to run `voice_replay.py` before and
after, and to ask Drew for a real "Okay Nabu" test on anything
user-facing (CLAUDE.md:170-176). Add `voice_replay.py --label m60-pre` and
`--label m60-post` (dry run). Pass: no row regresses against the pre run.
Add a line that the coordinator asks Drew for one "Okay Nabu, what's
playing in the kitchen?" at promotion.

## Advice (do not block on these)

### A1. Placement in the time message: sound

- **History present** (the incident's case): the time message is its own
  system message after the history (`orchestrator/agents.py:946-949`). The
  hook merges only messages of the same role next to each other
  (`litellm/hooks.py:40-46`), and history ends on an assistant turn, so it
  stays separate. The history prefix keeps its cache. The line costs only
  its own tokens, and it sits right before the question.
- **No history** (most voice requests, every pipeline bench request): the
  hook folds it into the system text before the template's tool block
  (leftover #129). The minute already changes that text, so the cache
  already misses every minute (#131). The line adds its tokens to a
  re-evaluation that happens anyway. Two no-history requests in the same
  minute now also miss when the track changed between them, which happens
  every few minutes. That is negligible.
- If Drew later decides #131 by moving the time message, the line moves
  with it. That is a reason to keep it inside the one message, as decided,
  and not to give it a message of its own.

### A2. Read once per request, not once per agent run

A coordinator request that delegates to `ask_home` runs `run_stream`
twice: the coordinator's run, then home delegated
(`run_delegated`, `orchestrator/agents.py:1326-1340`). As written, each run
reads, so "pause the music" pays two reads, and two prompts in one request
can describe the house differently if a track changes between them. Read
once in the request, at the first flagged run, and keep the result in a
request-scoped ContextVar (the pattern `origin` already uses). Later
flagged runs in the same request reuse it. That is not a cache across
requests, so the "no cache" decision holds. It also halves the MA log
noise (A6).

### A3. M56's read: share the source, not the answer

M56's `GET /music/players` returns names, rooms and group flags, with no
state, and is sorted for byte stability (`speaker_list`,
`tool_service/main.py:1773-1791`). It cannot carry M60's facts, and adding
state to it would break the byte-stable block the music agent's prompt
cache depends on. M60's `/music/playing` should call the same
`_fetch_players` (the same template, which already returns `state` per
player), so names, rooms and the player set are identical. The two cannot
disagree in one prompt: the speaker block goes to the music agent only, and
the playing line goes to the coordinator and home only. Across the
`ask_music` hop in one request, both come from the same template a few
seconds apart. One real disagreement is outside Kronk: HA and MA can report
different states (Sonos Move: HA `off`, MA `idle`; the MacBooks: HA
`unavailable`, MA `idle`). Use HA's state for listing, as `now_playing`
does, and use MA only for the station.

### A4. Criterion 5 measures the wrong thing for its own thresholds

- The bench clears history before every repetition
  (`scripts/pipeline_bench.sh:19-21`). Every request it makes is the
  no-history, merged-system-text path (A1). It never measures the
  history-present path where the incident happened.
- 3 repetitions × 8 prompts, with medians of end-to-end time in seconds,
  on llama servers shared with production traffic: that cannot resolve a
  50 ms change. A pass or a fail on "under 50 ms median added" would be
  noise.
- What answers tenet 12 directly: the duration of the read, from its own
  span (add a `music.playing` child span or a `kronk.playing_ms`
  attribute), over every bench request and the criterion 3 runs. Use p50
  and max. Then the line's token count per playing player, from the
  tokenizer, for one and for three players. Then `llama.prompt_n` and
  `llama.prompt_ms` before and after on a no-history request (the path
  that re-evaluates). The thresholds should be per playing player (about
  25–35 tokens). Nine players playing would pass 150 tokens, and that is a
  fact, not a fault. Keep the bench pre and post, since CLAUDE.md DoD 3
  requires it for a pipeline change, but read it for regressions, not for
  the 50 ms budget.
- It clears dev's chat history only (`KRONK_BASE`). Right.

### A5. Paused players

HA keeps a paused MA player `paused` until MA idles it. The kitchen paused
on 12-12 22:18 and resumed 2 h later (incident:41-43). A paused player
listed hours later as "Paused: … on the Kitchen speaker" is a true fact.
It still puts an old title in front of the model, in the shape the
incident echoed, so a "what's playing?" can answer it as playing.
Criterion 3's grading treats an answer that drops "paused" as wrong. Leave
it listed (it helps "resume"), and add a unit case for the paused line.

### A6. MA log noise and auth per read

`ma_command` opens a websocket and authenticates on every call
(`tool_service/main.py:3028-3043`). MA logs one INFO line per
authentication. With the read on every coordinator and home request while
something plays, MA's log gains a line per request. Skip the MA call when
no listed player is playing or paused from an MA queue (no station can
apply), and take A2. A persistent connection is not worth the complexity
at this scale (tenet 4).

### A7. Groups

Today every MA player is `type: player` (template read). With a sync group,
the group and its members would all read `playing`, and the line would
repeat one track three times. Out of scope until a group exists. Record it
as a stated limit beside B3's two-players-one-room note.

### A8. Small points

- Criterion 1's "the coordinator's and home's runs carry it; the music
  agent's and Talkie's do not": add the research, coding and devops agents
  (no flag). Add home routed directly as a pinned specialist
  (`orchestrator/main.py:505-510`), which also runs `run_stream`.
- The station sentence ends "on <player>, from <service>". For
  `library://radio/302` the provider is hidden. Take the service from the
  current track's scheme (`pandora`), as `describe_playing` already does
  (`tool_service/main.py:3339-3341`), and not from the station's URI.
- `kronk.playing` values (built | failed | none playing): a value with a
  space is awkward in TraceQL. Use `none`.

## Simpler design

The design is already close to the smallest. Two changes make it smaller
and cheaper:

1. Do the read once per request (A2).
2. Do it in two steps: HA first (the template, then `/api/states` per
   listed player), and MA only for players whose `active_queue` is set and
   whose state is playing or paused.

When nothing plays, the cost is one template render, about 10 ms with the
hop, and there is no MA call. `describe_playing(state, label, station=None)`
stays pure. A small async helper (`queue_station(queue_id)`, inner budget
per B2) gives `station`. `now_playing` and `/music/playing` both call the
helper and then the function. The fact line and the tool then share the
code, not just the format.

## Summary

| id | finding | block |
|---|---|---|
| B1 | The Upper Shield's MA entity reports TV playback (118 playing/paused states in a week, sources youtube, disney+, Crunchyroll). The line would carry it and offer it to "pause the music". List only MA-queue sources. | yes |
| B2 | MA client timeouts (5 s / 20 s) are longer than the 1 s outer read, so a slow MA drops the whole line. Give the station read an inner budget. | yes |
| B3 | Line label undefined; criterion 2 uncheckable; a name-only label would not link "kitchen" to the puck. Use `_label([p], area)`. | yes |
| B4 | The 4-row shim replay may not reproduce the 40-row incident. Gate on before ≥ 1 of 10. Place the before run while dev is pre-build. Grade mechanically. | yes |
| B5 | Voice replay pre and post, and an "Okay Nabu" ask, are missing (CLAUDE.md DoD 4). | yes |
| Q1 | Station is in `player_queues/get` → `sources` (one radio item). `radio_source` is empty. Album sources do not mean the album is playing. Link through HA's `active_queue`. Add the command to `MA_READ_COMMANDS`. | — |
| Q2 | Reads: HA template 1.5 ms, HA states 2.1 ms, MA queues 3.6 ms, dev `/music/players` 9.3 ms (medians of 10). | — |
| A1–A8 | Placement sound; read once per request; share M56's source not its answer; criterion 5 re-aimed at the read span and the token count; paused, MA log, groups, small points. | no |
