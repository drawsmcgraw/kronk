# M46 build report: genre requests play what was asked

Build agent, 2026-11-29. Criteria: `docs/sprint/M46-criteria.md` (its
rulings override the scope). Code commit: `9b19570`. Suite on that tree:
`./scripts/run_tests.sh`: 9010 passed, 3 skipped, 64 xfailed.

## What changed

All file:line references are to `9b19570`.

- **Vocabulary rule (2a).** `tool_service/taste.py:772`: `chill hop`,
  `chillhop`, `lofi hip hop`, `jazz hop` join `BUILTIN_GENRES`.
  `genre_terms` (`taste.py:943`) returns the phrase first, then the
  household's meaning. A mapped word expands unless it sits inside a
  longer genre of the vocabulary (built-ins, mapped words, learned tags:
  `vocab`, passed by `main.py:2133`) that the phrase also holds.
  "chill hop", "lo fi chill hop", "chill hop beats", "chillhop" do not
  expand; "chill", "deep chill", "deep house chill", "deep chill house"
  do.
- **One match with the fold inside (4d).** `taste._units` / `carries`
  (`taste.py:906-922`): folded words plus each adjacent pair joined,
  compared as sets; every word of the phrase must be in the name, alone
  or joined with a neighbour; order free. `term_matches`
  (`taste.py:925`, strict: the tag or name carries the term) serves artist
  tags and result names; `station_matches` (`taste.py:934`) keeps the
  subset either way for household stations (2b). The old second test at
  `taste.py:1019` is gone. Decided per scope 2: **"house" does not match
  "deep house"** (a broader tag, like "pop" for "anime pop"; 53 house
  artists here, Fantastic Plastic Machine and Charles Schillings among
  them). A narrower tag still serves a broader request ("deep house" tag
  for "house"). Test: `tests/test_m46_genre_match.py`
  `test_a_broader_tag_does_not_match_a_narrower_phrase`.
- **Phrase searched first (1a).** `main.py:2141` searches
  `terms[:GENRE_SEARCH_TERMS]`; the phrase is `terms[0]`. Still two terms,
  four searches.
- **Named service (2e, 2h, 1d).** `taste.named_service`
  (`taste.py:1162`): `Query.provider`, else `said_segment`
  (`taste.py:1150`: the first sentence of `said` that carries the phrase,
  else the first with a request verb, never the whole transcript), read
  with `music_resolve._PROVIDERS`. `main.py:1692` passes `req.said`;
  `main.py:2144` resolves it. `taste.serves` / `rank` / `choose`
  (`taste.py:1175-1215`): the service's playlists and stations lead (for
  "my library", library artists), and choose's head is drawn from them
  when there are any. A miss (`main.py:2151`) plays the best other pick
  and the reply says "Nothing on Spotify here; playing …": dry run
  `main.py:2190`, `voice_sentence` `main.py:1919`, and the orchestrator's
  result line `orchestrator/tools.py:949` (spoken "Now playing De-Phazz,
  for jazz, on the Kitchen speaker; nothing on Spotify here."). The
  orchestrator change is outside tool_service, as small as it gets: the
  reply is built there on the chat and shim paths.
- **Providers (2f, 2g).** `taste.result_provider` (`taste.py:1098`):
  `provider_mappings` when the provider is `library`.
  `HOUSEHOLD_STATION_PROVIDER = "pandora"` (`taste.py:1030`) for every
  household station, with the comment; library artists are
  `filesystem_local` (`taste.py:1033`). A `seed:` result carries
  `source="seed"` and never leads.
- **Station-seeded artists (4b).** `taste.local_genre_picks`
  (`taste.py:1042`, `1065`): an artist with `station` = 1 plays its
  household station (kind `station`, the station's URI and name, the
  artist's score and feedback key `artist:<key>`). Other artists as
  before. No new config key (criterion 2 dropped).
- **Telemetry and dry run (scope 7, 1c, 2j).** `music.genre_plan`
  (`main.py:2093-2116`): `music.phrase`, `music.terms` (text),
  `music.provider_named`, `music.provider_miss`, `music.first_kind`,
  `music.first_provider`, `music.first_source`. `music.dry_run` gains
  `music.pick_provider` (`main.py:1255`). The dry-run `pick` carries
  `provider`, `source`, `terms`, `named` (and `miss`).
- **Bench (1c).** `scripts/music_stages.py:614-638`: `bench_verdict`
  takes `expect_pick` and records `pick`, `pick_expected`, `pick_ok`;
  the run line prints it (`:719`), the summary counts `expect_pick`
  (`:759`).
- **Corpus (scope 8).** `tests/voice_corpus.jsonl`:
  `inc-1129-search-ytm-chill-hop`, `inc-1129-search-ytm-lofi-chill-hop-radio`
  (both `expect.pick` {playlist, ytmusic}, `xfail.parser` as
  `inc-0930-search-deep-house-ytm`: the M11 parser reads a sentence that
  starts with "Search" as not music) and `inc-1108-play-some-anime-pop`
  ({station, pandora}; the parse passes). `tests/test_voice_corpus.py`
  checks the `expect.pick` shape.
- **Tests.** `tests/test_m46_genre_match.py`, 59 tests: every example of
  criterion 1 and the rulings; `tests/fixtures/m46/result_names.json`
  (the review's 20 names: 10 of 10 pass for each phrase; before, 1 and 3);
  the replay (below). Changed: `test_music_taste.py` (term order),
  `test_music_dry_run.py` (the dry-run pick's new fields),
  `test_m12_fix1_text.py` (the log line names the provider).
- **Live-path pin, regenerated on purpose.** `tests/fixtures/music_live_pin.json`
  (M11's pin of `/music` per corpus row). Every moved row read before the
  rewrite: 14 keep their pick and gain the new pick fields; three rows
  that name YouTube Music (`inc-0930-search-deep-house-ytm`,
  `eval-look-for-some-good-deep-house-chill`,
  `eval-search-youtube-music-for-some-deep-chill`) go from Deep House
  Radio to the YTM playlist "Deep House 2026" (scope 5); two deep house
  chill rows now search the phrase first; three new rows pin a chillhop
  playlist, a lofi chillhop playlist and Anime Pop Radio.
  `tests/fixtures/music_snapshot.json` gained nine `music/search` reads
  (deep house chill ×2, deep chill house playlist, chill hop ×2, lo fi
  chill hop ×2, anime pop ×2), taken from this build's own recorded
  searches, written in the recorder's format, not asked of MA again.

## One call beyond the rulings: choose's head

Found on dev. "play some anime pop" ranked Anime Pop Radio first (1.00)
and drew a stranger's YouTube Music playlist named "anime pop" (0.25),
because `choose` plays one of the top three weighted by score and the
strict match left one household item in a head of three: about one time
in three. Before M46 the broad match filled the head with household
artists, so this was a side effect of the change, and it breaks the
2026-10-21 rule that search results rank below the household's own.
`choose` (`taste.py:1197`) now draws its head from the household's own
picks (source `taste`) when there are any and no service is named;
search results lead only when the household has nothing for the phrase.
Test: `test_a_search_result_never_plays_first_over_the_households_own`.
Dev, after the fix: "Dry run: would play Anime Pop Radio, for anime pop,
on the Kitchen speaker." **The coordinator rules on it.** It also makes
"japanese city pop" (pick 11) and "lo fi chill hop" without a service
always play their household station.

## The replay (ruling 3)

`tests/test_m46_genre_match.py::test_replay_of_production_phrases`, over
`tests/fixtures/m46/replay.json`: 347 production artist rows (every row
any phrase touches under the old or new matching, plus the top 25 of the
profile), all 50 stations, 14 feedback totals, the 379 learned tags, and
32 recorded MA searches. Production's `picks` hold 13 picks with **10
distinct phrases** (the criteria say 13 distinct; it is 13 picks), so the
replay runs 10 + 13 m45-post rows = 23 cases. "before" was recorded from
the pre-M46 code on the full production dump; "after" on the fixture
equals "after" on the full dump for all 23. Rank order, not choose's draw
(for which see above). Print with `./scripts/run_tests.sh
tests/test_m46_genre_match.py -s -k replay`. The service named is read
from the corpus sentence for m45-post rows; production's picks carry no
sentence, so none is named for them.

| case | phrase (service named) | before: top three | after: top three |
|---|---|---|---|
| `pick-10` | trip hop radio | artist Massive Attack; artist Massive Attack & Mad Professor; artist Kruder & Dorfmeister | station Trip Hop Radio (pandora); playlist Trip Hop Radio (ytmusic); playlist Trip Hop Radio (ytmusic) |
| `pick-11` | japanese city pop | station City Pop Radio; artist The Weeknd; artist The Cure | station City Pop Radio (pandora); playlist Japanese City Pop (ytmusic); playlist Japanese City Pop (ytmusic) |
| `pick-12` | deep house | station Deep House Radio; artist Charles Schillings; artist Fantastic Plastic Machine | station Deep House Radio (pandora); artist Lilly Wood & The Prick & Robin Schulz (pandora); artist Bellestar & Sixth Finger (pandora) |
| `pick-13` | 90s | station 90s Alternative Radio; station 90s, 2000s, Today's Hits Radio; playlist 90s Hits Playlist / Best 90s Music Playlist | station 90s Alternative Radio (pandora); station 90s, 2000s, Today's Hits Radio (pandora); playlist 90's Hits - Greatest 1990's Music Hits (Best 90… (ytmusic) |
| `pick-14` | 90s and 2000s | playlist Alternative Rock Mix 90s 2000s - Best Alternati…; playlist The Ultimate Late 90s and Early 2000s MTV Music…; playlist Best Of R&B MIX 90s 2000s - 2023 / Rihanna, Ush… | playlist 90s & 00s Pop Rock Music Hits Playlist - Greate… (ytmusic); playlist Alternative Rock Mix 90s 2000s - Best Alternati… (ytmusic); playlist The Ultimate Late 90s and Early 2000s MTV Music… (ytmusic) |
| `pick-17` | anime pop | artist The Weeknd; station Anime Pop Radio; artist The Cure | station Anime Pop Radio (pandora); playlist anime pop (ytmusic); playlist Anime Pop (ytmusic) |
| `pick-18` | (none) | artist Pink Floyd; artist Orbital; artist Wilco | station Pink Floyd Radio (pandora); station Orbital Radio (pandora); station Wilco Radio (pandora) |
| `pick-20` | french dinner radio | station French Dinner Radio | station French Dinner Radio (pandora) |
| `pick-21` | lo fi chill hop | artist Massive Attack & Mad Professor; artist Kruder & Dorfmeister; artist Tosca | station Lo-Fi Chill Radio (pandora); playlist 📚 Lofi / Chill Hop / Study Beats (ytmusic); playlist Lo-fi Chillhop (ytmusic) |
| `pick-22` | chill hop | artist Massive Attack & Mad Professor; artist Kruder & Dorfmeister; artist Tosca | playlist Chill hop (ytmusic); playlist Chill hop (ytmusic); playlist Chill Hop (ytmusic) |
| `plan-put-on-some-jazz` | jazz | artist Parov Stelar; artist Kruder & Dorfmeister; artist De-Phazz | station Parov Stelar Radio (pandora); station Kruder & Dorfmeister Radio (pandora); artist De-Phazz (filesystem_local) |
| `inc-0930-search-deep-house-ytm` | deep house chill (ytmusic) | artist Massive Attack & Mad Professor; artist Kruder & Dorfmeister; artist Tosca | playlist Deep House 2026 (ytmusic); playlist Ibiza Summer Deep House Mix 2026 (ytmusic); playlist Best Deep House Music Playlist 2025 / Chill & R… (ytmusic) |
| `m11-some-deep-house-chill` | deep house chill | artist Massive Attack & Mad Professor; artist Kruder & Dorfmeister; artist Tosca | artist Massive Attack & Mad Professor (filesystem_local); station Kruder & Dorfmeister Radio (pandora); station Tosca Radio (pandora) |
| `m11-italian-music` | italian | playlist The Best Italian Songs of All Time 🇮🇹 / Unforge…; playlist ITALIAN GREATEST HITS; playlist Italian Songs | playlist The Best Italian Songs of All Time 🇮🇹 / Unforge… (ytmusic); playlist ITALIAN GREATEST HITS (ytmusic); playlist Italian Songs (ytmusic) |
| `m11-deep-house` | deep house | station Deep House Radio; artist Charles Schillings; artist Fantastic Plastic Machine | station Deep House Radio (pandora); artist Lilly Wood & The Prick & Robin Schulz (pandora); artist Bellestar & Sixth Finger (pandora) |
| `eval-play-some-jazz-on-the-sonos-move` | jazz | artist Parov Stelar; artist Kruder & Dorfmeister; artist De-Phazz | station Parov Stelar Radio (pandora); station Kruder & Dorfmeister Radio (pandora); artist De-Phazz (filesystem_local) |
| `eval-put-on-some-mellow-pink-floyd-in` | mellow pink floyd | station Pink Floyd Radio; playlist Mellow Pink Floyd; playlist Pink Floyd Mellow | station Pink Floyd Radio (pandora); playlist Mellow Pink Floyd (ytmusic); playlist Pink Floyd Mellow (ytmusic) |
| `eval-play-deep-chill-house-radio-from-pandora` | deep chill house (pandora) | artist Massive Attack & Mad Professor; artist Kruder & Dorfmeister; artist Tosca | station Kruder & Dorfmeister Radio (pandora); station Tosca Radio (pandora); station Thievery Corporation Radio (pandora) |
| `eval-look-for-some-good-deep-house-chill` | deep house chill (ytmusic) | artist Massive Attack & Mad Professor; artist Kruder & Dorfmeister; artist Tosca | playlist Deep House 2026 (ytmusic); playlist Ibiza Summer Deep House Mix 2026 (ytmusic); playlist Best Deep House Music Playlist 2025 / Chill & R… (ytmusic) |
| `eval-search-youtube-music-for-some-deep-chill` | deep chill house (ytmusic) | artist Massive Attack & Mad Professor; artist Kruder & Dorfmeister; artist Tosca | playlist Deep House 2026 (ytmusic); playlist Ibiza Summer Deep House Mix 2026 (ytmusic); playlist Best Deep House Music Playlist 2025 / Chill & R… (ytmusic) |
| `m11-jazz-music-style` | jazz | artist Parov Stelar; artist Kruder & Dorfmeister; artist De-Phazz | station Parov Stelar Radio (pandora); station Kruder & Dorfmeister Radio (pandora); artist De-Phazz (filesystem_local) |
| `m11-the-song-jazz-music` | jazz | artist Parov Stelar; artist Kruder & Dorfmeister; artist De-Phazz | station Parov Stelar Radio (pandora); station Kruder & Dorfmeister Radio (pandora); artist De-Phazz (filesystem_local) |
| `m11-some-jazz-on-the-basement-player` | jazz | artist Parov Stelar; artist Kruder & Dorfmeister; artist De-Phazz | station Parov Stelar Radio (pandora); station Kruder & Dorfmeister Radio (pandora); artist De-Phazz (filesystem_local) |

Changes for the coordinator's ruling:

1. **Station-seeded artists play their station everywhere** (4b applied
   as written): jazz → Parov Stelar Radio / Kruder & Dorfmeister Radio,
   deep house chill → K&D Radio / Tosca Radio, and **"play some music"
   (no phrase) → Pink Floyd Radio, Orbital Radio, Wilco Radio** instead of
   those artists' library tracks. Pink Floyd has a full library; the rule
   doesn't look at track counts.
2. **deep house** loses its plain-house artists (Charles Schillings,
   Fantastic Plastic Machine); Deep House Radio stays first, and the pick
   after it is a Pandora-history deep house artist.
3. **trip hop radio** (pick 10, listened, Jem) → Trip Hop Radio (household);
   the phrase no longer matches "trip hop" artists, since the tag doesn't
   carry "radio".
4. **japanese city pop** keeps City Pop Radio; The Weeknd and The Cure
   (via "pop") drop.
5. **anime pop** → Anime Pop Radio (Sublime and The Weeknd drop).
6. **lo fi chill hop** with no service → Lo-Fi Chill Radio (2d, intended);
   with YouTube Music named → the YTM lofi chillhop playlists.
7. **chill hop** → YTM chill hop playlists, service named or not.
8. The three YTM-named deep house chill rows → "Deep House 2026"
   (YTM), matched through the expansion term "deep house", not the
   phrase: the phrase's own results tie at 0.25 and the first search
   result to carry a term wins.
9. The Pandora-named "deep chill house" row → K&D Radio, Tosca Radio,
   Thievery Corporation Radio (seeded stations count as Pandora's), then
   Deep House Radio.
10. 90s, 90s and 2000s, italian, mellow pink floyd, french dinner radio:
    the household items unchanged; the YTM playlists behind them differ
    only where the fold or a strict name test let a different one in.

## Seeds on MA 2.11.0b11

None. 16 radio searches (one per term recorded, 2026-11-29) returned only
household stations, `provider` `library` mapped to `pandora`; no
`item_id` starting `seed:`. Production MA is stock 2.11.0b11 with
create-station dropped. The seed code stays, ranked last and never leading
when Pandora is named.

## Saved Pandora station start time

`python3 scripts/music_stages.py report --since 2026-11-17T00:00:00Z
--service prod` (Tempo read-only), the 20 radio rows: 16 reached playing.
Play call p50 **1.24 s** (0.68–4.46 s); play call to playing p50 **1.71 s**
(1.09–5.47 s; the blueprint's own plays read playing at the call's end,
Kronk's verify polls about once a second). Plain artist 1.0 s, MA artist
radio 11.3 s (2026-10-21). Stated in `docs/features/music-taste.md`.

## Dev

`docker compose --profile dev up -d --build tool_service-dev
orchestrator-dev`: both healthy, `MUSIC_DRY_RUN=1` (container env and
`/dev/api/status` `music_dry_run: true`). Production containers kept
their uptime. No media player playing, no satellite busy, before each
request. Session `m46-build`.

- The three corpus sentences as written went to satellite 1 (the default
  with no origin on `/dev/message`), which is unavailable: "I couldn't
  play that. satellite 1 ma is unavailable — it may be powered off or
  asleep." No genre plan ran. Retyped once each with " in the Kitchen"
  (the rows' origin area, as the bench's stand-in does):
  - "Search YouTube Music for some chill hop in the Kitchen." → "Dry run:
    would play Chill hop, for chill hop, on the Kitchen speaker." (3.2 s;
    log: terms ['chill hop'], provider ytmusic, 10 picks, all YTM).
  - "Search YouTube music for some lo-fi chill hop and start a radio
    station based on that, in the Kitchen." → "Dry run: would play 📚 Lofi
    / Chill Hop / Study Beats, for lo fi chill hop, on the Kitchen
    speaker." (3.3 s; provider ytmusic, 11 picks).
  - "play some anime pop in the Kitchen" → "Dry run: would play anime pop,
    for anime pop, …" (a YTM playlist; the head finding above). After the
    choose fix and a dev rebuild, once more: "Dry run: would play Anime
    Pop Radio, for anime pop, on the Kitchen speaker." (1.3 s).
- **genre_plan latency on dev:** 5 `music.genre_plan` spans from these
  requests, 24, 30, 31, 32, 46 ms (p50 31 ms); `m45-post` 19 spans, 8–69
  ms, p50 30 ms. Inside 1f (within 20 ms). The vocabulary is now read once
  per plan and shared with `is_genre`; `_units` is cached.

MA reads by this build: 32 `music/search` calls (read-only, limit 10, one
type each), within the 40. Nothing played, no MA setting touched.

## Unsettled

- choose's head (above): the coordinator's ruling.
- "from my library" with a station-seeded library artist: it plays its
  Pandora station, so it doesn't lead there (test pins it). Rare; left.
- The M11 path (`/music/say`, the shadow) builds its genre plan from the
  parsed words with no sentence, so a named service reaches it only
  through the words' own hint. It is shadow-only.
- `/dev/message` with no origin targets satellite 1 (unavailable): the
  test agent's typed sentences need a room, as above.
- Station-seeded artists announce as the station ("Now playing Tosca
  Radio, for downtempo, …"). Feedback still lands on the artist.
