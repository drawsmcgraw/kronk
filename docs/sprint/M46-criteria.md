# M46 pass criteria: genre requests play what was asked

Source: Drew, 2026-11-29, decision #137: "Queue it. Do both."
Investigation: `docs/incidents/INVESTIGATION_2026-11-29_chillhop_queue_end.md`
("Search YouTube Music for some chill hop" played two library tracks by
Tosca and stopped; "… lo-fi chill hop …" played Soulfood). The other half
of "both", MA's Don't Stop The Music on the three puck queues, was done by
the coordinator on Drew's word (below).

Handoff line: a genre request plays the genre that was said, from the
service that was named, instead of library artists that share a word with
it.

Plan doc: this file. **Tier 3**: it changes which item plays for every
genre request (`tool_service/taste.py` and the genre path in
`tool_service/main.py`); a voice-facing music change. Design review, one
build agent, one test agent, one fix round by default.

## What the investigation found (coordinator, 2026-11-29, about 13:45 UTC)

Production `tool_service`, the two requests of 13:15 and 13:16 UTC:

    genre request 'lo-fi chill hop' -> terms ['deep house', 'downtempo', 'lo fi chill hop'] … first [Pick(artist 'Soulfood' 1.30), …]
    genre request 'chill hop' -> terms ['deep house', 'downtempo', 'chill hop'] … first [Pick(artist 'Tosca' 1.30), …]

The model sent the right words both times. Five faults in the genre path,
each enough on its own:

1. **A mapped word inside a phrase rewrites the phrase.** The household
   taste file maps `chill: [deep house, downtempo]`; `taste.genre_terms`
   (`taste.py:907-909`) adds a mapped word's meaning whenever the word
   appears in the phrase, so "chill hop" (lo-fi hip hop) became downtempo.
2. **A broader tag matches a narrower phrase.** `term_matches`
   (`taste.py:894-897`) accepts `g <= t`: a tag whose words are a subset of
   the phrase's. "anime pop" matched every artist tagged "pop"; on
   2026-11-08 it played Sublime (stopped).
3. **The playlist name filter doesn't fold spellings.** "lofi" / "lo-fi" /
   "lo fi" and "chillhop" / "chill hop" are different tokens
   (`taste.py:1019`). YouTube Music's top 8 playlists for "lofi chillhop"
   (MA search, 2026-11-29): 0 of 8 pass for `lo fi chill hop`, 3 of 8 for
   `chill hop`. Chillhop Music's own playlists fail on the joined word.
4. **A library artist always outranks a found playlist.** Artist picks
   score their profile score (about 1.3 here); a playlist
   `PLAYLIST_BASE` 0.25, a station 0.28 (`taste.py:999-1001`).
5. **A named service is dropped.** `MusicRequest` (`main.py:1317`) has no
   provider; the genre path does not read `said`.

And the stop: the top pick, a library artist with two tracks (three rows,
"Rolf Royce" twice), played as plain shuffled library tracks
(`ARTIST_RADIO` off since 2026-10-21 for start time), and the queue ended.

**How often:** 13 genre picks on production since 2026-10-26
(`music_taste.db` `picks`): 4 listened, 4 skipped, 3 stopped, 2 no
outcome. The skipped and stopped include "anime pop" → Sublime and the two
chill hop picks.

**Done on Drew's word, 2026-11-29 13:50 UTC (not part of the build):**
`player_queues/dont_stop_the_music` true on the three puck queues
(`up20f83b0ac919` kitchen, `up20f83b0ab117`, `up14c19fd8d1bc` satellite
1); `player_queues/all` reads `dont_stop_the_music_enabled` true on those
three and false on every other queue (Shields, TV, Sonos, laptops
untouched). No restart.

## Scope

All in tool_service's genre path (`taste.py`, `_genre_plan_inner`,
`_play_genre`, and the music request's fields). The music agent's prompt,
routing and the blueprint stay as they are.

1. **Phrase expansion (fault 1).** A household mapping applies when the
   phrase is the mapped word, or the mapped word with modifiers that are
   not genre words themselves ("deep chill" keeps chill's meaning). A
   phrase that is a genre of its own ("chill hop", "lo fi chill hop",
   "chill hop beats") is not rewritten by a word inside it. Examples are
   the tests.
2. **Tag matching (fault 2).** An artist matches a phrase when one of its
   tags carries the whole phrase (folded), or the phrase carries the whole
   tag only when the tag is a household-mapped term or a term the phrase
   expanded to. A plain broader tag ("pop" for "anime pop", "hop" for
   anything) no longer matches. "house" for "deep house" (narrower tag
   than phrase, the docstring's case) is decided in the build with a test
   either way and stated.
3. **Spelling folds (fault 3).** Phrase, tags and result names compare
   after folding hyphens, slashes and joined words: "lo-fi" = "lofi" = "lo
   fi", "chillhop" = "chill hop", "trip-hop" = "triphop" = "trip hop". One
   fold function used by both the artist and the result-name match.
4. **Ranking (fault 4).** When no library artist carries the phrase itself
   (only an expansion term does, or none), a provider playlist or station
   whose name carries the phrase ranks above those artists. When library
   artists carry the phrase itself (jazz, deep house), the household's
   artists keep their place. The weights stay in `taste.py` constants with
   a comment saying why.
5. **A named service (fault 5).** The sentence (`said`, else the query)
   naming a music service ("YouTube Music", "YT Music", "YouTube",
   "Pandora") puts that service's playlists and stations first, in their
   own score order; library artists and other services follow. Read by
   code from the sentence, not a new model argument (tenet 5). A named
   service with no matching result plays the best other pick, and the
   reply names what played (as today).
6. **Thin artists (the stop).** A library artist pick with fewer than
   `genre.min_artist_tracks` library tracks (new key, `config/music.yaml`,
   default 10, validated more than 0) drops below every other pick. The
   count comes from wherever it is cheapest and correct (the taste DB if
   it holds it, else MA's library at plan time); the build says which and
   what it costs in time.
7. **Telemetry.** The `music.genre_plan` span records the phrase, the
   terms, the named provider (or none) and the first pick's kind and
   source, so the next wrong pick is one trace away (tenet 7).
8. **Corpus.** Rows in `tests/voice_corpus.jsonl` for "Search YouTube
   Music for some chill hop.", "Search YouTube music for some lo-fi chill
   hop and start a radio station based on that." and "play some anime
   pop", each with the expected pick kind and provider, so the dry-run
   bench and layer one check them.

## Out of scope

- MA settings (Don't Stop The Music is done above); the blueprint; the
  music agent's prompt or tool schema; routing.
- `ARTIST_RADIO` (artist radio start time is its own question).
- The "start a radio station based on that" half of the first sentence
  (creating a station from a search): noted, not built.
- The taste file's contents (`music_taste.yaml` is Drew's): the build
  changes how a mapping applies, not the mapping.

## Decisions (coordinator, 2026-11-29)

- **One item, five faults.** They are one behaviour (what a genre request
  picks), and the corpus rows need all of them to pass; split only if the
  review finds the ranking change needs its own measurement.
- **Provider from the sentence, in code.** No new model argument: the
  sentence is already in `said`, and a 4B model choosing a provider field
  is a guess the code doesn't need.
- **Thin artists drop, not radio.** Radio started in 11.3 s against 1.0 s
  plain (2026-10-21); dropping keeps the start time. Don't Stop The Music
  now covers a short queue that still slips through.
- **Dev check through the dry run.** Dev's dry run returns the pick that
  would play (`would_play`, `pick`) after a live, read-only MA search, so
  the whole plan runs on dev without sound.

## Expected latency (tenet 12)

Unchanged searches (the same MA calls). A thin-artist count adds at most
one MA library read per artist tried, or nothing if the taste DB holds the
count; the build states it. Nothing slower than 100 ms at p50 on
`music.genre_plan`.

## Wall-clock waits

None.

## Pass criteria

1. **The five faults are gone,** by unit tests with the taste doc, taste
   DB rows and MA search results stubbed (no sockets), covering the
   examples in scope 1-6, among them: "chill hop" and "lo fi chill hop"
   with `chill: [deep house, downtempo]` mapped are not expanded; "chill"
   and "deep chill" are; "anime pop" does not match a "pop"-only artist;
   the 8 YouTube Music playlist names of the investigation pass the name
   filter for `lo fi chill hop` and `chill hop` (or the report says which
   do not and why); "Search YouTube Music for some chill hop" ranks a
   YouTube Music playlist first; "play some jazz" with jazz artists in the
   library still ranks a library artist first; an artist with 2 library
   tracks drops below a playlist.
2. **The config key** `genre.min_artist_tracks` validates (a bad value is
   an error naming file and line), shows on `/dev/settings`, and the
   shipped file equals the built-in default.
3. **Ordinary use on dev (the test agent):** with nothing playing and
   `MUSIC_DRY_RUN=1`, the three corpus sentences typed in one dev session
   and one through each dev shim: the dry-run reply names a chillhop
   playlist (YouTube Music for the two that name it) and an anime-pop pick
   that carries the phrase. Then a genre request that worked before keeps
   working: "play some jazz", "play some deep house", "play some trip hop",
   "play City Pop radio", "play some music" (no genre), each against what
   production picked or the `m45-post` bench row.
4. **No regressions:** the music bench (`music_stages.py bench`, dev, dry
   run, as `m45-post` ran) against `m45-post`: no row that played now
   fails, no more no-call rows; every row whose pick changed is listed with
   before and after, and the coordinator rules on each. The voice replay
   against `m45-post`.
5. **Telemetry:** a dev genre request's `music.genre_plan` span carries
   scope 7's fields.
6. **Tests and suite:** `./scripts/run_tests.sh` passes before the build
   commits.
7. **Docs:** `docs/features/music-taste.md` (how a phrase expands, how
   tags match, the fold, the ranking, a named service, thin artists, the
   new key) and the investigation's status.

## At promotion (the coordinator's)

- Suite on the tagged tree; tag `item-M46`; `deploy_tag.sh plan`,
  `deploy`; both production shim paths with a non-music request.
- No music request to production by the coordinator (sound). Drew's
  spoken test: "Okay Nabu, search YouTube Music for some chill hop" in the
  kitchen; it should play a chillhop playlist and keep playing.
- The next genre picks on production read from `music_taste.db` `picks`
  (outcome) and the `music.genre_plan` spans.

## Rulings on the design review (coordinator, 2026-11-29)

`docs/sprint/M46-review.md`. Spot-checked: `main.py:2075`
`GENRE_SEARCH_TERMS = 2`, `taste.py:994-1001` (the 2026-10-21 decision to
rank search results below household items), `music_resolve.py:51`
`_PROVIDERS`. These rulings override the scope and criteria above where they
differ.

- **1a accepted.** The phrase is always searched first, then the first
  expansion term (still two terms, four searches).
- **1b accepted.** The unit fixture is the result names the review captured
  for the folded phrases the code searches (`lo fi chill hop`, 10 names;
  `chill hop`, 10 names), committed as a fixture file.
- **1c accepted.** Corpus rows gain `expect.pick: {kind, provider}`; the
  `music.dry_run` span gains `music.pick_kind` and `music.pick_provider`;
  the dry-run `pick` carries `provider`; `music_stages.py bench` compares
  `expect.pick` with the span. Layer one checks the parse only, `xfail`
  where the parser already fails (as `inc-0930-search-deep-house-ytm`).
- **1d accepted.** Unit tests assert on the ranked list or a seeded `rng`.
  With a named service that has picks, `choose`'s top three come from that
  service.
- **1e accepted.** Criterion 3 replaces "play City Pop radio" with "play
  some japanese city pop" and adds "play some deep house chill music".
- **1f accepted.** `music.genre_plan` p50 within 20 ms of `m45-post` on the
  same rows.
- **2a accepted: the rule.** `chill hop`, `chillhop`, `lofi hip hop` and
  `jazz hop` join `BUILTIN_GENRES`. A mapped word in a phrase expands unless
  it sits inside a longer vocabulary genre in that phrase. "chill hop",
  "lo fi chill hop", "chill hop beats" do not expand; "deep chill", "deep
  house chill", "deep chill house" still do.
- **2b accepted.** Household station names keep the subset match (a
  station is the household's own, named on purpose); artist tags and
  provider result names take the strict match.
- **2c accepted.** Artists matched through the household's own expansion
  count as carrying the phrase; a mapped word never hands the pick to
  search results unless a service is named.
- **2d accepted.** "lo fi" and "lofi" alone reach Lo-Fi Chill Radio (the
  household's) ahead of search results. Intended.
- **2e accepted.** The named service comes from `music_resolve._PROVIDERS`
  (one table). A service with no MA provider or no picks plays the best
  other pick and the reply says so ("Nothing on Spotify here; playing …").
  "my library" / the NAS puts library artists first.
- **2f accepted.** A result's provider is read from `provider_mappings`
  when `provider` is `library`; household `stations` rows count as Pandora
  (all 50 are), stated in a comment.
- **2g accepted.** A `seed:` station stays last even when Pandora is named;
  the build says whether seeds still occur on MA 2.11.0b11.
- **2h accepted.** Named service = `nq.provider`, else the request's
  segment of `said` (not the whole transcript).
- **2i, 2j accepted.** See 4b for thin artists. The dry-run pick and span
  carry the provider and the terms.
- **3 accepted: the replay test is the guard.** A deterministic test runs
  every distinct `picks` phrase (13) and the 13 `m45-post` genre rows
  through old and new matching and ranking (no `choose`), against a
  fixture copy of the taste rows they touch and recorded search results,
  and the build report prints the top three before and after per phrase.
  Each change is listed for the coordinator's ruling. It stands beside
  criterion 4's bench comparison.
- **4a accepted: scope 4 is dropped.** Scopes 1-3 fix the three sentences;
  scope 5 covers a named service. The 2026-10-21 ranking stays
  (`taste.py:994-1001`).
- **4b accepted: thin artists.** Scope 6 becomes: an artist pick whose
  taste row has `station` = 1 plays the household's station seeded on that
  artist; other artists play as today (Don't Stop The Music now refills a
  short queue on the pucks). No new config key: criterion 2 is dropped. The
  start time of a saved Pandora station is read from production's existing
  radio plays (`music_stages.py report`, radio rows) and stated in the
  report; no dev play is made real.
- **4c, 4d accepted.** One provider reader (`_PROVIDERS`, `nq.provider`);
  one match function with the fold inside it (tokens after
  `music_resolve.fold` plus adjacent pairs joined, compared as sets),
  serving tags, stations and result names; `taste.py:1019`'s second test
  goes.

## Rulings on the build (coordinator, 2026-11-29)

`docs/sprint/M46-build.md`.

- **choose's head from the household's own picks** when there are any and
  no service is named: accepted. It keeps the 2026-10-21 rule
  (`taste.py:994-1001`) that the strict match would otherwise break about
  one time in three ("anime pop" drew a stranger's playlist).
- **Station-seeded artists play their station on every genre request,**
  including "play some music" (Pink Floyd Radio, not Pink Floyd's library
  tracks): accepted as ruling 4b wrote it. A genre request asks for a mix;
  a household station is one, never runs dry, and starts at p50 1.71 s to
  playing (production radio plays, n 16). Feedback stays on the artist.
- **Replay changes 2-10** (deep house without plain-house artists, trip hop
  radio to Trip Hop Radio, japanese city pop and anime pop without "pop"
  artists, lo fi chill hop to Lo-Fi Chill Radio with no service, chill hop
  to YouTube Music, the named-service rows to that service): accepted;
  each plays closer to what was said.
- The three unsettled points (a "from my library" request with a
  station-seeded artist; the shadow-only M11 path; `/dev/message` with no
  origin needing a room): no work.

## Rulings on the test (coordinator, 2026-11-29)

`docs/sprint/M46-e2e.md`, ITEM PASSES, no blocker.

- **F1 gets the one fix round.** Drew's own sentence ("… lo-fi chill hop
  and start a radio station based on that") reached YouTube Music 4 of 8,
  and once the reply said "Nothing on YouTube Music here", which is false
  (the phrase carried "radio station"; the service had ten lofi chillhop
  playlists for the phrase without it). A false spoken claim is tenet 6's;
  it happens in ordinary use. Fix: on the genre path, `genre_phrase` strips
  a trailing "radio", "station" or "radio station" as it strips "playlist"
  and "mix" (never to an empty phrase); and "nothing on <service>" is said
  only when that service's searches returned no results at all, otherwise
  the reply names what played without the miss. The named-radio path's
  resolve of "Lo-Fi Chill Radio" at 0.74 is unchanged (out of scope).
- `eval-what-song-is-playing-in-the-kitchen` (1 fail in 5, the music agent
  calling `play_music` for a "what's playing" question): not M46's; a
  leftover.
- The 6 bench rows that didn't play are model-argument flaps outside the
  genre path (two reruns each played or failed as in m45-post): no work.
