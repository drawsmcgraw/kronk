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
   Music Assistant player is doing, once per run before the first LLM
   call, and adds it to the run's time message: one sentence per player
   that is playing, paused or buffering, in the same words `now_playing`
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
  bracketed message.
- **Which agents.** The coordinator and home (home holds `now_playing`
  and `control_music`; "pause the music" benefits from knowing what
  plays). Decided per agent in `AgentConfig` (a flag), not by name in the
  loop.
- **Read.** Timeout 1 s or less (the build says why); no cache. A failed
  read leaves the line out, logs a warning and sets a span attribute; the
  request never fails on it.
- **Station read.** In tool_service, behind the one description function;
  the build states the MA call, its measured time, and what it returns for
  a Pandora station, a library album and a track played alone. If MA
  records no station name anywhere readable, the build reports it and the
  station half stops there (no guessing a station from the artist).
- **Telemetry.** The run span: `kronk.playing` (built | failed | none
  playing) and the count of players listed. `now_playing`'s span: whether
  a station was named.
- **Measurement tool.** A small harness the test agent writes in its
  scratch, posting to `/dev/v1/chat/completions` with a messages array
  that carries the stale turn, so the history is exact and the chat
  store is untouched. Dry run on, nothing played.

## Pass criteria

1. **Unit, the line.** For a fixed set of player states (one playing a
   station, one paused album, one idle, one unavailable): the line is
   exact; idle and unavailable are left out; none playing gives "Nothing
   is playing on any speaker."; a failed read gives no line and the
   warning. The coordinator's and home's runs carry it in the time
   message; the music agent's and Talkie's do not.
2. **Unit, the description.** A Pandora station track with the station
   read gives the station sentence with no "from the album"; the same
   track with the MA read failed gives today's sentence; a library album
   and a `/radio/` station keep today's sentences. `GET /music/playing`
   and `POST /music/now_playing` give the same sentence for the same
   state.
3. **The incident, before and after (a rate: ten tries each, because
   what it measures is how often a 4B model echoes history).** On dev,
   with dry run on: today's history (rows 1329-1332 of the investigation,
   verbatim) then "What song is playing on the kitchen speaker?", ten
   times at the pre-build commit and ten after. Pass: after, no answer
   names a song the kitchen is not playing at that moment (read from HA
   beside each try); before, the count that did is reported. The same for
   "What song is playing now?" with the 11-24 shape, three tries after.
   And the follow-up "Are you sure?" after the first answer, three tries
   after: it agrees with the speaker.
4. **Ordinary use, chat and voice shim, after.** On dev: "what's
   playing?" (the rule's own path, unchanged), "what's playing in the
   office?", "pause the music" with something playing (dry run), a
   question with nothing to do with music ("what time is it in Denver?")
   whose answer does not mention music; on `/dev/voice/api/chat` and
   `/dev/api/chat` one question each. Three tries each.
5. **Cost (tenet 12).** The coordinator's first call, pre and post, from
   the pipeline bench (`KRONK_BASE=http://localhost/dev
   scripts/pipeline_bench.sh m60-pre` / `m60-post`; it clears dev's chat
   history only): the line's size in tokens, `llama.prompt_n` and
   `llama.prompt_ms`, the read's time, the median end-to-end. Expected:
   under 80 tokens and under 50 ms median added. Over 150 tokens or 150 ms
   is reported to Drew before promotion.
6. **Telemetry.** One dev request's spans carry `kronk.playing` and the
   count; a `now_playing` call on a station track records the station.
7. **Docs.** `docs/features/voice-music-control.md` (now playing: the
   fact line, the station sentence); the incident doc gets the fix line.
8. **Suite.** `./scripts/run_tests.sh` passes; the new tests fail on the
   pre-build code.

## Wall-clock waits

The two pipeline bench runs, about 5 minutes each; the twenty incident
tries about 3 minutes each set; the suite about 4.
