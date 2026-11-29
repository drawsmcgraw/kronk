# M46 fix round 1: F1

The fix agent's report on finding F1 (`docs/sprint/M46-e2e.md`, "F1"),
as ruled in `docs/sprint/M46-criteria.md`, "Rulings on the test".
Code commit: `66f458a`.

## What changed

1. **`genre_phrase` strips a trailing "radio", "station" or "radio
   station"** (`tool_service/taste.py:783-805`). `_STATION_WORDS` (:783)
   matches the words at the end of the phrase; `genre_phrase` (:796) strips
   them after the existing filler/generic loop (`_strip_generic`, :787,
   the old loop moved into a helper), then runs that loop again. The
   strip is dropped when it would leave an empty phrase, a generic word, or
   a station word alone (`_STATION_ONLY`, :784): "radio" stays "radio",
   "radio station" stays "radio station", "some music radio" stays "music
   radio" (not "play some music"). "lo-fi chill hop radio station" → "lo fi
   chill hop"; "jazz radio" → "jazz".

2. **"Nothing on <service> here" only when that service's searches came
   back empty** (`tool_service/main.py:2136-2167`). `taste.provider_results`
   (`tool_service/taste.py:1158`) counts the distinct playlists and stations
   the named service returned across the genre searches, matched or not.
   `_genre_plan_inner` sets `miss` only when that count is 0 and no pick
   serves the service (:2156). Results that matched none of the terms are
   not a miss; the reply names what played, without the miss sentence.
   `voice_sentence` (`main.py:1919`) and the orchestrator's reply
   (`orchestrator/tools.py:949`) read `pick.miss` and were not changed.

3. **Telemetry.** `music.provider_miss` on the `music.genre_plan` span is
   still `bool(plan["miss"])`, so it means what the reply says. A new
   attribute, `music.provider_results` (`main.py:2113`), carries the count
   the decision used, set only when a service was named.

### Other callers of `genre_phrase`, and the named-radio path

`grep -n genre_phrase` finds four callers in `tool_service/main.py`:

- `:1688`, the stripped-request guard: reads only whether the phrase is
  empty. The strip never empties a phrase, so it's unchanged.
- `:2109` (span text) and `:2121` (`_genre_plan_inner`): the genre path,
  the intended change.
- `:2528`, `genre_known` for the M11 decision order (`music_decide.py`):
  `parse_sentence` takes "radio", "radio station" and "station" as type
  words before the words reach `genre_known` (checked: "play trip hop
  radio" → type `radio`, words `trip hop`; "play some lo fi chill hop radio
  station" → type `radio`, type word `radio station`, words `lo fi chill
  hop`), and a type word decides the named reading at the markers step. So
  the words it reads never end in a station word.

The named-radio path (`main.py:1667`) decides from
`music_resolve.radio_name(req.said)`, which doesn't call `genre_phrase`,
and runs before the genre path. Checked by reading the code and on the
strings: "play trip hop radio in the kitchen" → `trip hop`, "Play the trip
hop radio station" → `trip hop`, the F1 sentence → `None` (as before). Its
resolve of the F1 sentence (runs 2 and 8 below) is unchanged.

## Tests

`tests/test_m46_genre_match.py`, section "fix round 1, F1":

- `test_genre_phrase_strips_a_trailing_radio_station` (11 cases, including
  the never-empty and station-word-alone ones).
- `test_lo_fi_chill_hop_radio_station_on_youtube_music_ranks_a_ytm_playlist_first`:
  with the M46 fixtures and the F1 sentence, the phrase from
  "lo-fi chill hop radio station" leads with 10 YTM lofi chillhop playlists.
- `test_jazz_radio_keeps_the_households_jazz`: De-Phazz, Miles Davis first,
  no service lead.
- `test_provider_results_counts_every_item_of_the_service`.
- `test_dry_run_the_f1_sentence_plays_youtube_music_without_a_miss`:
  `/music` with query "lo-fi chill hop radio station", `media_type` radio,
  kind genre: a YTM playlist, phrase `lo fi chill hop`, no miss.
- `test_dry_run_jazz_radio_plays_the_households_jazz`.
- `test_a_service_with_zero_results_is_a_miss`: "play some jazz on YouTube
  Music", YTM search empty → "Nothing on YouTube Music here; would play
  De-Phazz".
- `test_a_service_with_results_that_match_nothing_is_not_a_miss`: YTM
  returns "Coffee Shop Beats", "Rainy Day Study" → "would play De-Phazz,
  for jazz", no miss, dry run and played (`voice_sentence`).
- `test_the_span_miss_is_the_replys_miss`: `(provider_miss,
  provider_results)` is `(True, 0)` then `(False, 1)`.

### The replay fixture moved: two rows

`tests/fixtures/m46/replay.json`. Production pick 20's phrase "french
dinner radio" is now "french dinner", which had no recorded search; two
`music/search` reads (playlist, radio; limit 10) were recorded through the
dev tool_service's `ma_read` and added, with a note in `about`. The
`after` list changed for two rows:

| case | phrase | after (M46) | after (fix 1) |
|---|---|---|---|
| `pick-20` | french dinner radio | station French Dinner Radio (pandora) | station French Dinner Radio (pandora); playlist French Dinner Music (ytmusic); playlist French Dinner Party (ytmusic) |
| `pick-10` | trip hop radio | station Trip Hop Radio (pandora); playlist Trip Hop Radio (ytmusic); playlist Trip Hop Radio (ytmusic) | station Massive Attack Radio (pandora); artist Massive Attack & Mad Professor (filesystem_local); station Kruder & Dorfmeister Radio (pandora) |

`pick-20`'s first pick is the same. **`pick-10` is a ruling for the
coordinator** (the replay's own rule: a change to `after` is one). On the
genre path, with no sentence, "trip hop radio" now reads as "trip hop",
the same as "play some trip hop" (dev e2e: Kruder & Dorfmeister Radio
first). The household station literally named Trip Hop Radio drops out of
the top three because the household's trip hop artists outscore it. A
sentence that says "… trip hop radio" doesn't reach this path: `radio_name`
gives `trip hop` and the named-radio path plays the station. Production's
pick 10 carries no sentence (it predates `said`), which is why the replay
reaches the genre path with it. All three picks are trip hop.

## Dev: 11 replies

Dev pair rebuilt (`docker compose --profile dev up -d --build
tool_service-dev orchestrator-dev`; `orchestrator-dev` had no change and
was left running). Before each request: `/dev/api/status`
`tool_service.music_dry_run` `true`, and no `media_player` in HA
`playing` or `buffering`. After the last: none playing, buffering or
paused; dry run still on. Each request a fresh `/dev/message` session
(`m46-fix1-<tag>-<n>`), 2026-11-29.

"Search YouTube music for some lo-fi chill hop and start a radio station
based on that, in the Kitchen." ×8:

| # | model's query (media_type) | path | reply |
|---|---|---|---|
| 1 | `lo-fi chill hop` (radio) | genre, provider ytmusic | Dry run: would play Lo-fi Chillhop, for lo fi chill hop, on the Kitchen speaker. Nothing was sent to the speaker. |
| 2 | `lo-fi chill hop` (radio) | named radio, then the model's pick `library://radio/273` | Dry run: would play the radio Lo-Fi Chill Radio on the Kitchen speaker. Nothing was sent to the speaker. |
| 3 | `lo-fi chill hop` (radio) | genre, ytmusic | Dry run: would play 📚 Lofi / Chill Hop / Study Beats, for lo fi chill hop, on the Kitchen speaker. Nothing was sent to the speaker. |
| 4 | `Lo-fi chill hop radio station` (none) | genre, ytmusic, terms `['lo fi chill hop']` | Dry run: would play 📚 Lofi / Chill Hop / Study Beats, for lo fi chill hop, on the Kitchen speaker. Nothing was sent to the speaker. |
| 5 | `lo-fi chill hop` (radio) | genre, ytmusic | Dry run: would play 📚 Lofi / Chill Hop / Study Beats, for lo fi chill hop, on the Kitchen speaker. Nothing was sent to the speaker. |
| 6 | `lo-fi chill hop radio station` (radio) | genre, ytmusic, terms `['lo fi chill hop']` | Dry run: would play Lo-Fi / Chillhop Music, for lo fi chill hop, on the Kitchen speaker. Nothing was sent to the speaker. |
| 7 | `lo-fi chill hop` (radio) | genre, ytmusic | Dry run: would play Lo-fi Chillhop, for lo fi chill hop, on the Kitchen speaker. Nothing was sent to the speaker. |
| 8 | `lo-fi chill hop radio station on YouTube` (radio) | named radio | I couldn't play that. I couldn't find a station called lo-fi chill hop radio station in Music Assistant. The closest I found was Lo-Fi Chill Radio. |

6 of 8 a YTM lofi chillhop playlist (e2e: 4 of 8). Runs 4 and 6 carried
"radio station" in the query, the F1 shape, and now reach YTM. Runs 2 and 8
are the named-radio path (out of scope): one played the household's Lo-Fi
Chill Radio through the model's pick, one gave the not-found answer with
the closest station. "Nothing on YouTube Music": 0 of 8.

"Search YouTube Music for some chill hop in the Kitchen." ×3:

| # | query | reply |
|---|---|---|
| 9 | `chill hop` | Dry run: would play Chill hop, for chill hop, on the Kitchen speaker. Nothing was sent to the speaker. |
| 10 | `chill hop` | Dry run: would play Chill Hop, for chill hop, on the Kitchen speaker. Nothing was sent to the speaker. |
| 11 | `chill hop` | Dry run: would play Chill hop, for chill hop, on the Kitchen speaker. Nothing was sent to the speaker. |

3 of 3 a YTM chill hop playlist (genre path, provider ytmusic).

MA reads by this round: 2 `music/search` (the fixture recording) plus the
searches the 11 dev requests made through the dry run. Nothing played, no
MA setting touched.

## Suite

`./scripts/run_tests.sh`: `9029 passed, 3 skipped, 64 xfailed, 6 warnings
in 234.22s (0:03:54)`.

## For the coordinator

- `pick-10` in the replay (above): accept "trip hop radio" on the genre
  path, with no sentence, reading as "trip hop", or rule otherwise.
