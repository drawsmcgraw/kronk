# M43 fix round 2: F7

Orders: `docs/sprint/M43-criteria.md`, "Rulings on the narrow retest"
(F7 only). Finding: `docs/sprint/M43-e2e2.md`, F7. Commit `31e8b38`.

## F7: the combine read a bare artist as "X by X"

**What changed**
- `tool_service/music_resolve.py` `normalize(..., combine_artist=True)`:
  the separate artist is appended as " by <artist>" only when the folded
  artist is not already in the folded query as whole words
  (`f" {fold(artist)} " not in f" {fold(text)} "`). When it is, the
  query is left as it came and the artist is kept apart, so `Query` is
  what it was before fix 1 (text and name the query, artist the artist)
  and the artist only re-ranks. The existing case (query already ends in
  "by <artist>") is unchanged: it is split from the text, as fix 1 did.
- Whole words, not a plain substring: artist "Eels" with a query
  "Steels" still combines. The ruling says "in the folded query"; the word
  boundary is my reading of it.
- `/music/voice` is untouched (it never combines).

**Tests** (`tests/test_m43_music_agent.py`)
- `test_a_bare_artist_passed_as_query_and_artist_plays_the_artist`
  [Pink Floyd, Portishead]: `{"query": band, "artist": band}`, no
  `media_type`, with an artist and an album by the band in the search
  (e2e2's "Pink Floyd at Pompeii - MCMLXXII" and the self-titled
  "Portishead"): the artist plays and only the bare name is searched.
- `test_a_station_named_for_its_artist_scores_as_before_fix_1`: "Justin
  Johnson Radio" + "Justin Johnson", radio, scores the station the same as
  `normalize` without the combine, and at or above `play_min_score`.
- `test_a_station_named_for_its_artist_plays`: the same through `/music`
  with no exact station name: search and score, `library://radio/252`
  plays.
- `test_the_live_pin_holds_for_the_station_named_for_its_artist`: the
  pinned `eval-we-play-justin-johnson-radio-on-pandora` row, sent as home
  sent it in e2e2 (artist apart, no `said`), gives the pin's status, answer
  and Music Assistant reads.
- `test_normalize_skips_the_combine_when_the_query_names_the_artist`
  (6 cases): Pink Floyd/Pink Floyd, Justin Johnson Radio/Justin Johnson,
  The Beatles/Beatles, Portishead Radio/portishead skip; Destiny
  Waving/Ulrich Schnauss and Steels/Eels combine.
- Unchanged and passing: `test_a_separate_artist_searches_title_by_artist_on_music`
  (Destiny Waving still combines), `test_normalize_combines_as_if_the_artist_was_said`
  (5 cases), `test_the_voice_route_reads_the_artist_as_before`, and the 22
  rows of `test_the_live_pin_holds_with_the_artist_passed_apart`.

With fix 1's `normalize` put back (the test file at this commit), 9 of the
new tests fail: both bare-artist cases, both station tests, the live-pin
station test, and the 4 skip cases of the normalize test. With the fix,
41 of 41 selected F2/F7 tests pass.

Suite, last line:

```
===== 8901 passed, 3 skipped, 62 xfailed, 6 warnings in 232.51s (0:03:52) ======
```

## Dev tries

`docker compose --profile dev up -d --build tool_service-dev orchestrator-dev`:
both images built. Only `tool_service-dev` was recreated, because
`orchestrator-dev`'s image hadn't changed. The fix is in tool_service only.
`/dev/api/status` → `tool_service: {'status': 'ok', 'music_dry_run': True}`.
Each request went through `music_stages.gate` (dry run on, no satellite
busy, nothing playing in Music Assistant, no production pipeline span in
300 s) and the gate was open every time.

### On `/dev/voice/api/chat`, one try each

**"Play Pink Floyd. in the Kitchen"** (route `music/music`)
```
tool.play_music {"kronk.args_keys": ["player", "query"], "kronk.input": "{\"player\": \"Kitchen\", \"query\": \"Pink Floyd\"}"}
INFO:tool_service:music request query='Pink Floyd' artist=None media_type=None player='Kitchen' shuffle=False -> ['media_player.home_assistant_voice_0ac919_pe_01']
INFO:tool_service:music resolve 'Pink Floyd' [None] stage 1, 29 candidates -> artist 'Pink Floyd' by None library://artist/81 (1.05)
INFO:tool_service:music dry run: play on ['media_player.home_assistant_voice_0ac919_pe_01']: Dry run: would play the artist Pink Floyd on the Kitchen speaker. Nothing was sent to the speaker.
```

**"Play Portishead. in the Kitchen"** (route `music/music`)
```
tool.play_music {"kronk.args_keys": ["media_type", "player", "query"], "kronk.input": "{\"media_type\": \"artist\", \"player\": \"the Kitchen\", \"query\": \"Portishead\"}"}
INFO:tool_service:music request query='Portishead' artist=None media_type='artist' player='the Kitchen' shuffle=False -> ['media_player.home_assistant_voice_0ac919_pe_01']
INFO:tool_service:music resolve 'Portishead' [artist] stage 1, 7 candidates -> artist 'Portishead' by None library://artist/1251 (1.05)
INFO:tool_service:music dry run: play on ['media_player.home_assistant_voice_0ac919_pe_01']: Dry run: would play the artist Portishead on the Kitchen speaker. Nothing was sent to the speaker.
```

**"We play Justin Johnson Radio on Pandora. in the Basement Theater"**
(route `direct/default`, coordinator → `ask_music`)
```
tool.ask_music {"kronk.args_keys": ["query"], "kronk.input": "{\"query\": \"play Justin Johnson Radio on Pandora in the Basement Theater\"}"}
tool.play_music {"kronk.args_keys": ["media_type", "player", "query"], "kronk.input": "{\"media_type\": \"radio\", \"player\": \"Basement Theater\", \"query\": \"Justin Johnson Radio on Pandora\"}"}
INFO:tool_service:music request query='Justin Johnson Radio on Pandora' artist=None media_type='radio' player='Basement Theater' shuffle=False -> ['media_player.home_assistant_voice_0ab117']
INFO:tool_service:music dry run: play on ['media_player.home_assistant_voice_0ab117']: Dry run: would play the Pandora station Justin Johnson Radio on the Basement Theater speaker. Nothing was sent to the speaker.
```
There's no resolve line: the exact station name was found by name, so
nothing was scored.

**"Play the album Destiny Waving by Ulrich Schnauss. in the Kitchen"**
(route `music/music`)
```
tool.play_music {"kronk.args_keys": ["artist", "media_type", "player", "query"], "kronk.input": "{\"artist\": \"Ulrich Schnauss\", \"media_type\": \"album\", \"player\": \"Kitchen\", \"query\": \"Destiny Waving\"}"}
INFO:tool_service:music request query='Destiny Waving' artist='Ulrich Schnauss' media_type='album' player='Kitchen' shuffle=False -> ['media_player.home_assistant_voice_0ac919_pe_01']
INFO:tool_service:music resolve 'Destiny Waving by Ulrich Schnauss' [album] stage 2, 59 candidates -> album 'Destiny Waiving' by 'Ulrich Schnauss and Mark Peters' ytmusic--kGmHoQDn://album/MPREb_FZkLnRytAxt (0.98)
INFO:tool_service:music dry run: play on ['media_player.home_assistant_voice_0ac919_pe_01']: Dry run: would play the album Destiny Waiving by Ulrich Schnauss and Mark Peters on the Kitchen speaker. Nothing was sent to the speaker.
```

On these four tries the model never sent `artist` equal to (or inside)
`query`, so the chat tries didn't exercise F7's shape; only Destiny Waving
went through the combine. To see the fix on live Music Assistant data, I
also posted e2e2's exact F7 inputs straight to `tool_service-dev`'s
`POST /music` (127.0.0.1:8103), with the same gate and dry run on. That
went beyond the order's four tries.

```
POST /music {"query": "Pink Floyd", "artist": "Pink Floyd", "player": "Kitchen"}
INFO:tool_service:music resolve 'Pink Floyd' [None] stage 1, 29 candidates -> artist 'Pink Floyd' by None library://artist/81 (1.05)
Dry run: would play the artist Pink Floyd on the Kitchen speaker. Nothing was sent to the speaker.

POST /music {"query": "Portishead", "artist": "Portishead", "player": "Kitchen"}
INFO:tool_service:music resolve 'Portishead' [None] stage 1, 37 candidates -> artist 'Portishead' by None library://artist/1251 (1.05)
Dry run: would play the artist Portishead on the Kitchen speaker. Nothing was sent to the speaker.

POST /music {"query": "Justin Johnson Radio", "artist": "Justin Johnson", "media_type": "radio", "player": "Basement Theater"}
Dry run: would play the Pandora station Justin Johnson Radio on the Basement Theater speaker. Nothing was sent to the speaker.
```

The Pink Floyd line matches e2e2's pre-fix-1 line ("29 candidates ->
artist 'Pink Floyd' … (1.05)"), where fix 1 gave "'Pink Floyd by Pink
Floyd' [None] … album 'Pink Floyd at Pompeii - MCMLXXII' … (0.94)". Justin
Johnson Radio no longer goes through scoring at all. It's found by name
(`music/item_by_name`), as the pin has it, where fix 1 gave "0.74 BELOW
THRESHOLD".

## Not settled

- **"music" + artist.** e2e2's "Play some Aerosmith please." #3 sent query
  "music" with artist "Aerosmith" and played "Music From Another
  Dimension!". The artist isn't in that query, so it still combines to
  "music by Aerosmith". This fix doesn't cover it, and the ruling didn't
  ask it to.
- **Live coverage of the F7 shape.** The chat tries reached it 0 of 4
  times. e2e2 reached it on 4 untyped calls (3 by hand, 1 bench). It
  depends on the model sending both `artist` and no `media_type`, so the
  narrow retest's by-hand cases will need more than one try each to reach
  it.
- The bench and the replay were not run (orders).
