# M56 design review

Reviewer: fresh Opus 5.5 session, 2026-12-12. Read: CLAUDE.md, WORKFLOW.md
step 3, `M56-criteria.md` (at 37ed54a), the incident doc, and the code the
criteria name. Live reads, all read-only: HA `/api/template` with
`_PLAYERS_TEMPLATE` (origin `none`), llama.cpp `/props` on :11438, the
incident's Tempo trace, and production orchestrator `origin`/`request`
events for the last five days. Nothing else was changed.

Live player list (2026-12-12): 9 Music Assistant players. Kitchen: Home
Assistant Voice 0ac919. Office: Satellite1 d8d1bc. Basement Theater: Home
Assistant Voice 0ab117. No room: Sonos Move Derp, SHIELD, Upper Shield,
Living Room Sony Bravia, Cameron’s MacBook Pro, Michael’s MacBook Pro. HA
areas: Living Room, Kitchen, Bedroom, Office, Basement Theater. No sync
groups.

## Block the build on these

### B1. The hand-off path has no origin, so the block would describe it wrongly

Scope 1 states the origin's room, and "for a request with no origin, that
it was typed and plays on the default speaker" (criteria :56-58). Pass
criterion 1 tests "the typed case" (:133). Out of scope says that once the
model is told where it was asked, the blueprint's appended clause is
redundant (:79-83).

The hand-off carries no device id, so Kronk is never told where it was
asked. `conversation.process` cannot carry it
(`docs/features/voice-music-control.md:276-278`; the blueprint's
`kronk_text`, `ha/blueprints/mass_assist_kronk.yaml:444-452`, writes the
target into the words for that reason; `docs/features/music-measurement.md:25-31`).
Production events agree. Over the last five days, every play_music
request whose text ends in the hand-off clause logged no `origin` event:
rid `20c85f1e` "Play the song, It's the Same Thing Every Night by Bill
Cosby. in the Kitchen" and rid `90804d06` "Play the song Chocolate Cake for
Breakfast. in the Kitchen". The requests that did carry an origin (rids
`424b35dd`, `aea0ff5c`) came straight from a satellite and went to the
coordinator, not through the blueprint. The incident's voice request
(trace `0503d1fd…`) came through the hand-off, on `/voice/api/chat`.

As written, then, the most common voice play (an unnamed hand-off such as
"… in the Kitchen") gets a block that says it was typed and plays on the
default. The prompt line from Scope 2 says the trailing clause is where it
was heard. The model gets two facts that contradict each other, and the
first one is false.

Consequences the criteria have to state:

- For no origin, the block says nothing about where the request was heard,
  or says it is not known. It never says "typed" or "default". The model
  does not need the default: when it omits `player`, the code picks.
- The appended clause is the only place the room travels on the hand-off.
  It is not redundant, and dropping it would send every unnamed office and
  basement hand-off to the default, the kitchen puck. Strike that sentence
  from Out of scope, or tie it to M11's `rest_command` cutover, which
  carries the device id (`voice-music-control.md:313-315`).
- If the new prompt line tells the model the clause is not a speaker the
  user named, the model leaves `player` out on unnamed hand-offs, and
  M47's `said_target` (`tool_service/main.py:1564`) supplies the room. M47
  becomes load-bearing for every unnamed voice play. "Whether it goes is
  decided on this item's measured omission rate" (:86-87) cannot hold while
  hand-offs carry no device id. Pick one and write it down: (a) the prompt
  says to pass the clause's room as `player` only when the user named no
  speaker (the model decides, the check accepts "Kitchen", M47 stays as a
  backstop), or (b) the prompt says leave it out, and M47 is permanent
  until the cutover. I recommend (a): it keeps today's source `model` on
  those rows, and criterion 3's comparison stays like for like.

### B2. Criterion 5's voice half would play on production

Criterion 5 sends the "Dirt" sentence "through the `kronk-dev` pipeline
(the hand-off path)" (:153-154). The blueprint hands off to
`conversation.ollama_conversation` whatever pipeline the request came in on
(`mass_assist_kronk.yaml:443`, `:492`), and that agent is production Kronk
(`docs/features/voice-regression-corpus.md:227-230`;
`music-measurement.md:29-31`: "Always production: the blueprint hands to
HA's `kronk_agent` even for a run on the dev pipeline"). Production has no
dry run. That run would test the old code, make a real play, and break the
brief's guard rails ("No request to … HA's `kronk` pipeline … Make no
sound").

Replace it with the hand-off's exact text posted to `/dev/voice/api/chat`
with no origin stamp: "Play the album The Day Before by DJ Day on Sonos
Move Dirt. in the Kitchen", 3 tries. This is what `music_stages.py bench`
does for the corpus (`music-measurement.md:179-183`).

### B3. Criteria 3 and 4 cannot be measured with `voice_replay.py`

`voice_replay.py` never executes HA-local rows. A row matching a blueprint
trigger is checked with HA's debug call and not run
(`scripts/voice_replay.py:28-38`). The three rows criterion 3 names as the
ordinary-use blocker ("play journey on the sonos", "play pink floyd on the
sonos move", "play some jazz on the sonos move") are all `expect.tier:
ha_local` with `ha.source: trigger` in `tests/voice_corpus.jsonl`, and so
are most rows naming the Sonos, the "Dirt" rows included. A replay leaves
no `tool.play_music` span from the music agent for them. The before and
after would compare nothing on the rows that matter, and criterion 4's
omission rate would come from a handful of `kronk`-tier rows.

The tool built for this is `scripts/music_stages.py bench`. It posts every
`play_music` corpus row to `/dev/voice/api/chat` as the hand-off would
(appending the origin room when the row names none, with no device id), and
keeps the replay's dry-run gate and player check (`music-measurement.md:179-190`).
Make criteria 3, 4 and 6 read off `m56-pre` and `m56-post` bench runs.
Keep the voice replay too, as the general regression check (CLAUDE.md
"Definition of done" 4). Criterion 4 also needs a definition of "names a
speaker" that leaves out the appended clause, or the hand-off rows count as
omissions under option (b) of B1.

### B4. The `player` description is shared with the home agent

Scope 2 changes `play_music`'s `player` to "a speaker or room from that
list", and the Decisions change the schema in `orchestrator/tools.py`
(:113-115). There is one definition, `TOOL_DEFINITIONS` (`tools.py:293-296`).
The home agent takes the same one, passed through `without_candidates`
(`orchestrator/agents.py:281-287`, `tools.py:799-807`), and the home agent
has `play_music` (`agents.py:323`) with no list. Scope 4 says home's
`play_music` keeps today's behaviour. With one shared description, home's
model would be told to pick from a list it was never given.

The criteria need to say how the two diverge. The least code: the shipped
definition keeps today's "as the user said it" wording, and the music
agent's `tool_defs` swaps in the list wording, the mirror of what
`without_candidates` does for home. Or the reverse. Either way, a unit test
asserts which text each agent gets.

### B5. `_norm` does not strip punctuation; the strict check would refuse "Sonos Move Derp."

Scope 3 relies on `_norm` to absorb case, "the" and "speaker" (:67-69).
`_norm` is `music_resolve.room_key` (`tool_service/main.py:1392-1395`,
`tool_service/music_resolve.py:476-482`). It lowercases, maps `-` and `_`
to spaces, and strips a leading the/my and a trailing
speaker(s)/player(s)/room. It does not remove other punctuation, though its
docstring says it does. Checked:

```
'Sonos Move Derp.'             -> 'sonos move derp.'
'the Sonos Move Derp speaker.' -> 'sonos move derp speaker.'
"Cameron's MacBook Pro"        -> "cameron's macbook pro"   (HA's name has ’)
```

Today rung 3, the substring match, catches "sonos move derp." The strict
check drops rung 3, so a name copied with the sentence's full stop (the
hand-off text puts one right after the speaker: "on Sonos Move Dirt. in
the Kitchen") gets the unknown-speaker answer on ordinary use. Criterion 2
needs a trailing-punctuation case and a curly/straight apostrophe case, and
the strict compare needs a key that drops punctuation. A second key for the
strict check is enough; `room_key` is shared with the M11 parser and is
better left alone.

### B6. The strict check loses M22's "has no speaker" sentence

Scope 3: anything not an exact name or room "is answered with the existing
unknown-speaker text" (:69-70). `resolve_players` also has M22's refusal
for an HA area that holds no player: "The Bedroom has no Music Assistant
speaker. Rooms with a speaker: …" (`tool_service/main.py:1513-1517`).
Bedroom and Living Room are live areas with no player. With the block in
place, "play X in the bedroom" would get "I don't know a speaker or room
called 'Bedroom'", which is the answer M22 removed
(`INVESTIGATION_2026-11-19_basement_aerosmith.md`). The block lists only
rooms holding a player, so the model has nothing better to send.

Define the strict check as rung 1 (exact name), rung 2 (exact room), and
`_no_player_room`'s exact match. Its substring branch goes with rungs 3 and
4. Add "Bedroom" to criterion 2's refused list, expecting the no-speaker
sentence.

## Advice (do not block on these)

### A1. Put the origin line at the end of the prompt, or drop it

Gemma's chat template (llama.cpp :11438, `/props`) writes the system text
first and then every tool declaration in the same turn (`{%- if tools -%}
… <|tool>…<tool|>` after `messages[0]['content']`). Anything that varies in
the system text therefore re-evaluates the tool declarations and the
history after it. Speaker names and rooms change about once a month; the
origin room changes from one request to the next (Kitchen, Office,
Basement, none). M37 moved the time of day out of the system text for this
reason (`orchestrator/agents.py:663-676`). Keep the speaker list in the
system text after `kronk_facts` (`agents.py:843-851`), and put the origin
line, when there is one, in the time message, which is already last
(`agents.py:858`). Criterion 1's "same list in, same bytes out" then holds
for the system text across origins.

Simpler still: drop the origin line. After B1 it is known only on direct
satellite requests, which carry no trailing clause for the model to
confuse, and the code's origin rungs (`main.py` rungs 5-6) already handle
an omitted `player`. The handoff line's "and where the request was heard"
would go with it. Coordinator's call. The endpoint then needs no
`origin_device` parameter.

### A2. Carry the flag on `tools.Turn`

`Turn` exists only for agents with `no_answer`, which today means only the
music agent (`agents.py:836`), and only `play_music` reads it
(`tools.py:532-551`, `TAKES_TURN`). Give it a `speakers_listed` field, set
by `run_stream` when the block is built; `_tool_play_music` sends the flag
whenever it is set. That covers several cases without new plumbing: home's
`play_music` (no Turn, no flag; Scope 4); the pick call of the candidate
round (same Turn, so the flag rides both calls; the player falls back to
`turn.player`, `tools.py:873`); and a music run the coordinator delegates
via `ask_music` (`run_delegated` → `run_stream`, so it gets the block and
the Turn as well). A play the coordinator hands to `ask_home` keeps every
rung, as Scope 4 says. No ContextVar and no new parameter needed.

A refused name is checked before any search (`main.py:1725-1726` resolves
the target first), so a refusal costs no search and never gets as far as
offering candidates.

### A3. Should the Shields, the TV and the laptops be on the list? (question for Drew)

"Every Music Assistant player" puts SHIELD, Upper Shield, Living Room Sony
Bravia and two guest MacBooks in front of the model on every music
request. They can be reached today only by naming them, through the
substring rungs. Once listed, the model can choose them, and the strict
check accepts anything on the list. "Play something in the living room"
now has a listed "Living Room Sony Bravia" sitting beside a Living Room
area that holds no speaker. Drew's 2026-11-28 rule about the Shields binds
agents, not the household, but it shows how much he cares about those
devices. Options: list everything (as written), or leave out the
Shields/TVs and players with no `mass_player_type` (the MacBooks report
`None`) through a short exclude list in config. Excluding by entity id is
a fact in config, not a code rung.

### A4. Groups, and a name equal to a room

No sync groups are live, but the block's form should decide them now.
`_by_area` sends a room to its group only (`main.py:1404-1409`). If a
grouped room's members are listed as plain players, the model can pick a
single member, which plays out of sync. Suggest: mark a group player as
"(group)" and say "a room plays on its group". A player whose name
normalizes to a room's name: rung 1 (name) wins over rung 2
(`main.py:1501`), and the model sees one word with two meanings. Have the
block builder log a warning when this happens, and add a test.

### A5. The hand-off room against a named speaker is the model's call alone

"… on Sonos Move Dirt. in the Kitchen": "Kitchen" is on the list, so the
check plays it, and criterion 5's "never plays in the Kitchen" rests on the
prompt line alone. That is Drew's direction, and the code has no way to
check it without parsing the sentence, so no rung is proposed. One option
that stays within the direction: send a refused name back to the model
for one more round (`continue_turn`, as the candidate round does,
`tools.py:528`) with the refusal text, instead of ending the turn
(`tools.py:963`). A model that sent "Sonos Move Dirt" and is told it is
not on the list can pick "Sonos Move Derp". This costs one LLM round on a
refusal only, shares the music agent's round budget of 2 with the
candidate round (`config/tuning.yaml` `agent_loop.max_rounds.music`), and
needs a decision on which takes precedence. Three tries is a small count
for a model-only gate; report the count either way.

### A6. A missing `player` while the sentence names a listed speaker

The chat half of the incident (the model leaves `player` out about 2 in
29) still lands on the default under Scope 3. tool_service already detects
it (`main.py:1629-1635`, `music.default_but_said_names`), and the incident
doc names it as what would have caught this sooner. Within tenet 5 ("code
checks the choice and fails loud"), the flagged path could answer with a
refusal, or a second round, when the target fell to the default and the
sentence holds a listed name as whole words, instead of playing. That
check picks no speaker itself. Worth deciding on criterion 4's numbers;
it need not be in this build.

### A7. Criterion 6 names the wrong counter

`llama.prompt_n` counts only the tokens evaluated, not those served from
cache (`agents.py` TIMINGS_ATTRS; `music-measurement.md:15-24`). The block's
size is the change in `prompt_n + cache_n` (the input count); its cost is
`prompt_n` and `prompt_ms`. State both. The music agent shares the gemma
server with the coordinator and home, so "most from cache after the first
request" depends on the prefix surviving in a slot between music requests.
Measure it rather than assume it.

### A8. Corpus rows

- The chat sentence ("… on Sonos Move Derp", exact name) said aloud
  matches the blueprint's exact-name rung, so as a voice row it tests the
  blueprint, not M56. Its expectation should come from HA's debug, or it
  should stay a chat-path check (criterion 5) and not enter the voice
  corpus.
- The "Dirt" row needs `origin.area: "Kitchen"` so that the bench appends
  the hand-off clause as the blueprint did; otherwise it posts a sentence
  with no clause, which is not the incident.

### A9. History turns

The music agent gets up to two prior exchanges (`orchestrator/main.py:496-499`,
`sessions.specialist_turns`). A prior reply says "on the Kitchen speaker".
`_norm("Kitchen speaker")` is "kitchen", which is on the list, so "play
another one" carrying the room over works. "Play that on the sonos" now
depends on the model mapping "sonos" to "Sonos Move Derp" from the list;
the bare "sonos" is refused (criterion 2). That is the same bet criterion 3
already gates on. No change needed, but the bench skips `needs-context`
rows, so nothing measures it. One chat-path try on dev would.

## Simpler design, in one paragraph

The block holds the list only (names, rooms, group marker), in the system
text. `GET /music/players` takes no origin. The origin, if kept, is one
line beside the time message. The flag is a `Turn` field. The strict check
is rung 1, rung 2 and `_no_player_room`'s exact match, compared on a
punctuation-free key. The music agent gets its own `player` description,
and home keeps "as said". The before/after runs on `music_stages.py bench`
plus the voice replay. The voice "Dirt" check posts the hand-off text to
`/dev/voice/api/chat`. The blueprint clause and M47 stay until the
`rest_command` cutover carries the device id.

## Summary

| # | Finding | Block? |
|---|---|---|
| B1 | Hand-off has no origin; "typed/default" is false for it; the appended clause and M47 cannot go | block |
| B2 | Criterion 5 voice via `kronk-dev` reaches production Kronk and plays | block |
| B3 | `voice_replay.py` does not execute the Sonos rows; use `music_stages.py bench` | block |
| B4 | `player` description shared with the home agent | block |
| B5 | `_norm` keeps punctuation; "Sonos Move Derp." refused | block |
| B6 | Strict check loses M22's no-speaker room sentence | block |
| A1 | Origin line in the time message, or dropped (cache) | advice |
| A2 | Flag on `tools.Turn` | advice |
| A3 | Shields/TV/laptops on the list: question for Drew | advice |
| A4 | Groups; a name equal to a room | advice |
| A5 | Refusal back to the model for one round | advice |
| A6 | Missing player with a listed name in the sentence | advice |
| A7 | Criterion 6 counter | advice |
| A8 | Corpus row shapes | advice |
| A9 | History turns unmeasured | advice |
