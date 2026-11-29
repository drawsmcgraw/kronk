# Music that knows the household

Shipped 2026-10-21. Plan: `docs/plans/MUSIC_TASTE_AGENT_PLAN.md`. Trigger:
`docs/incidents/INVESTIGATION_2026-10-19_ytmusic_album_misses.md` and "play
some chill music" playing an album literally named "Some Chill Music".

Kronk's music path used to be a translator: one utterance became one literal
`music_assistant.play_media(media_id=<string>)`. Now a named request is
resolved before it plays, a genre request is a pick from what this household
listens to, and Kronk learns from what happens to its picks.

## What it does

- **Named requests survive misspelling and STT.** "Destiny Waving by Ulrich
  Schnauss" plays the album *Destiny Waiving* and says its real name; "DJ
  Kicks by Kuru Dorf Meister" plays Kruder & Dorfmeister; "Hotel Costes 3
  from Atlas" plays *Hôtel Costes 3*, not *Hôtel Costes* or *… 6*.
- **Provider hints are understood, not searched for.** "… on YouTube Music",
  "… from Pandora", "… from Atlas / the NAS" are stripped from the title and
  kept as a preference.
- **A pasted YouTube Music link plays.** Playlist, album, artist, and track
  links become MA URIs; the chat UI routes them to music, not research.
- **Genre requests are Kronk's pick.** "Play some deep house", "something
  chill", "jazz", "play some music" → Kronk picks from the household's own
  artists tagged with the genre, its own stations, then YouTube Music /
  Pandora genre playlists, plays it, and says what it chose: "Now playing
  Massive Attack, for trip hop, on the Kitchen speaker."
- **"Not that" / "something else"** plays the next pick from the same list,
  instantly, and counts against the rejected one.
- **Told preferences.** "We love X", "never play X", "forget that we love X",
  "when I say chill I mean deep house and downtempo" → saved to one file the
  operator can also edit: `data/music_taste.yaml`.
- **Voice too.** The HA music blueprint hands loose phrasings ("play some …",
  "play something …") and failed named plays to Kronk instead of failing or
  letting HA's built-in search-and-play grab them.

## How it works

### Named requests — `tool_service/music_resolve.py`

1. `normalize()` strips provider hints, splits "X by Y" at the last "by",
   and maps YouTube Music links to `ytmusic://<type>/<id>`.
2. `/music` searches MA **one media type per call** and merges (see
   gotchas), for the full text and the title alone.
3. `rank()` scores every candidate: difflib ratio on folded strings
   (accents, punctuation, "&"→"and", leading "the" removed), plus the
   space-collapsed ratio that catches split/merged words. With an artist in
   the request the score is `title × (0.75 + 0.25 × artist)` — the right
   artist can't carry the wrong title. A number in the request that the
   title lacks costs 20%. Without an artist, a non-exact match must cover
   every word of the request (each ≥ 0.85) or it's capped below the line —
   "Destiny Waving" alone does not play "Destiny Wave" by a stranger.
4. Nothing ≥ 0.75 after the first search and the request named an artist →
   stage 2 lists that artist's albums/tracks (limit 50), where a misspelled
   title usually is.
5. A winner plays by URI. Candidates found but none above the line → fail,
   naming the closest ("The closest I found was …"); no literal play, since
   MA's own search would play one of the rejected candidates
   (`docs/incidents/INVESTIGATION_2026-10-21_playlist_miss_wrong_music.md`).
   No candidates at all, or MA unreachable → the old literal play.
6. Radio: MA's exact-name lookup runs first (it can create a new Pandora
   station). On a miss, the resolver scores the radio search plus every
   library station; MA's search matches substrings, so "90s, 2000's and
   today's hits" finds nothing by search
   (`docs/incidents/INVESTIGATION_2026-10-25_pandora_station_name_miss.md`).

### Household taste — `tool_service/taste.py`

- **Told:** `data/music_taste.yaml` (`love`, `never`, `genres`, `rules`).
  Round-trip YAML (ruamel) — Kronk's writes keep the operator's comments.
  Re-read on mtime change; a broken file keeps the last good version, the
  error shows at `GET /music/taste`, and Kronk refuses to write over it.
- **Learned:** `data/music_taste.db`, rebuilt at startup when stale and
  nightly at 03:30 local. Inputs, strongest first: MA play history (500
  items, weight 0.99ⁿ by recency), Pandora stations named after an artist,
  the NAS library (weight 0.3 — operator decision). Genres come from MA's
  metadata; history artists MA has no genres for are tagged once by the
  local model (`gemma-4-e4b`, 25 per call) and cached in `tags`.
  `GET /music/taste/profile` shows the result; `POST /music/taste/rebuild`
  runs it now (~100 s cold, ~20 s with tags cached).
- **Kronk's own picks are not household taste** (sprint M23,
  `INVESTIGATION_2026-11-21_cracker_radio.md` fix 3). A no-phrase pick of
  Cracker played for hours, the history filled with Cracker, and the next
  no-phrase pick was Cracker again. The build now leaves Kronk's plays out
  of the history it learns from (`taste.kronk_pick_rows`); the rows left
  keep their order, so the household's plays weigh as if Kronk's had not
  happened. MA's history answer carries no time, player or flag, but MA
  filters on them: for each of the last 100 picks the build asks for the
  rows last played on the pick's queue inside the pick's window, and for
  the ones MA marks user-initiated (the item handed to `play_media`, sticky
  once set; tracks played out of an artist, album or station are not). The
  window opens 60 s before the pick (`PICK_LEAD_S`: a pick is recorded
  after its play is verified, MA marks the item at the start) and ends at
  the first play started on that queue after the pick, the household's or
  another pick, or 24 h after it (`PICK_WINDOW_S`, so a pick left playing
  all night is covered) (`taste._window_end`, M23 fix round 1). In MA's
  records "started" means stamped: MA writes a track's row when its play
  ends or is cut short, and a station's or playlist's when it starts, so
  the window ends when the first item the household started after the
  pick finishes its first play or is cut short (or, for a station or
  playlist, starts). Starts count from 5 s after the pick's recorded
  second (`PICK_START_MARGIN_S`, M23 fix round 2): the track the pick
  replaced is stamped when MA sees the new item, about when the pick is
  verified and recorded, and read as a start it closed the window at once
  and handed the whole pick to the profile. MA records no item played
  under 5 s, so no track started after the pick is stamped sooner; the
  nearest real start after a pick is a station 5.6 s after it (the
  2026-11-08 bench). A station or playlist started inside the margin is
  missed. A start is
  a user-initiated row last played after the margin, except artist rows
  (every track's credit moves its artists' rows), tracks credited to the
  picked artist (a sticky flag the pick replayed), and the pick's own item
  at its own start; a station or playlist row moves only when it is
  started again, so the picked one asked for again later is a start. MA's
  answer carries no time, so the first start is found by bisecting
  `played_after_timestamp` to the second (about 20 reads for a pick with a
  start after it, about 200 a night). A row in the window that the
  household did not start is Kronk's when it is the picked artist's (the
  artist itself, or a track or album credited to it) or the picked station
  or playlist itself; rows after the window are the household's, tracks
  included. The queue is the player's `active_queue` at the pick
  (`picks.queue`, since M23); picks recorded before it have none and are
  read on every queue, so a start on any queue ends their window.
  What it cannot tell: a request by name for the very artist Kronk picked,
  on the same speaker, with nothing else started in between, within the
  day (one artist row for both, moved by every track); a track the
  household once asked for by name and the pick replayed (sticky flag: it
  counts, but does not end the window); a track of the picked artist asked
  for by name during the pick (it counts; its artist credit stays Kronk's);
  household tracks of the picked artist that ended in the 60 s before a
  pick, and a pick whose play took over 60 s to verify (its artist row
  falls before the lead, `docs/sprint/M23-e2e.md` finding 6); the tracks a
  picked station or playlist played (their artists are anyone's; only the
  station or playlist row is left out); and a row played again after the
  window, which counts again (MA keeps only the last play). Feedback
  (thumbs, skips, stops, "not that", listened) is untouched and still
  applies.
  An MA that fails the pick reads raises and the build keeps the old
  profile; an MA that answers them empty is read as "no rows", and
  `kronk_pick_items` in `last_build` is then 0 while picks exist: that
  count is the only sign (`M23-e2e.md` finding 7).
  Recomputed on a copy of the real data, 2026-11-21: 14 rows left out
  (ten Cracker tracks and the Cracker artist row from picks 18 and 19,
  three playlists from picks 14 to 16; the station of pick 13 counts, as
  it was asked for by name after the pick); Cracker went from 4.10 (top)
  to 1.90 (third), behind Pink Floyd 4.30 and Fatboy Slim 2.55
  (`docs/sprint/M23-build.md`, `docs/sprint/M23-fix1.md`).
- **Corrected:** feedback only on Kronk's own picks — a watcher polls the
  speaker every 10 s: skipped inside 30 s −0.5, stopped inside 60 s −0.5,
  still playing at 10 minutes +0.3; "not that" −1.0. First outcome wins.
  Pandora thumbs add ±0.5 to the artist.

### Genre requests

`play_music(kind="genre")`, or any untyped query that is a known genre
(built-in list + every genre in the profile + the file's `genres` words):

1. The phrase is cleaned ("some deep house music" → "deep house") and mapped
   through the file's `genres` table. No phrase ("play some music") → the
   first matching `rules` entry, else the top of the profile.
   **The stripped-request guard (sprint M23, fix 2) is built and off.**
   "Play right here, right now, bud. That boy's slow." reached `/music` as
   "music" after the coordinator's rewrite; a query with no phrase is
   "play some music", and the kitchen got the top of the profile. The
   guard reads the sentence the user spoke (`MusicRequest.said`,
   `taste.said_request`) and refuses when it names something else. Both
   end-to-end tests found it refusing ordinary requests ("play some music,
   thank you" in `docs/sprint/M23-e2e.md`; "play whatever's good", "play
   what I like" in `M23-e2e2.md`): a word rule has a long tail, and a wrong
   refusal costs more than a wrong pick now that fix 1 keeps the old queue
   from coming back and fix 3 keeps the pick from feeding itself. So it
   sits behind `stripped_request.refuse` in `music.yaml`, false in the
   shipped defaults and when the key is absent (production's live file has
   no such key). Off, `/music` never reads the sentence for this: every
   no-phrase request picks exactly as with no sentence (`tests/test_music_stripped.py`:
   the 342 sentences of `tests/fixtures/music_generic_sentences.txt`, the
   two captures, and the second tester's 314 in
   `tests/fixtures/music_generic_sentences_e2e2.txt`). To turn it on, set
   `stripped_request: {refuse: true}` on `/settings` (or in the live
   directory, then `scripts/config_reload.sh`); try it on dev first.
   With it on, the guard refuses
   only a sentence that holds no word meaning music in general, anywhere
   in it: any word starting with "music", or something, anything,
   everything, whatever, stuff, song(s), tune(s), track(s), jam(s), mix,
   playlist(s), radio, station, album(s), record(s), library, sounds,
   vibes, noise, favorites/favourites, usual, more, again
   (`taste.SAID_MUSIC_WORDS`), also with an apostrophe suffix
   ("whatever's good"); that, it, this or one right after the
   request verb ("play it", "play that again"; elsewhere they are
   chatter: "That boy's slow."; "it's" is not "it"); "some" with only
   filler after it ("play some"); a request verb with only filler after it
   ("Play."); "surprise me". A room or speaker named at the end ("in the
   Kitchen", "on the Kitchen speaker") is dropped first for the last two
   rules, as the M11 parser drops it, so "Play in the Kitchen" is a bare
   verb. Then `/music` answers 422 "I didn't catch what to play." plus "The
   closest I found was …" when the resolver, given the words after the
   verb with the room and provider stripped, finds a match above
   `resolver.hint_min_score`; nothing plays or is recorded. Through the
   orchestrator it is spoken as tool_service wrote it, without "I
   couldn't play that." (`agents.STRIPPED_REFUSAL`). No sentence
   (`/music/voice`, a shim turn with no words of its own) or no request
   verb (play, put on, throw on, listen to, shuffle, queue up, spin) keeps
   today's pick. Fix round 1 turned the test round: a list of filler words
   ("play some music, thank you", "… tonight", "… buddy") cannot be
   closed, and the first cut refused 55 of the end-to-end tester's 305
   generic sentences. What it cannot tell: a stripped request whose
   sentence also holds a word for music ("play the song right here right
   now", "play something by Orbital") gets the pick it got before M23; a
   genre the model dropped ("play some jazz" sent as "music") is refused,
   not played as jazz; "Play some muse sick." (no word for music left) is
   refused; of the second tester's 314, 104 are still refused with the
   guard on (107 before the two repairs of fix round 2): they hold no
   listed word ("play what I like", "play some beats", "play some hip
   hop" sent as "music"). Tests (guard on):
   `tests/test_music_stripped.py`, with the 342 generic
   sentences (each picks exactly as with no sentence but that one), both
   captures refused, the known misses, and one test per listed word.
2. Candidates: profile artists with a matching genre (score + feedback, +2
   for `love`, `never` excluded), our own stations named for the genre, and
   MA search playlists/stations whose *name* carries the genre (base
   0.25–0.28, below anything the household owns; a Pandora `seed:` station
   0.15 — playing it would create a station). The phrase and the first
   expansion term are searched, one search per type (four searches).
3. One of the top three plays, weighted by score; the ranked list is kept
   per speaker for three hours for "not that". A pick that won't start falls
   to the next. With a service named, the top three are that service's
   (below); otherwise they are the household's own when it has any, so a
   search result plays first only when the household has nothing for the
   phrase. M46's dev check found the gap: with one household item left
   after the strict match, "play some anime pop" drew a stranger's "anime
   pop" playlist (0.25) over Anime Pop Radio (1.00) one time in three.
4. Artist picks play the artist's own tracks, shuffled (see latency); an
   artist with a household station seeded on it plays that station.

The rules in steps 1–4 below are work item M46
(`docs/sprint/M46-criteria.md`, its rulings, and
`docs/incidents/INVESTIGATION_2026-11-29_chillhop_queue_end.md`):
"Search YouTube Music for some chill hop" played two library tracks by
Tosca and stopped, because "chill" inside "chill hop" took the household's
meaning of chill, the playlist filter didn't fold "lofi"/"lo fi", and the
named service was dropped.

#### How a phrase expands (`taste.genre_terms`)

The terms are the phrase first, then the household's meaning of it. A
mapped word (`genres` in the taste file) applies when the phrase is the
word, or holds the word anywhere except inside a longer genre of the
vocabulary that the phrase also holds. The vocabulary is `BUILTIN_GENRES`
(which gained `chill hop`, `chillhop`, `lofi hip hop`, `jazz hop`), the
mapped words, and every learned tag. With `chill: [deep house, downtempo]`:
"chill", "deep chill", "deep house chill" and "deep chill house" expand;
"chill hop", "lo fi chill hop", "chill hop beats" do not. The phrase comes
first because only the first two terms are searched: before M46 "chill
hop" searched "deep house" and "downtempo" and never "chill hop".

#### How names match, and the fold (`taste.carries`)

One match function serves artist tags, household station names and
search result names. Both sides are folded (`music_resolve.fold`: case,
accents, punctuation) and split into words, and each pair of adjacent
words is also joined, so "lofi" = "lo-fi" = "lo fi", "chillhop" = "chill
hop", "trip-hop" = "triphop" = "trip hop", and "pop" never matches inside
"hiphop". A name *carries* a phrase when every word of the phrase is in
the name, alone or joined with its neighbour; order is free ("Best
J-pop/Anime Songs" carries "anime pop").

- **Artist tags and result names are strict:** the tag or name carries
  the whole term. A broader tag no longer matches a narrower phrase:
  "pop" is not "anime pop" (it played Sublime, 2026-11-08), and "house"
  is not "deep house" (decided in M46: 53 house artists here, Fantastic
  Plastic Machine among them; Deep House Radio and the 10 deep house
  artists stay). A narrower tag still serves a broader request: a "deep
  house" artist matches "house".
- **Household stations match either way round** (`taste.station_matches`):
  the station carries the term, or the term carries the station's name
  without "Radio". A station is the household's own and named on purpose,
  so "japanese city pop" still reaches City Pop Radio (pick 11, listened),
  and "lo fi", "lofi" and "lo fi chill hop" reach Lo-Fi Chill Radio ahead
  of search results (intended, ruling 2d).
- The 10 YouTube Music names MA returns for "lo fi chill hop" and the 10
  for "chill hop" all pass (`tests/fixtures/m46/result_names.json`; before
  M46, 1 and 3).

Artists matched through the household's own expansion keep their place:
search results still rank below anything the household has played or
owns (the 2026-10-21 decision, `taste.py` `PLAYLIST_BASE`). A mapped word
never hands the pick to search results unless a service is named.

#### A named service (`taste.named_service`, `taste.rank`)

The service comes from the query's own hint ("… on YouTube Music",
`normalize` → `Query.provider`), else from the user's sentence (`said`):
only the sentence that holds the request (the first that carries the
phrase, else the first with a request verb), never a whole transcript.
Both read `music_resolve._PROVIDERS`, the one table: YouTube Music / YT
Music / YouTube → `ytmusic`, Pandora, Spotify, Atlas / the NAS / my
library → `filesystem_local`. Code reads it; the model passes no provider
(tenet 5).

With a service named, its playlists and stations lead in their own score
order, and `choose` picks from the top three of them; for "my library",
the library artists lead. Everything else follows in score order. A
search result's provider is its MA provider, or for a household item
(provider `library`) the domain in its `provider_mappings` ("Anime Pop
Radio" → `pandora`). Household stations count as Pandora: all 50 are,
stored with provider `library`. A Pandora `seed:` result never leads,
even when Pandora is named (it would create a station); none came back
from MA 2.11.0b11 in M46's 32 recorded searches. A service with nothing
here (Spotify: no account; or no result that carries the phrase) plays the
best other pick, and the reply says so: "Nothing on Spotify here; playing
De-Phazz, for jazz, on the Kitchen speaker."

#### Station-seeded artists (`taste.local_genre_picks`)

An artist with a household Pandora station seeded on it (`artists.station`
= 1, 18 artists in this house: Tosca, Soulfood, Kruder & Dorfmeister,
Pink Floyd, …) plays that station instead of its own library tracks. Tosca
had two library tracks; the queue held ten minutes and ended. The pick
keeps the artist's score and feedback key, so the ranking and what the
household teaches it stay with the artist; it is announced by the
station's name ("Tosca Radio"). Other artists play as before, and MA's
Don't Stop The Music (on for the three puck queues since 2026-11-29)
refills a short queue. A saved Pandora station starts about as fast as a
plain artist play: production's radio plays from 2026-11-17 to 2026-11-29
that reached playing (n = 16, `music_stages.py report`, radio rows) took
1.24 s p50 for the play call (0.68–4.46 s) and 1.71 s p50 from the call to
playing (1.09–5.47 s), against 11.3 s for MA artist radio. What it cannot
tell: under "from my library" a station-seeded library artist plays its
Pandora station, so it does not lead there.

#### Telemetry, the dry run, and the replay test

The `music.genre_plan` span carries `music.phrase` and `music.terms`
(text: only with text recording on), `music.provider_named`,
`music.provider_miss`, and the first pick's `music.first_kind`,
`music.first_provider` and `music.first_source` (`taste`, `search` or
`seed`). Under `MUSIC_DRY_RUN` the answer's `pick` carries `provider`,
`source`, `terms` and `named`, and the `music.dry_run` span carries
`music.pick_kind` and `music.pick_provider`; `music_stages.py bench`
compares those with a corpus row's `expect.pick` (`pick_ok`, and
`expect_pick` counts in the summary).

`tests/test_m46_genre_match.py::test_replay_of_production_phrases` runs
every distinct phrase of production's `picks` (10, from 13 picks) and the
13 `m45-post` genre rows through the genre plan against a fixture copy of
the production taste rows they touch and MA search results recorded
read-only (`tests/fixtures/m46/replay.json`), with choose's random first
replaced by the rank order. It holds the ranking before M46 (recorded) and
the expected one now, and prints the top three of both per phrase
(`./scripts/run_tests.sh tests/test_m46_genre_match.py -s -k replay`). A
change to the matching or ranking that moves a top three fails it, and the
new list is a ruling, not a fixture refresh.

### Voice — `ha/blueprints/mass_assist_kronk.yaml` change 9

Conversation triggers outrank HA's built-in intents, so the blueprint now
owns "play/put on some {x}", "play something {x}", "play some music".
Those, and a failed play of a named album/track/artist/playlist (MA
rejected the words), go to Kronk with `conversation.process`
(`conversation.ollama_conversation`). That call can't carry the device id,
so when no target was spoken the blueprint appends the satellite's room
("… in the Kitchen") when the room's only MA player is the satellite's own,
else the own player ("… on the kitchen voice pe ma"), else, with no own
player, the room if it holds an MA player ("… in the Office"), else nothing
(change 14, 2026-11-21; it wrote the room whether or not it held a player
until then: `voice-music-control.md`, "The hand-off to Kronk"). Radio misses stay a fast failure (change 8).

## Latency (measured 2026-10-21, basement Voice PE)

| Path | Time |
|---|---|
| Named, clear winner (fresh search) | +1–1.5 s over the old literal play |
| Named, stage 2 (misspelled title) | +~0.1–1.5 s more |
| Genre pick → playing (tool_service) | 5–9 s |
| Voice, loose phrasing via blueprint → Kronk | 7.6–8.1 s end to end |
| Voice, misspelled album via blueprint → Kronk | 8.1 s |
| Artist start: plain / artist radio | 1.0 s / 11.3 s |
| Saved Pandora station: play call / call to playing (production, 2026-11-17 to 11-29, n = 16) | 1.24 s / 1.71 s p50 |

## Gotchas

- **MA syncs YouTube Music playlists every 12 hours.** A playlist made
  today isn't in the library, and MA's search only reaches public
  playlists. It fails now instead of playing a stranger's playlist; a
  manual sync (`music/sync`, playlist, the ytmusic instance) fixes it.

- **MA shares one `limit` across a combined search.** "Ulrich Schnauss" as
  album+track, limit 50 → 7 albums, 49 tracks, and no *Destiny Waiving*;
  playlist+radio for "deep house" returned only the radio. Every search
  here is one type per call.
- **MA play history has no timestamps and no player** in its answer
  (one row per item, its last play). No learned room/time patterns;
  `rules` in the file cover that. MA does filter on them
  (`queue_id`, `played_after_timestamp`, `user_initiated_only` on
  `music/recently_played_items`), which is how Kronk's picks are left out.
- **`stop` in an HA script discards the conversation response set before
  it** — Assist said "Done". The blueprint nests its own path under
  `else` instead.
- **Artist radio is slow to start** (11.3 s vs 1.0 s). Default is the
  artist's own tracks, shuffled; `MUSIC_GENRE_ARTIST_RADIO=1` switches.
- **Shuffle jumps tracks** — the watcher reads the title *after* the shuffle,
  or it scores Kronk's own jump as a skip.
- **Badly tagged NAS files look like artists** ("00", "[02] Memories
  Erased…"). Names that are a bare number or start with a track number are
  dropped from the profile.
- **Testing pollutes taste.** Every live genre test records picks and
  feedback. Clear them after (`DELETE FROM picks; DELETE FROM feedback;`
  in `data/music_taste.db`).
- **tool_service is published on `127.0.0.1:8003`** for a future HA
  `rest_command` (`ha/rest_command.yaml`, endpoint `/music/voice`). Not in
  use: loading `rest_command` the first time needs an HA restart. It would
  carry the device id and skip the LLM hop (~4–5 s faster on voice).

## Blog hooks

- "Some Chill Music": a literal pipeline isn't an assistant. The fix wasn't
  a smarter model; it was giving the model a household to reason about.
- Learned vs told vs corrected — three ways a house teaches its DJ, and why
  only Kronk's own guesses get scored.
- "Waving" vs "Waiving": speech-to-text can never fix a homophone; scoring
  against what exists can.
- The combined-search trap: one shared limit across types quietly hid the
  album we were looking for.
- Latency vs taste: artist radio was the better mix and 10 seconds too slow.
- "Chill hop" is not chill: a household's word for a mood rewrote a genre
  that happens to contain it, and the fix was a vocabulary rule, not a
  prompt.
- "lofi", "lo-fi", "lo fi": ten playlists named for exactly what was
  asked, and the filter passed one. Joining adjacent words is the whole
  fold.
