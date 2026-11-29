# M46 design review: genre requests play what was asked

Reviewer: design review agent, 2026-11-29. Read: `docs/sprint/M46-criteria.md`,
`docs/incidents/INVESTIGATION_2026-11-29_chillhop_queue_end.md`, the genre path
in `tool_service/taste.py` and `tool_service/main.py`, `music_resolve.fold` and
`_PROVIDERS`, `config/music.yaml`, `config_loader.Music`, `docs/features/music-taste.md`,
`tests/test_music_taste.py`, `tests/test_voice_corpus.py`, `scripts/music_stages.py`
and `docs/bench/music_stages_2026-11-29_m45-post.json`.

Evidence: production `music_taste.db` and `music_taste.yaml`, read-only, run
through the production `taste` functions inside `kronk-tool_service-1`; five MA
read-only searches (playlist + radio each): "chill hop", "lo fi chill hop",
"anime pop", "jazz", "deep house chill". Nothing was played and no Kronk route
was called.

Household data that matters below:

- 1504 artists, 1481 library. Whole-tag counts: jazz 101, pop 147, trip hop 24,
  deep house 10, house 53, downtempo 34, chillout 8, hip hop 19 (+ hip-hop 9).
  No artist is tagged chill hop, chillhop, lofi, lo fi, lo-fi, anime or city pop.
- 50 household stations, all Pandora, all stored with `provider` `library`.
  They include Anime Pop Radio, City Pop Radio, Deep House Radio, Downtempo
  Radio, Lo-Fi Chill Radio, Trip Hop Radio and Coffee House Radio.
- The 1.30 artists that won the chill hop requests (Tosca, Soulfood, Kruder &
  Dorfmeister), plus The Avalanches and Cracker, score 1.0 for a Pandora
  station seeded on them and 0.3 for being in the library. Their play history
  is 0.
- Taste map: `chill: [deep house, downtempo]`.

## 1. Criteria that can't be checked as written, or contradict

**1a. The phrase isn't always searched, and scope 4 needs it to be.**
`main.py:2075` `GENRE_SEARCH_TERMS = 2` and `main.py:2121-2122` search
`terms[:2]`. `genre_terms` puts the expansion first and the phrase last
(`taste.py:900-912`). Before the fix, "chill hop" searched "deep house" and
"downtempo" and never "chill hop". The investigation's eight playlists came
from a by-hand search the code never made. After scope 1 this still happens
for every expanded phrase ("deep chill", "chill", "deep house chill"), so no
"playlist whose name carries the phrase" exists for scope 4 to rank.
*Change:* add to scope 1: the phrase is always searched first, then the
first expansion term (still two terms, four searches, same latency).

**1b. Pass criterion 1's "8 YouTube Music playlist names of the investigation"
aren't in the repo.** The investigation quotes four spellings, not the eight
names, and searched "lofi chillhop", which isn't what the code searches.
*Change:* the fixture is the result names for the folded phrase the code
actually searches. Captured today:

- `lo fi chill hop`: "📚 Lofi / Chill Hop / Study Beats", "Lo-fi Chillhop",
  "Lo-Fi / Chillhop Music", "Lofi Chillhop Lounge", "Japanese Lofi Hip Hop 🌸️☯︎
  asian / japanese lofi & chillhop Mix🌸️by LOFI MMMO", "LoFi Chillhop",
  "Lofi/Chillhop", "Lofi / Chill Hop", "Lo-Fi / Chillhop / Jazzhop",
  "Chill hop & lo-fi".
- `chill hop`: "Chill hop" (×3), "Chill Hop" (×2), "Chill Hop Malayalam Songs",
  "Chill with Chillhop", "Chill hop essentials", "Chill-Hop", "Chill Hop Playlist".

Today's filter (`taste.py:1019`) passes 1 of 10 for `lo fi chill hop` and 3 of
10 for `chill hop` against the first list, and 9 of 10 of the second list for
`chill hop`.

**1c. Layer one can't check a pick, and the two "Search …" rows are parser
xfails.** Layer one (`tests/test_voice_corpus.py:205-222`, `corpus_check.py`)
compares the M11 parser's reading (kind, name, provider) and calls no MA. The
existing row `inc-0930-search-deep-house-ytm` is `xfail.parser` because the
parser reads a sentence that starts with "Search" as not music. The two new
rows will be the same. The corpus `provider` field is also "the provider the
sentence named", in the corpus's own words (`youtube_music`,
`test_voice_corpus.py:46`), not the pick's MA domain (`ytmusic`).
The bench verdict (`scripts/music_stages.py:614-628`) gives every genre row
the verdict `genre` and never reads the pick.
*Change:* scope 8 adds an `expect.pick: {kind, provider}` field. The bench
compares it against new `music.pick_kind` and `music.pick_provider`
attributes on the `music.dry_run` span (`main.py:1244-1253`; the dry-run `pick`
at `main.py:2169` carries no provider today). Layer one checks only the
parse, xfail where the parser already fails. The pick itself is pass criterion
1's stubbed unit test.

**1d. "Ranks first" is random.** `choose` (`taste.py:1029-1043`) plays one of
the top three, weighted by score, and the dry run reports that random first
(`main.py:2163`). One YTM playlist at the top with two artists close behind
comes out first about a third of the time.
*Change:* unit tests assert on the ranked list or pass a seeded `rng`. Scope 5
says that with a named service, `choose`'s top three come from that service's
picks when it has any. Pass criterion 3 then holds every run.

**1e. "play City Pop radio" doesn't test the genre path.** `radio_name(said)`
(`main.py:1666`) sends it down the named radio path. The genre request that
relies on today's matching is pick 11, "japanese city pop" → City Pop Radio
(listened). It matched only because "city pop" is a subset of the phrase
(`taste.py:897`), the rule scope 2 removes (see 3).
*Change:* replace it in pass criterion 3 with "play some japanese city pop".
Add "play some deep house chill music" (see 2a).

**1f. The latency line.** "Nothing slower than 100 ms at p50 on
`music.genre_plan`" holds today on dev with warm searches: 27-69 ms, `m45-post`.
A per-artist MA library read at plan time could break it, and live cold
searches aren't measured. *Change:* "p50 within 20 ms of `m45-post` on the
same rows".

## 2. Cases the scope leaves undecided

**2a. How code knows "chill hop" is a genre of its own.** Scope 1 gives
examples, not a rule. "chill hop" is in no vocabulary today: not in
`BUILTIN_GENRES` (`taste.py:762-768`) and on no tag. Read literally ("modifiers
that are not genre words"), "deep house chill" (a corpus row, `m11-some-deep-house-chill`)
and "deep chill house" stop expanding, because "deep house" and "house" are
genre words. No artist carries those phrases whole, and 0 of 10 YTM results for
"deep house chill" do (today: 1 of 10). The request would lose the household's
deep house artists and Deep House Radio.
*Proposed rule:* add `chill hop`, `chillhop`, `lofi hip hop` and `jazz hop` to
`BUILTIN_GENRES`. A mapped word in a phrase expands unless it sits inside a
longer vocabulary genre in that phrase. Then "chill hop", "lo fi chill hop"
and "chill hop beats" don't expand, and "deep chill", "deep house chill" and
"deep chill house" still do.

**2b. Scope 2 has three callers, not one.** `term_matches` decides artist tags
(`taste.py:972`), household station names (`taste.py:984`) and, with an
extra subset test, provider result names (`taste.py:1019`). Scope 2 talks
only about tags.
*Decide:* the station rule. Strict, it loses "japanese city pop" → City Pop
Radio (listened, pick 11). Subset kept for stations, it keeps that pick, but
"lo fi chill hop" then matches Lo-Fi Chill Radio. Recommendation: household
stations keep the subset match. A station is the household's own and is
named on purpose, so a broad station name isn't the "pop" tag fault.

**2c. A phrase that is both a mapping key and a provider genre** ("chill"). The
taste file says "Anything here beats what Kronk learns". Scope 4 asks whether
artists "carry the phrase itself", and for "chill" 1 artist does. Is the
household's meaning then kept (90 downtempo/deep house artists) or not?
*Change:* for ranking, artists matched by the household's own expansion count
as carrying the phrase. A mapped word never hands the pick to search results
unless a service is named.

**2d. "lo fi" / "lofi" alone.** Today "lo fi" → Lo-Fi Chill Radio (household
Pandora, 1.00), and "lofi" → no picks. With the fold, both reach Lo-Fi Chill
Radio ahead of YTM. State it as intended; it's the household's station.

**2e. A named service the household has no account for.** `_PROVIDERS`
(`music_resolve.py:51-56`) knows Spotify and the NAS. Scope 5 lists only
YTM/YouTube/Pandora. *Change:* reuse `_PROVIDERS` (one table, not a second
regex). A service with no MA provider, or no results, plays the best other
pick, and the reply says so ("Nothing on Spotify here; playing …"). Today's
reply names the pick, not the service, so "as today" hides the fallback
(tenet 7). "On my library / the NAS" puts library artists first.

**2f. Pandora is invisible as a provider.** Search returns household Pandora
stations as `provider: library` with `provider_mappings` `['pandora']` ("Anime
Pop Radio", `item_id` 253). The `stations` table stores `library` for all 50.
`provider_genre_picks` keeps only `provider.split("--")[0]` (`taste.py:1021`).
"Pandora" as written would match nothing. *Change:* scope 5 reads the provider
from `provider_mappings` for search results, and treats household `stations`
rows as Pandora (they all are) or stores the mapping at build time.

**2g. Pandora `seed:` stations.** `SEED_BASE` (`taste.py:1001`) items create a
station on the account when played. Under "Pandora named → Pandora first, in
own score order" they'd rank above library artists. None appeared in today's
five searches, and production MA is stock 2.11.0b11 with create-station
dropped. *Change:* a seed stays last even when Pandora is named, and the
build checks whether seeds still occur at all (if not, say so and leave the
code).

**2h. `said` missing.** `/music/voice` (the blueprint hand-off, `main.py:1929`)
and direct callers build `MusicRequest` without `said`. The orchestrator sets
it on every chat and shim path (`orchestrator/tools.py:909-911`). The query's
own hint ("X on YouTube Music") is already parsed into `nq.provider` by
`normalize` (`music_resolve.py:185-192`), and the genre path ignores it.
*Change:* named service = `nq.provider`, else `said`. Read `said` only in the
segment that holds the request (`said` can be a whole messy transcript, M14).

**2i. The thin-artist count has no cheap correct source today.** The taste DB
holds `library` 0/1, not a track count (`_SCHEMA`, `taste.py:327-334`; the
fixed 9-column insert, `taste.py:557`). Dev reads production's taste DB
read-only with the build off (`docker-compose.yml:391-393`,
`MUSIC_TASTE_ENABLED=0`). A new DB column can't be seen on dev until
production's first nightly build after the deploy, so pass criterion 3 can't
show the drop on dev. Parov Stelar, the second jazz pick on `m45-post`, has
`library` 0 under a `library://` URI. 23 history artists have `library` 0. A
rule that counts "library tracks" would drop the household's most-played
non-library artists.
*Change:* the rule applies only to `library` = 1 artists. The build states
the source. If it's an MA read at plan time, at most the top three plus
`GENRE_TRIES` artists, inside 1f's budget. See 4b for a cheaper path.

**2j. What the dry run reports.** It reports `choose`'s random first,
`{label, phrase, kind}`, with no provider and no terms. *Change:* add
`provider` to the dry-run `pick` and to the span (1c). The span from scope 7
carries the terms and the named provider.

## 3. Does scope 4 change picks that work today

Run through production's data: after scopes 1-3, the three corpus sentences
match **no** library artist. "chill hop" and "lo fi chill hop" carry zero
artists and no household station, so YTM playlists are the only picks.
"anime pop" loses the 147 "pop" artists (The Weeknd 1.12 led), and the
household's Anime Pop Radio (1.00) wins. **None of the three needs the
ranking change.**

Scope 4 bites only where artists match through an expansion and not the
phrase. In this house that's the mapped word: "chill", "deep chill", "deep
house chill" and "deep chill house" if they keep expanding (2a). There
the household said what it means, and scope 4 would put stranger playlists
above that meaning. That contradicts the taste file's own rule and the
2026-10-21 decision recorded at `taste.py:995-998` (search results below
household items, after a stranger's YTM playlist won "deep house").

Picks that work today and change under scopes 1-6 combined (expected; the
coordinator rules on each):

| phrase | today | after |
|---|---|---|
| japanese city pop (pick 11, listened) | City Pop Radio | lost if 2b goes strict |
| deep house chill (`m11-some-deep-house-chill`) | Kruder & Dorfmeister | lost if 2a goes literal |
| "Search … YouTube Music … deep chill house" and two other `m45-post` rows naming YTM | Massive Attack & Mad Professor / K&D | YTM playlist (scope 5, intended) |
| jazz / trip hop / deep house / electronic | library artists, Deep House Radio | unchanged by 1-5; scope 6 may drop station-seeded artists such as K&D if they're thin |

**Cheapest guard:** a pure replay test. Every distinct phrase in `picks`
(13) and the 13 `m45-post` genre rows, run through old and new
`genre_terms` → `local_genre_picks` + `provider_genre_picks` → ranked list
(no `choose`), against a fixture copy of the taste rows they touch and
recorded search results. The test prints the top three before and after.
No MA, no sockets, deterministic. It replaces the bench's "which picks
changed" step, which today can't tell: the bench never records the pick (1c).

## 4. A simpler design

**4a. Drop scope 4.** Scopes 1-3 fix all three corpus sentences, and scope 5
covers "I asked for YouTube Music". Scope 4 only moves picks for the
household's mapped words, where it's wrong (3). With it gone, the review's
"split only if the ranking change needs its own measurement" question goes
away, and so does the weight tuning. Keep the constants and their comment.

**4b. Thin artists: play the artist's station when the household has one.**
The two wrong picks, and K&D, The Avalanches and Cracker, score 1.30 only
because a household Pandora station is seeded on them (`station` = 1, 18
artists). An artist pick with `station` = 1 plays that station: an existing
station, no count, no MA read, no schema change, testable on dev today. Only
library artists with no station need the count, and that can wait for a real
case: Don't Stop The Music now catches a short queue on the pucks. The start
time of a Pandora station from a genre pick needs one dev measurement first
(tenet 12; the 11.3 s figure is MA artist radio, not a saved station).

**4c. One provider reader.** Use `music_resolve._PROVIDERS` and the existing
`nq.provider` before any new parse of `said` (2e, 2h).

**4d. One match function with the fold inside it.** The fold: tokens after
`music_resolve.fold`, plus each pair of adjacent tokens joined, compared as
sets. "lofi" ≈ "lo fi", "chillhop" ≈ "chill hop", and "pop" never matches
inside "hiphop". Results with today's names: an ordered match of consecutive
whole tokens passes 8 of 10 for `lo fi chill hop` and 10 of 10 for `chill hop`.
For `anime pop` it passes 6 of 10, against today's 7, because order and
contiguity cost "Best J-pop/Anime Songs". The set form keeps order-free
matches. Either way one function serves tags, stations and result names, so
`taste.py:1019`'s second test goes.
