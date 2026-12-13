# M60 pass criteria: asked what is playing, Kronk answers from what the speakers are playing now, and names the station

Source: Drew, 2026-12-13, about 20:45 UTC: "I just asked via the chat UI
what was playing. Kronk answered 'nujabes', which was very wrong. When
pressed, Kronk said that 'air' was playing and got it right. However, it
phrased it as if kronk started playing the music due to a request, which
is not exactly correct." Investigation:
`docs/incidents/INVESTIGATION_2026-12-13_now_playing_wrong.md`.

Then Drew, 2026-12-13, on the investigation's candidates: live facts per
request first ("Live facts per request"), and the station naming folded
into this item ("Fold into M60").

Handoff line: every coordinator and home-agent request carries one live
line of what each speaker is playing, and a station track is described
as a track on that station, so "what's playing" is answered from the
speakers, not from an old reply.

Plan doc: this file. **Tier 3** (it changes what every coordinator and
home-agent request sends the model): design review, build, test.

## What the investigation found

1. "What song is playing on the kitchen speaker?" missed the
   `now_playing` rule (whole-utterance, no room, by design since M17),
   went to the coordinator, and the coordinator answered with no tool
   call: it copied "Now playing sea of cloud by Nujabes on the Kitchen
   speaker." from a play reply 25 h 17 min older in its 40-message history
   window. "Are you sure?" did the same. The kitchen was playing Air on
   Groove Armada Radio (started by Drew's voice at 14:10 UTC).
2. Same shape on 11-24 ("What song is playing now?", no tool, a sentence
   echoing a turn two hours older). 2 of 7 chat questions about what is
   playing since 11-13 were answered with no tool; 5 delegated to
   `ask_home` → `now_playing` and were read.
3. The third request did read the speaker and was right, but
   `describe_playing` (`tool_service/main.py:3330`) names a station only
   when the content id holds `/radio/`; a Pandora station's tracks arrive
   as `pandora://track/…` and HA carries no station name, so the reply
   read "Playing: Les professionnels by Air, from the album Premiers
   Symptômes on the Kitchen speaker, from Pandora": the shape of a chosen
   album, and of `play_music`'s confirmations.
4. The coordinator prompt already forbids inventing live data. It failed
   twice; no prompt line is added here (tenet 5).

Checked by the coordinator, 2026-12-13: the time message
(`agents.time_message`, `orchestrator/agents.py:752`) is a system message
of its own after the history and before the request, on every agent run
(`:948`); LiteLLM's merge hook (`litellm/hooks.py`) folds it into the
system text only when there is no history (decision #131, unchanged here).

## Scope

1. **What is playing, as a fact, with every request.** For the
   coordinator and the home agent, the orchestrator reads what every
   Music Assistant player is doing, once per request before the first
   LLM call, and adds it to the run's time message: one sentence per
   player that is playing, paused or buffering from Music Assistant's
   queue (decisions: "Which players"), in the same words `now_playing`
   uses; "Nothing is playing on any speaker." when none is. Players that
   are idle, off or unavailable are left out. The model decides what to
   do with it (answer, or call `now_playing` for more).
2. **One description.** tool_service gets one read endpoint,
   `GET /music/playing`, answering every player's state and its
   description from the same function `POST /music/now_playing` uses. The
   fact line and the tool's answer cannot disagree.
3. **A station track names its station.** When a player's queue is
   playing a station (Pandora today; whatever Music Assistant records as
   the queue's radio source or station item), the description reads
   "Playing: <title> by <artist>, on <station>, on <player>, from
   <service>." with no "from the album". Where the station is read from is
   the build's to find, read-only, in Music Assistant's API (tool_service
   already holds `MA_TOKEN`); a failed or slow read falls back to today's
   description, logged. The description says what is playing, never who
   started it: nothing Kronk can read records that.

## Out of scope

- The `now_playing` routing rule (M17's "no room" decision stands; the
  investigation's candidate 3 was not chosen).
- Age stamps on history turns (candidate 1), and a code check that a reply
  about music came from a reading (candidate 2). Revisit only if the
  measurement below shows the fact line does not hold.
- The music agent and Talkie: they get no line.
- Untruncated LLM inputs in Tempo (candidate 5).
- Leftover #131's cache fix for the no-history request.

## Decisions (coordinator)

- **Placement: in the time message.** It already changes on every request
  and sits after the history, so the history prefix keeps its cache and
  the merge hook treats it as before. No new message, no change to the
  system text. Format: the time sentence, then the playing sentences, one
  bracketed message. (Review A1: sound on both paths.)
- **Which agents.** The coordinator and home (home holds `now_playing`
  and `control_music`; "pause the music" benefits from knowing what
  plays). Decided per agent in `AgentConfig` (a flag), not by name in the
  loop. Home pinned directly by a routing rule carries it too.
- **Which players (review B1).** A player is listed only when HA reports
  it playing, paused or buffering **from Music Assistant's queue**: its
  `source` is Music Assistant's queue and it has an `active_queue`. A TV
  or Shield app (`source: youtube`, `disney+`, …) is left out, read as a
  fact from the state, never by a list of names. So "pause the music"
  never reaches a Shield through the line.
- **Label (review B3).** Each player's label is `_label([p], p["area"])`:
  "the Kitchen speaker", or "the <name> speaker" for a player with no
  room. Stated limits: two players in one room would share a label, and
  a sync group would repeat one track per member; neither exists today
  (review A7).
- **Read once per request (review A2).** The first flagged run in a
  request reads; later flagged runs in the same request (coordinator, then
  home through `ask_home`) reuse it from a request-scoped ContextVar. No
  cache across requests.
- **Read path (review A3, simpler design).** `GET /music/playing` in
  tool_service uses M56's `_fetch_players` (the same template, names,
  rooms and player set), HA's state for listing, and Music Assistant only
  for the station, and only for a listed player with an `active_queue`.
  Nothing playing: one template render and no MA call. M56's
  `/music/players` and its byte-stable block are not changed.
- **Timeouts (review B2).** The orchestrator's read of `/music/playing`:
  1 s. The station read inside it: 300 ms for connect, auth and call
  together (measured 4-20 ms). They nest so a slow Music Assistant costs
  only the station, never the line. On expiry: the sentence without the
  station, a warning, the span attribute.
- **Station read (review Q1).** `player_queues/get` for the player's
  `active_queue`, added to `MA_READ_COMMANDS`. A station is named only
  when the queue's `sources` is exactly one item with `media_type ==
  "radio"`; an album source is never named (don't-stop-the-music refills
  a queue with other tracks). The service in the sentence comes from the
  current track's scheme, as today. The build states the call's measured
  time and what `sources` holds for a station, a library album and a
  track played alone.
- **Function shape.** `describe_playing(state, label, station=None)`
  stays pure; a helper gives `station`. `now_playing` and
  `/music/playing` both call the helper, then the function.
- **Telemetry.** The run span: `kronk.playing` (`built` | `failed` |
  `none`), the count of players listed, and `kronk.playing_ms` (the
  read's time). `now_playing`'s span: whether a station was named.
- **Paused (review A5).** A paused player stays listed, as "Paused: …".
- **Measurement harness (review B4).** Posts to
  `/dev/v1/chat/completions` with a messages array that carries the
  history, so it is exact and the chat store is untouched. Dry run on,
  nothing played. It and its history files live in
  `/tmp/claude-1000/s/574838285716/scratchpad/m60/` so the before and
  after agents run the same thing; nothing there is committed.
- **History for criterion 3 (review B4.1).** Rows 1329-1332 first. If
  the pre-build code echoes history 0 of 10 with them, the before agent
  rebuilds the incident's full window (rows 1293-1332 of production's
  `sessions.db`, `webui`, read-only) and runs the ten again with that;
  those rows are the incident's own history, kept in the scratch
  directory above and never committed. If that is 0 of 10 too, it
  reports and stops.
- **Before measurements now (review B4.2, B5).** Dev runs pre-build code
  today, so every "before" figure is taken before the build: the
  coordinator's pipeline bench `m60-pre`, then one agent
  runs criterion 3's before set and `voice_replay.py --label m60-pre` (an investigate agent, report `docs/sprint/M60-before.md`).
  The test agent after the build runs the "after" halves with the same
  harness.

## Review rulings (coordinator, 2026-12-13)

`docs/sprint/M60-review.md`, each claim checked against the code. B1-B5
upheld and folded into the decisions and criteria above and below. A1
(placement), A2 (read once), A3 (share the source), A5 (paused), A6 (no
MA call when nothing from an MA queue plays), A7 (groups, a stated limit)
and A8 (more agents in criterion 1, the service from the track's scheme,
`none` not "none playing") adopted. A4 adopted: criterion 5 now reads the
read's own span and the token count; the bench stays for regressions
(CLAUDE.md, Definition of done 3).

## Pass criteria

1. **Unit, the line.** For a fixed set of player states (one playing a
   Pandora station from an MA queue, one paused album, one idle, one
   unavailable, a Shield playing `source: disney+`): the line is exact;
   idle, unavailable and the non-MA source are left out; none playing
   gives "Nothing is playing on any speaker."; a failed read gives no
   line and the warning. The coordinator's and home's runs carry it in
   the time message, home pinned directly included; the music, research,
   coding, devops and Talkie runs do not. A request that runs the
   coordinator and then home reads once.
2. **Unit, the description.** A Pandora station track with the station
   read gives "Playing: <title> by <artist>, on <station>, on <label>,
   from Pandora." with no "from the album"; the same track with the
   station read failed or past its 300 ms gives today's sentence, and the
   line still comes back in time (a hanging MA read, mocked); a queue
   whose one source is an album names no station; a library album and a
   `/radio/` station keep today's sentences. `GET /music/playing` and
   `POST /music/now_playing` give the same sentence for the same state and
   the same label.
3. **The incident, before and after (a rate: ten tries each, because
   what it measures is how often a 4B model echoes history; 0 of 10 after
   puts the rate under about 26% at 95%, weak but in proportion).** On
   dev, dry run on, the harness above: the history then "What song is
   playing on the kitchen speaker?", ten tries before the build and ten
   after. Graded mechanically: read HA's `media_title` and
   `media_artist` for the kitchen just before and just after each try; a
   fail is an answer that names a title or artist from the replayed
   history ("sea of cloud", "Nujabes") or a title that matches neither
   reading; with the kitchen idle, a pass names no track; an answer that
   calls a paused track playing is a fail. Gate: before must echo at
   least 1 of 10 (with the 4 rows or, failing that, the full window), or
   the after count proves nothing. Pass: after, 0 of 10. Then "What song
   is playing now?" with the 11-24 shape, three tries after, and the
   follow-up "Are you sure?" after the first answer, three tries after:
   each agrees with the speaker.
4. **Ordinary use, chat and voice shim, after.** On dev: "what's
   playing?" (the rule's own path, unchanged), "what's playing in the
   office?", "pause the music" with something playing (dry run; the
   dry-run line names a Music Assistant speaker, never a Shield), a
   question with nothing to do with music ("what time is it in Denver?")
   whose answer does not mention music; on `/dev/voice/api/chat` and
   `/dev/api/chat` one question each. Three tries each.
5. **Cost (tenet 12).** From `kronk.playing_ms` over the after runs: p50
   and max of the read. The line's size in tokens per playing player
   (tokenizer, one and three players). `llama.prompt_n` and
   `llama.prompt_ms` of the coordinator's first call on a no-history
   request, before and after. Expected: under 35 tokens per playing
   player and under 50 ms p50 for the read; over 150 tokens for the
   house's usual one or two players, or over 150 ms p50, is reported to
   Drew before promotion. The pipeline bench (`KRONK_BASE=
   http://localhost/dev scripts/pipeline_bench.sh m60-pre` / `m60-post`,
   run by the coordinator; it clears dev's chat history only) is read for
   regressions, not for the 50 ms.
6. **Voice (CLAUDE.md, Definition of done 4).** `voice_replay.py --label
   m60-pre` before the build and `--label m60-post` after, dry run: no row
   regresses against the pre run. At promotion the coordinator asks Drew
   for one "Okay Nabu, what's playing in the kitchen?".
7. **Telemetry.** One dev request's spans carry `kronk.playing`, the
   count and `kronk.playing_ms`; a `now_playing` call on a station track
   records the station.
8. **Docs.** `docs/features/voice-music-control.md` (now playing: the
   fact line, which players it lists, the station sentence); the incident
   doc gets the fix line.
9. **Suite.** `./scripts/run_tests.sh` passes; the new tests fail on the
   pre-build code.

## Wall-clock waits

The two pipeline bench runs, about 5 minutes each; the two voice
replays, about 5 minutes each; the incident tries about 3 minutes per
set of ten (twenty more if the full window is needed); the suite about 4.

## Test rulings (coordinator, 2026-12-13, on `M60-e2e.md`)

- **Finding 1, title spelling ("Sadness" for "Sadeness"): not a blocker;
  criterion 3 met.** Its pass sentence is "no answer names a song the
  kitchen is not playing". All ten after-answers name the song that was
  playing, with the right artist; none names the history's song (before: 5
  echoes, 1 invention). The grader's `nomatch` on a one-letter respelling
  of the playing title is the grader being stricter than the criterion.
  Recorded as a leftover: when the model answers from the line it can
  respell a title (5 of 11 on that title; tool reads 10 of 10 exact).
- **Finding 2, corpus row `m19-hey-ask-kronk-whats-playing`: fix round 1.**
  The answer was true, but the row now passes or fails on whether the model
  read the tool or the line (2 of 3 voice answers came from the line), and
  the monthly patch run rolls back on a row that passed in its baseline and
  fails twice after (`scripts/upgrades.py` `replay_regressions`). That
  happens in ordinary use of the replay, so it is fixed now: the replay
  must grade a coordinator answer that came from the line as the row's
  intent (what is playing), not by which path it took. The case of the
  asking room and another room both playing (the line does not say which
  room asked) was not reached and is a leftover.
- **Finding 3, no-room "what's playing?" and "pause the music" act on the
  default speaker (Office) while the kitchen plays: older than M60, out of
  scope.** Leftover, with the M60 part: home held the line naming the
  kitchen and still called `control_music` with no player, 3 of 3.
- Notes 4-7 accepted as written. Note 6 (cold no-history prompt grew 8
  tokens, the line measures 23) does not change the cost reading.
- Criteria 4, 5, 7, 8 met. Criterion 6 waits on the fix round.
