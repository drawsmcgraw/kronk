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

## Fix options (not done; Drew's call)

1. MA "Don't stop the music" on the puck queues (MA UI, per player; no
   restart). MA fills an ended queue with similar tracks. Changes MA
   settings, so Drew's.
2. Kronk: an artist pick with fewer than N library tracks plays as artist
   radio, or drops below the next pick. Code change, a work item.
3. Kronk: a named provider ("YouTube Music") ranks that provider's
   playlists and radio above local artists. Code change, a work item.

When the fix lands, its commit adds "Search YouTube Music for some chill
hop." to `tests/voice_corpus.jsonl`.

## What would have caught it sooner

A bench row whose expected outcome includes the queue length, or a check
that a genre pick's queue holds more than a few tracks.
