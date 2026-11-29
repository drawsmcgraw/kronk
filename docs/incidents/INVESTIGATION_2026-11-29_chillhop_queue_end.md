# Investigation 2026-11-29: "chill hop" played two tracks and stopped

## Symptom

Kitchen puck, 08:16:30 EST (13:16:30 UTC). Heard: "Search YouTube Music
for some chill hop." Reply: "Now playing Tosca, for chill hop, on the
Kitchen speaker." Music started, then stopped about ten minutes later with
nothing said. Drew: "kronk responded well. But then it abruptly stopped."

## Timeline (UTC)

- 13:15:50 "Search YouTube music for some lo-fi chill hop and start a radio
  station based on that." Kronk tier, rule `default`. Reply "Now playing
  Soulfood, for lo fi chill hop". MA log: "Fetching tracks to play for
  artist Soulfood (selection: prefer_library, order: shuffled_tracks)".
- 13:16:18 "Skip." (HA local).
- 13:16:30 "Search YouTube Music for some chill hop." Kronk tier, rule
  `default`, reply "Now playing Tosca, for chill hop".
- 13:16:38 MA: "Fetching tracks to play for artist Tosca (selection:
  prefer_library, order: shuffled_tracks)".
- 13:16:39 `media_player.home_assistant_voice_0ac919_pe_01` playing "Rolf
  Royce" (339 s); 13:22:20 "Orosco" (242 s).
- 13:25:47 MA "Finished Queue Flow stream"; 13:26:22 the player idle;
  13:26:28 MA "End of queue reached for Home Assistant Voice 0ac919,
  marking it as ended".

## What happened

The request went down Kronk's genre path (`tool_service/main.py`
`_genre_plan`, `_play_genre`). It ranked the household's taste-profile
artists tagged with the genre and played the top one, Tosca, as a plain
artist play: the artist's own library tracks, shuffled, with no radio
(`tool_service/taste.py:963`, `ARTIST_RADIO` off by default since
2026-10-21, because artist radio took 11.3 s to start against 1.0 s plain).

Tosca has three tracks in the MA library (two titles, "Rolf Royce" twice).
The queue held two items, about ten minutes. When it ran out, MA ended the
queue: the kitchen queue has Don't Stop The Music off
(`player_queues/all`: `dont_stop_the_music_enabled` false, `radio_source`
empty). Nothing in Kronk checks how many tracks an artist pick has.

Kronk's reply was true: Tosca did start, and the verify saw it. The stop
was the end of a two-track queue.

## Hypotheses

- The llama.cpp swap at 11:46 UTC (M45): no. The model's part ended at the
  reply; the play, the queue and its end are MA's. The genre path and
  `ARTIST_RADIO` predate it (2026-10-21).
- A skip or stop command: no. No voice run or service call between 13:16:30
  and 13:26; MA logged "End of queue reached".

## Also seen

- Both requests said "search YouTube Music"; neither went to YouTube
  Music. The genre path prefers local taste artists over provider
  playlists, whatever provider was named.
- The first request asked to "start a radio station" and got an artist's
  library tracks.

## Why it played the wrong kind of music (both requests)

Drew, after the first write-up: "search YouTube music for some lofi
chillhop … played soulfood. Not bad. Not exactly what I was looking for."
The model sent the right words both times (`lo-fi chill hop`, `chill
hop`). Production `tool_service` log:

    genre request 'lo-fi chill hop' -> terms ['deep house', 'downtempo', 'lo fi chill hop'] rule None: 113 picks, first [Pick(artist 'Soulfood' 1.30), …, Pick(artist 'Tosca' 1.30)]
    genre request 'chill hop' -> terms ['deep house', 'downtempo', 'chill hop'] rule None: 112 picks, first [Pick(artist 'Tosca' 1.30), …]

Four faults, each enough to keep YouTube Music's chillhop playlists out:

1. **"chill" inside "chill hop" takes the household's meaning of chill.**
   `music_taste.yaml` maps `chill: [deep house, downtempo]`, and
   `taste.genre_terms` (`tool_service/taste.py:907-909`) adds a mapped
   word's meaning whenever the word appears in the phrase. Chill hop
   (lo-fi hip hop beats) became downtempo, and the library's downtempo
   artists matched: Soulfood (electronica, ambient, downtempo, chillout),
   Tosca, Kruder & Dorfmeister, Massive Attack & Mad Professor.
2. **The playlist name filter doesn't fold spellings.** A search result
   counts only when its name carries a term (`taste.py:1019`). YouTube
   Music's top results (MA search, read only, 2026-11-29) are spelled
   "Lofi Chillhop", "Lo-fi Chillhop", "Lofi/Chillhop", "Lofi / Chill Hop".
   Run through the production functions: for `lo fi chill hop` 0 of 8 pass;
   for `chill hop` 3 of 8. "lofi"/"lo fi" and "chillhop"/"chill hop" are not
   the same tokens to it. Chillhop Music's own playlists ("Chillhop Beat
   Tapes", "Chillhop Radio …") fail on the joined word.
3. **A library artist always outranks a playlist.** Local artist picks
   score their profile score, about 1.3 here; a found playlist scores
   `PLAYLIST_BASE` 0.25, a station 0.28 (`taste.py:999-1000`). Even a
   playlist that passes the filter can only be tried after every matching
   library artist fails.
4. **"Search YouTube Music" is dropped.** `play_music` has no provider
   argument (`MusicRequest`, `tool_service/main.py:1317`), and the genre
   path does not read the sentence (`said`) for one.

Then the stop above: the top pick, a library artist, was two tracks long.

## Fix options (not done; Drew's call)

1. **A work item: genre requests play what was asked.** (a) A phrase that
   is itself a genre ("chill hop", "lo-fi") is not expanded by a mapped
   word inside it; (b) the name filter folds hyphens, spaces and joined
   words ("lo-fi" = "lofi" = "lo fi", "chillhop" = "chill hop"); (c) a
   provider named in the sentence ("YouTube Music", "Pandora") is passed
   through and its playlists and stations rank first; (d) when no library
   artist carries the phrase itself (only an expansion), a provider
   playlist whose name carries the phrase outranks them; (e) an artist
   pick with only a few library tracks plays as artist radio or drops.
   Corpus rows for both sentences.
2. **MA "Don't stop the music" on the puck queues** (MA UI, per player, no
   restart; Drew's). A safety net for any short queue; with 1 in place a
   chill hop request plays a playlist of dozens of tracks and would not
   have stopped.

When the fix lands, its commit adds "Search YouTube Music for some chill
hop." and "Search YouTube music for some lo-fi chill hop and start a radio
station based on that." to `tests/voice_corpus.jsonl`.

## Status

- 2026-11-29 13:50 UTC, Drew's word (decision #137): MA Don't Stop The Music
  turned on for the three puck queues (`up20f83b0ac919` kitchen,
  `up20f83b0ab117`, `up14c19fd8d1bc` satellite 1) through
  `player_queues/dont_stop_the_music`; every other queue left off. No restart.
- A fifth fault found while writing the item: `taste.term_matches`
  (`taste.py:894-897`) accepts a tag that is a subset of the phrase, so
  "anime pop" matched every "pop" artist (Sublime, 2026-11-08, stopped).
- The genre-path fixes are work item M46 (`docs/sprint/M46-criteria.md`).
- 2026-11-29, M46 built (`docs/sprint/M46-build.md`), not yet promoted:
  "chill hop" and "lo fi chill hop" no longer take chill's meaning; one
  folded match for tags, stations and result names (all 10 YouTube Music
  names for each phrase pass); a broader tag no longer matches ("anime
  pop" → Anime Pop Radio); a named service leads; an artist with a
  household station seeded on it (Tosca) plays that station. Fault 4's
  ranking change was dropped by ruling 4a. Corpus rows added for both
  sentences and "play some anime pop".

## What would have caught it sooner

A bench row whose expected outcome includes the queue length, or a check
that a genre pick's queue holds more than a few tracks.
