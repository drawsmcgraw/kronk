# Investigation 2026-12-13: "what's playing" answered with yesterday's song

Status: root cause found; fix built in work item M60 (dev, not yet promoted).
Read-only investigation of production
(tag `item-M56`): chat store, container logs, Tempo, HA state/history/logbook,
Music Assistant logs. No chat or music route was called.

## Symptom

Drew, chat UI, shortly before 20:51 UTC: "I just asked via the chat UI what
was playing. Kronk answered 'nujabes', which was very wrong. When pressed,
Kronk said that 'air' was playing and got it right. However, it phrased it as
if kronk started playing the music due to a request, which is not exactly
correct."

## The conversation (production `sessions.db`, session `webui`, verbatim)

| row | UTC | local (EST) | role | text |
|---|---|---|---|---|
| 1329 | 12-12 19:25:01 | 12-12 14:25 | user | Play nujabes radio in the kitchen |
| 1330 | 12-12 19:25:01 | 12-12 14:25 | assistant | Playing your Pandora station, Nujabes Radio. Now playing sea of cloud by Nujabes on the Kitchen speaker. |
| 1331 | 12-12 19:25:25 | 12-12 14:25 | user | Set the kitchen volume to 50% |
| 1332 | 12-12 19:25:25 | 12-12 14:25 | assistant | The volume on the Kitchen speaker has been set to 50%. |
| 1333 | 12-13 20:41:54 | 15:41:54 | user | What song is playing on the kitchen speaker? |
| 1334 | 12-13 20:41:54 | 15:41:54 | assistant | Now playing sea of cloud by Nujabes on the Kitchen speaker. |
| 1335 | 12-13 20:42:31 | 15:42:31 | user | Are you sure? |
| 1336 | 12-13 20:42:31 | 15:42:31 | assistant | Yes, I am sure. The current song playing on the Kitchen speaker is sea of cloud by Nujabes from Pandora. |
| 1337 | 12-13 20:43:04 | 15:43:04 | user | Music assistant says it's playing something by air |
| 1338 | 12-13 20:43:04 | 15:43:04 | assistant | Playing: Les professionnels by Air, from the album Premiers Symptômes on the Kitchen speaker, from Pandora. |

Reply 1334 is the second sentence of reply 1330, 25 h 17 min older, word for
word.

## What was actually playing

Kitchen puck `media_player.home_assistant_voice_0ac919_pe_01` (MA player
"Home Assistant Voice 0ac919", the only player the tool read), from HA
history, logbook and MA's log:

| UTC | local | event | started by |
|---|---|---|---|
| 12-12 19:25:01 | 14:25 | Nujabes Radio starts ("sea of cloud") | Kronk, chat row 1329 (HA `music_assistant.play_media`, MA "User drew requested playback") |
| 12-12 22:18:28 | 17:18 | paused | voice "Stop." → Kronk `control_music` |
| 12-13 00:29:30 – 01:45:58 | 19:29 – 20:45 | Nujabes Radio resumes, then idles | no HA context; MA-side (MA UI or the puck), not Kronk |
| 12-13 12:59:44 | 07:59 | *The Division Bell* (library) | voice "Play the album, The Division Bell." (blueprint, then Kronk) |
| 12-13 14:10:27 | 09:10 | **Groove Armada Radio** (Pandora) | voice "play Groove Armada radio." → HA blueprint fast path ("Groove Armada playing in the Kitchen"); MA "User drew requested playback" |
| 14:25, 17:05, 19:58 | 09:25, 12:05, 14:58 | idle for ~6–40 s, then playing | MA "Finished/Start Queue Flow stream" after unplayable Pandora tracks; same queue, no request |
| 20:41:04 | 15:41:04 | "Les professionnels" by Air | the same Groove Armada Radio queue |

So at 20:41:54 the kitchen was playing Air on Groove Armada Radio, started by
Drew's voice request 6.5 h earlier. Nujabes had not played since 01:45 UTC.
No other player was involved.

## What each request did

All three: `POST /message`, `rule=default`, `route=direct`, coordinator on
`gemma-4-e4b`. Coordinator history is `sessions.window("webui")`, the last 40
messages, which holds rows 1293–1332 and so row 1330.

**1. "What song is playing on the kitchen speaker?"** — rid `14b99c95`,
trace `3d51d0cdae9b45932351b2c933884809`. `_NOW_PLAYING_RE` did not match (it
is whole-utterance and takes no room: "what song is playing" matches, "... on
the kitchen speaker" does not; corpus rows `eval-what-song-is-playing-in-the-kitchen`
and `eval-what-s-playing-on-the-kitchen` record this as by design, the
coordinator delegating). One LLM round, `phase=synthesis`, `tool_calls=[]`,
15 completion tokens, 0.9 s: "Now playing sea of cloud by Nujabes on the
Kitchen speaker." No tool, no tool_service call, no HA read. The model copied
the sentence from row 1330.

**2. "Are you sure?"** — rid `9faf8dd6`, trace
`69d5a10e4537ab214c50b6a0c4b2a226`. Same lane, one round, `tool_calls=[]`,
2.07 s. It doubled down and added "from Pandora", which it also took from row
1330 ("Playing your Pandora station").

**3. "Music assistant says it's playing something by air"** — rid `e4c21726`,
trace `60979a875bc1986cc1a9756cc6df94a0`. Coordinator round 1 called
`ask_home` with `{"query": "What song is currently playing on the Kitchen
speaker?"}`; home agent called `now_playing` with `{"player": "Kitchen
speaker"}`; tool_service resolved it, read
`/api/states/media_player.home_assistant_voice_0ac919_pe_01` and returned
`[Now playing: Playing: Les professionnels by Air, from the album Premiers
Symptômes on the Kitchen speaker, from Pandora.]`. `now_playing` is terminal,
`ask_home` passed through, and the stored reply is tool_service's
`describe_playing` sentence verbatim. Correct track, correct player.

## Hypotheses

| hypothesis | verdict | evidence |
|---|---|---|
| Answered from history without a tool | **Confirmed** (requests 1 and 2) | `tool_calls=[]` on both spans; reply 1334 is row 1330's sentence verbatim; no tool_service or HA call in either trace |
| Wrong player read (default vs the one playing) | Killed | No player was read for 1 or 2. Request 3 read the kitchen puck, which was the one playing. |
| Routing sent it to an agent without `now_playing` | Partly. The coordinator has no `now_playing`, only `ask_home`; that is the designed lane for a question that names a speaker, and it worked in 5 of the 7 cases below. The routing miss is a precondition, not the cause. | `rule=default`; regex test against `item-M56`'s `_NOW_PLAYING_RE` |
| `now_playing` result text implies Kronk started it | Partly; see "Phrasing" | the text says nothing about who started it, but it reads like a play confirmation and drops the station |

## Phrasing (Drew's second complaint)

Reply 3 is `describe_playing` verbatim: "Playing: Les professionnels by Air,
from the album Premiers Symptômes on the Kitchen speaker, from Pandora." Two
things in it mislead:

- It never names the station. `describe_playing` treats a source as a station
  only when `media_content_id` contains `://radio/`; a Pandora station's
  tracks arrive as `pandora://track/TR:...`, and HA exposes no station name
  (attributes: `source: "Music Assistant Queue"`, `active_queue`, no radio
  source). So a station track is reported as "Air, from the album Premiers
  Symptômes, from Pandora", the shape of a chosen album, not "a track on
  Groove Armada Radio".
- The lead "Playing: X ... on the Kitchen speaker" is the same shape as
  `play_music`'s confirmations ("Now playing X on the Kitchen speaker"),
  which is how request 1's copied sentence was phrased too.

Nothing in the tool text, the prompt or history claims Kronk started it. On
the facts, the Groove Armada station was started by a request (Drew's voice,
through the HA blueprint at 14:10 UTC), not by Kronk's chat agent. Open
question for Drew below.

## Root cause

The coordinator had a 25-hour-old play confirmation in its history window
and answered a live-state question from it, with no tool call. Its prompt
already says "Never invent live or personal data ... delegate to the
specialist that holds it" and names music as household data; a 4B model
reads a past "Now playing X on the Kitchen speaker" turn as the answer. The
history carries no age or source, so nothing in front of the model says the
sentence is stale. Nothing in code checks that a claim about the speaker came
from reading the speaker this turn (tenet 6).

It has happened before. Tempo search since 2026-11-13 for chat questions
shaped like "what/which/who ... playing/song/listening": 7 traces. 5
delegated and called `now_playing`; 2 did not:

| trace | UTC | asked | tool | answer |
|---|---|---|---|---|
| `619b3b1d0ca79877e2af13121637d7f6` | 11-24 02:28:56 | What song is playing now? | none | "Playing: Chill Vibes by Chill Café, from the album ChillCafé on the Kitchen speaker, from Pandora." |
| `3d51d0cdae9b45932351b2c933884809` | 12-13 20:41:54 | What song is playing on the kitchen speaker? | none | the Nujabes sentence above |

The 11-24 answer imitates the tool's sentence shape and reuses "Chill Café /
ChillCafé" from row 1250 two hours earlier; HA history for that time is past
retention, so whether it was right is unknown, but it was not read. It went
unnoticed because it looked like a tool answer. 2 of 7 is a small count; the
failure shape (no tool, history echo) is the same both times.

## What would have caught it sooner

- A check that a reply about what is playing came from a `now_playing` call
  in the same request. The 11-24 case would have surfaced three weeks ago.
- History that carries each turn's age, or marks tool-derived turns as
  readings at a time. "25 hours ago" in front of the model is a fact it can
  use.
- Full LLM inputs in Tempo. `kronk.input` on `llm.*` spans is cut at 500
  characters, so the history the coordinator saw had to be rebuilt from
  `sessions.db` and `window()`; it should be readable from the trace in one
  step (tenet 7).

## Candidate fixes

Ranked; each is one change (tenet 9). None built.

1. **Give the model the age and source of past turns (tenet 5).** In
   `sessions.window()` / the coordinator's history, render each past
   assistant turn with when it was said, and store a marker on turns whose
   text came from a terminal tool (`play_music`, `now_playing`,
   `control_music`) so the window shows "[Kitchen speaker reading, 2026-12-12
   19:25 UTC]". The model decides; the facts say it is stale. Cost: a column
   in `session_messages` (or a prefix on store), a change to the history
   shape every coordinator request sees (pipeline bench and the M36
   follow-up rows in the voice corpus to re-run), ~10 tokens per turn, risk
   the model echoes the marker. Shims: HA owns voice history, so this covers
   the chat page only unless the shim's array is annotated the same way.

2. **Code checks the claim (tenet 6).** When a coordinator reply names a
   song on a speaker and no `now_playing` / `play_music` ran this request,
   fail loud or re-route to `ask_home` once. Cost: deciding "names a song on
   a speaker" is pattern matching on model output, which drifts toward the
   corner-case guessing tenet 5 warns against; a narrow form (the reply
   repeats, verbatim, a sentence of a stored terminal-tool turn) is exact
   and cheap and would have caught today's case but not 11-24's. Pairs with
   1 to carry the provenance.

3. **Widen the `now_playing` rule to take a trailing speaker or room**
   ("... on the kitchen speaker", "... in the kitchen") and pass the phrase
   as `player`; tool_service already resolves it against the live speaker
   list (M56) and fails loud on no match. Removes the model from the common
   case entirely; 0.02 s instead of ~3 s. Cost: reverses a recorded design
   choice (corpus rows 109–111 expect `rule=default`, "takes no room, by
   design", M17 e2e O5) and needs Drew's call; it fixes the question shape
   but not follow-ups like "Are you sure?" or "What song now?", which still
   reach the coordinator. Not a new special-case rule: it widens an existing
   one. 3 of the 7 traces above named a speaker; none of the 7 matched the
   rule ("What song is playing now?" and "What song now?" miss it too).

4. **Name the station in `now_playing` (phrasing).** Read the MA queue for
   the player (MA API with `MA_TOKEN`, already used for thumbs) and report
   "Les professionnels by Air, on Groove Armada Radio, on the Kitchen
   speaker"; drop "from the album" for station tracks. Cost: one MA read per
   `now_playing` (MA read commands only), a new failure path to make loud,
   and an MA dependency where today there is only HA. Who started a queue is
   not recorded anywhere Kronk can read (HA context is empty for MA-side
   starts), so the reply should state the station, not a cause.

5. **Untruncated LLM inputs in Tempo** for `llm.*` spans (or a separate
   `kronk.history` attribute with roles, ages and first 200 chars per turn).
   Cost: Tempo storage; household text already lives in Tempo.

Rejected: another prompt line ("never answer what's playing from earlier
turns"). The coordinator prompt already forbids inventing live data and
failed on 11-24 and today (tenet 5).

## Fix

Work item M60 (`docs/sprint/M60-criteria.md`, build
`docs/sprint/M60-build.md`), Drew's picks: candidate "live facts per
request" and candidate 4 folded in. Every coordinator and home run carries
one live line of what each speaker plays in its time message, after the
history ("[The local time is 3:41 PM EST. Playing: Les professionnels by
Air, on Groove Armada Radio, on the Kitchen speaker, from Pandora.]"), read
once per request from tool_service's `GET /music/playing`; and a track on a
station is described as a track on that station, the station read from
Music Assistant's queue `sources` (exactly one radio item). No prompt line
was added. Candidates 1, 2, 3 and 5 were not built.

## Questions for Drew

- Phrasing: was "Kronk started it due to a request" read from "Playing: X,
  from the album Y" (no station named), or from something else in the chat
  page? The stored text is above; the facts say the station was started by
  your voice request at 09:10 local.
- Candidate 3 reverses the "no room in the now_playing rule" decision from
  M17. Your call.
