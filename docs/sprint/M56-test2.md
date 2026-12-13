# M56 test after fix round 1

Test agent, 2026-12-13. Fix commit 6beab34 (build 73049c1). Read: CLAUDE.md,
WORKFLOW.md step 5 and "What a test is for, and when the rounds stop",
`docs/sprint/M56-criteria.md` (Test rulings), `docs/sprint/M56-fix1.md`, and
`git diff 73049c1..6beab34 -- orchestrator tool_service config`.

Scope: the fix's diff and the criteria it touches. No bench, no voice replay,
no code change, no suite run (WORKFLOW: the coordinator's run before the tag
stands for a test agent).

## Setup and guard rails

- Dev pair code matches the tree: md5 of `origin.py`, `main.py`, `agents.py`,
  `tools.py`, `telemetry.py`, `prompt_defaults.py` in `kronk-orchestrator-dev-1`
  and `tool_service/main.py` in `kronk-tool_service-dev-1` equal 6beab34's.
- `MUSIC_DRY_RUN=1` on `orchestrator-dev` and `tool_service-dev` before the first
  request and after the last. The harness also checked `/dev/api/status`
  (`music_dry_run: True`) and `printenv MUSIC_DRY_RUN` in tool_service-dev
  before and after every request.
- All requests went to `http://localhost/dev/...` (nginx → orchestrator-dev),
  unstamped unless stated. Nothing through HA's `kronk` or `kronk-dev`
  pipeline. Nothing against production, no deploy, no HA/MA restart or change,
  no command to any player or Shield. Every play below is a dry run.
- Reads only elsewhere: `GET /music/players` on tool_service-dev, container logs,
  and a read-only (`mode=ro`) count over `voice_runs.db` (counts only, no
  transcript text).
- Live speaker list (`GET /music/players`, dev): 9 players; rooms Basement
  Theater, Kitchen, Office (one puck each); services Pandora, Spotify, YouTube
  Music.
- Other dev traffic (stamped requests from another client) was running in the
  same minutes. Requests below are matched by `rid` and `trace_id`. Where a
  tool_service line from a neighbouring request showed up in my log window, it
  is left out.
- Harness: `/tmp/claude-1000/s/591899849385/scratchpad/t.py`, outside the repo.

## Verdict

The fix does what the rulings ordered. Every rendered hand-off text lost its
clause and set the heard room (`origin` event `handoff: true`). Chat and
`/api/chat` were left alone. Lower case, a full stop and a stamped request were
all left alone too. F3 and F4 work live.

Some named speakers still lose to the heard room: "on the sonos" from a puck
played in the puck's room 3 of 7. The cause has moved. The model now leaves out
`player`, which is A6. Before the fix, the cause was the clause, and it went to
the Kitchen 3 of 3. One finding is should-fix and goes to the coordinator (A):
the A6 deferral now carries the rest of F1's symptom. No blocker comes from the
fix itself.

## What I ran

Reply text is verbatim. "player" is what the model sent on `play_music`, from
tool_service's `music request` line. "target (source)" comes from the same line.

### 1. Unnamed hand-off from each puck's room (`/dev/voice/api/chat`)

| request | origin event | player | target (source) | reply | trace |
|---|---|---|---|---|---|
| `Play some jazz. in the Kitchen` | area Kitchen, handoff true | none | home_assistant_voice_0ac919_pe_01 (origin) | Dry run: would play Kruder & Dorfmeister Radio, for jazz, on the Kitchen speaker. Nothing was sent to the speaker. | `37f3895aa26792d3fc51800406472c83` |
| `Play some music. in the Office` | area Office, handoff true | none | satellite1_d8d1bc (origin) | Dry run: would play Emancipator on the Office speaker. Nothing was sent to the speaker. | `8ba81186190b98a7d40586a0ce4dc741` |
| `Play some blues. in the Basement Theater` | area Basement Theater, handoff true | none | home_assistant_voice_0ab117 (origin) | Dry run: would play Blind Melon, for blues, on the Basement Theater speaker. Nothing was sent to the speaker. | `36377b9dabee915fd8c62ded2cfb3a30` |

3 of 3 played in the heard room, by the origin rung. The `request` event kept
the text as it arrived, clause included (Decision 4).

### 2. A short speaker name on a hand-off (`/dev/voice/api/chat`)

| request | player sent | target (source) | reply | trace |
|---|---|---|---|---|
| `Play some jazz on the sonos. in the Kitchen` | 'Sonos Move Derp' | sonos_move_derp_2 (model) | Dry run: would play Kruder & Dorfmeister Radio, for jazz, on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `86170e120523666bc5a66247989127e3` |
| `Play some jazz on the sonos. in the Kitchen` | 'Sonos Move Derp' | sonos_move_derp_2 (model) | Dry run: would play MF DOOM, for jazz, on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `2d9c9b7dededb58b0d74b811647a4aa1` |
| `Play journey on the sonos. in the Office` | none | satellite1_d8d1bc (origin) | Dry run: would play the artist Journey on the Office speaker. Nothing was sent to the speaker. | `018541230d0789e7d748873912ca7e4a` |
| `Play journey on the sonos. in the Office` | 'sonos' (refused), then 'Sonos Move Derp' | sonos_move_derp_2 (model) | Dry run: would play the artist Journey on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `ff665f9f43c0b7af54a5388ee0553084` |
| `Play journey on the sonos. in the Kitchen` | none | home_assistant_voice_0ac919_pe_01 (origin) | Dry run: would play the artist Journey on the Kitchen speaker. Nothing was sent to the speaker. | `482a154e755b71e8c991d805da3f2077` |
| `Play some jazz on the sonos. in the Basement Theater` | none | home_assistant_voice_0ab117 (origin) | Dry run: would play Kruder & Dorfmeister Radio, for jazz, on the Basement Theater speaker. Nothing was sent to the speaker. | `124699a268da55f4489f97734ae0f2a2` |
| `Play some jazz on the move. in the Basement Theater` | 'Sonos Move Derp' | sonos_move_derp_2 (model) | Dry run: would play MF DOOM, for jazz, on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `465c57b38bd0f8c66ebc641983be8239` |

Tally over 7 tries:

- the Sonos 4 of 7, one of them through the refusal round ('sonos' → 'Sonos
  Move Derp', as A5 designed);
- the heard room 3 of 7, each with no `player` sent;
- never a room other than the heard one.

Every try's `origin` event had `handoff: true`, and every model call saw the
sentence without the clause. See finding A.

The incident sentence, once: `Play the album The Day Before by DJ Day on Sonos
Move Dirt. in the Kitchen`. Player 'Sonos Move Derp', target sonos_move_derp_2
(model). Reply: "Dry run: would play the album The Day Before by DJ Day on the
Sonos Move Derp speaker. Nothing was sent to the speaker." Trace
`e0c77b47be8512a9e9b535dbe87ddc51`.

### 3. A named room, titles holding "on the" / "in the", a named service (`/dev/voice/api/chat`)

| request | origin event | player | target (source) | reply | trace |
|---|---|---|---|---|---|
| `Play pink floyd in the office. in the Kitchen` | Kitchen, handoff | 'Office' | satellite1_d8d1bc (model) | Dry run: would play the artist Pink Floyd on the Office speaker. Nothing was sent to the speaker. | `a2c7d8f9d0aa6a6fc06b400644fe132d` |
| `Play Spirit on the Water. in the Kitchen` | Kitchen, handoff | none; query 'Spirit on the Water', track | home_assistant_voice_0ac919_pe_01 (origin) | Dry run: would play the track Spirit On The Water by Bob Dylan on the Kitchen speaker. Nothing was sent to the speaker. | `75177b4c7471e642ba063914cbb8d3c1` |
| `Play Dancing in the Dark by Bruce Springsteen. in the Office` | Office, handoff | none; query 'Dancing in the Dark' | satellite1_d8d1bc (origin) | Dry run: would play the track Dancing In the Dark by Bruce Springsteen on the Office speaker. Nothing was sent to the speaker. | `0efcfe8bacd4c02cac10ceddcb09dc33` |
| `Play the Beatles on Pandora. in the Kitchen` | Kitchen, handoff | none | home_assistant_voice_0ac919_pe_01 (origin) | Dry run: would play the artist The Beatles on the Kitchen speaker. Nothing was sent to the speaker. | `ab49a9f9156369599470831f3e380529` |
| `Play Miles Davis radio on Pandora. in the Office` | Office, handoff | none; media_type radio | satellite1_d8d1bc (origin), nothing played | I couldn't play that. I couldn't find a station called Miles Davis radio in Music Assistant. The closest I found was Ramones Radio. | `befd7765e901c9f59641e6dfd5820ffa` |

Results:

- Titles kept their words.
- A named room beat the heard room.
- No service went in as `player`, 2 of 2. Decision 3 holds on these.
- The Miles Davis miss happens on chat too, with no clause (§4), so it is not
  the fix (note C).

The own-player shape (" on the <player>"), which no satellite renders today,
once: `Play some jazz. on the Sonos Move Derp`. The `origin` event was area None,
player 'Sonos Move Derp', handoff true. No `player` was sent, and the target was
sonos_move_derp_2 (origin), by the `origin_player` rung. Reply: "Dry run: would
play Kruder & Dorfmeister Radio, for jazz, on the Sonos Move Derp speaker.
Nothing was sent to the speaker." Trace `3535573f78065ab83f12e91f354b9945`.

### 4. The same words on chat: untouched by the clause code

`/dev/v1/chat/completions` (none of these requests had an `origin` event; the
model read the clause as words):

| request | player | target (source) | reply | trace |
|---|---|---|---|---|
| `Play some jazz on the sonos. in the Kitchen` | 'Home Assistant Voice 0ac919' | home_assistant_voice_0ac919_pe_01 (model) | Dry run: would play Kruder & Dorfmeister Radio, for jazz, on the Kitchen speaker. Nothing was sent to the speaker. | `32553fb3a9057c05d94653de192ca362` |
| `Play Spirit on the Water. in the Kitchen` | 'Kitchen' | kitchen puck (model) | Dry run: would play the track Spirit On The Water by Bob Dylan on the Kitchen speaker. Nothing was sent to the speaker. | `e3766ec03a71fc744c82b96c10728941` |
| `Play the Beatles on Pandora. in the Kitchen` | 'Kitchen' | kitchen puck (model) | Dry run: would play the artist The Beatles on the Kitchen speaker. Nothing was sent to the speaker. | `faab8a6687909e4013b07a8251d8bce4` |
| `Play journey on the sonos. in the Office` | 'Satellite1 d8d1bc' | satellite1_d8d1bc (model) | Dry run: would play the artist Journey on the Office speaker. Nothing was sent to the speaker. | `74bf9772d60c5d573777920b63605a0e` |
| `Play Miles Davis radio on Pandora.` | none | default; nothing played | I couldn't play that. I couldn't find a station called Miles Davis radio in Music Assistant. The closest I found was Ramones Radio. | `d1eeace662bfe048d3ed6c766e58d938` |

`/dev/api/chat` (the non-voice Ollama shim), once: `Play some jazz on the sonos.
in the Office`. No `origin` event. Player 'Satellite1 d8d1bc'. Reply: "Dry run:
would play Kruder & Dorfmeister Radio, for jazz, on the Office speaker. Nothing
was sent to the speaker." Trace `96544878a9ed2a2d6fe7aea2e8dbe336`.

The clause code does not run on chat, as ruled. The clause is no hand-off on
chat, so these results are no finding.

### 5. What the clause recognition must not take (`/dev/voice/api/chat`)

| request | origin event | player | reply | trace |
|---|---|---|---|---|
| `Play some jazz in the kitchen` (lower case) | none | 'Kitchen' | Dry run: would play Kruder & Dorfmeister Radio, for jazz, on the Kitchen speaker. Nothing was sent to the speaker. | `7666a0fb453154fe428a458dd2c33e96` |
| `Play some jazz in the Kitchen.` (full stop) | none | 'Kitchen' | Dry run: would play MF DOOM, for jazz, on the Kitchen speaker. Nothing was sent to the speaker. | `662d34c50d3d1a50d9dc12982ba9c19f` |
| stamped: system `[kronk-origin] device= area=Office`, user `Play some jazz. in the Kitchen` | area Office, handoff **false** | 'Kitchen' | Dry run: would play MF DOOM, for jazz, on the Kitchen speaker. Nothing was sent to the speaker. | `cce4dd7e8951012ffe06d45c4ab5dafd` |

The stamped request was posted straight to the dev shim, not through HA. The
shim reads the clause only when `req_origin is None and said == text`
(`orchestrator/main.py:1382-1383`). The stamp won, and the text reached the
model whole (Decision 2).

Live data: `voice_runs.db`, read-only, 287 runs with heard text. Of those:

- 0 end exactly in " in the <Room>" (HA case, no stop);
- 0 end in " on the <player>";
- 0 end in "in the <room>" with case and a trailing stop ignored.

The fix report's not-settled item 3 (a user's own trailing "in the Kitchen"
read as the clause) has never happened in the household's speech.

### 6. F3: a name pick of a room's one player is spoken as the room

On `/dev/v1/chat/completions`:

- `play some jazz on Home Assistant Voice 0ab117`. Player 'Home Assistant Voice
  0ab117', target home_assistant_voice_0ab117 (model). Reply: "Dry run: would
  play MF DOOM, for jazz, on the Basement Theater speaker. Nothing was sent to
  the speaker." Trace `db39842fb136fea3a14ef6e25a7d8030`.
- `play some blues on Satellite1 d8d1bc`. Player 'Satellite1 d8d1bc', target
  satellite1_d8d1bc (model). Reply: "Dry run: would play 38 Special, for blues,
  on the Office speaker. Nothing was sent to the speaker." Trace
  `dc65506272f7356e803d0eb197c3e762`.

The Sonos, which has no room, kept its name ("on the Sonos Move Derp speaker",
§2). F3 passes (`tool_service/main.py:1547`).

### 7. F4: `music_no_tool_call` on a refusal ending

`Play some jazz on the bathroom boombox. in the Kitchen` on `/dev/voice/api/chat`.
The origin was Kitchen (handoff). The model sent player 'bathroom boombox', it
was refused (`music: player 'bathroom boombox' is not on the speaker list;
refused`), and the model repeated the call. Event, verbatim:

```
{"ts": 1797178481.257, "rid": "7d58bcc0", "event": "music_no_tool_call", "agent": "music", "cause": "duplicate_call", "after_candidates": false, "after_refusal": true, "text": "", "trace_id": "63265134a5bdc581c366f151ae181d10"}
```

The reply (333 characters, verbatim): "I couldn't play that. I don't know a speaker
or room called 'bathroom boombox'. Speakers: Cameron’s MacBook Pro, Home
Assistant Voice 0ab117, Home Assistant Voice 0ac919, Living Room Sony Bravia,
Michael’s MacBook Pro, SHIELD, Satellite1 d8d1bc, Sonos Move Derp, Upper Shield.
Rooms with a speaker: Basement Theater, Kitchen, Office."

Nothing played, and it did not fall back to the heard room. F4 passes
(`orchestrator/agents.py:845`).

## Findings

### A. should-fix (coordinator's call): a short speaker name on a hand-off still plays in the heard room 3 of 7, because the model leaves out `player`

- **What happens.** "on the sonos" said to a puck reached the Sonos 4 of 7 and
  the puck's own room 3 of 7 (§2). In each of the 3, the model sent no `player`,
  so the origin rung played the heard room. The user hears what F1's ruling
  called the incident's class: a named speaker losing to the hand-off's room.
- **It is not the clause.** On all 7, the `origin` event shows the clause came
  off, and the model saw only the user's sentence. The same omission shows
  without any clause or heard line:
  - `Play journey on the sonos.` on `/dev/voice/api/chat`, no clause: 1 of 2
    omitted, and played on the default (Office). Traces
    `bd8665554b39d1ce80af04c2228677bc` (omitted) and
    `8faf49c0fc4924b732ae6bec1ac965c7` (Sonos).
  - The same text on `/dev/v1/chat/completions` sent 'Sonos Move Derp' 2 of 2
    (`7280e7bda5b04583c92932bc70071155`, `c63e6fc93341063ca3e674950d8fc320`).
  - The two voice tries had the same route (`route_shortcut` music), and the
    music agent's first call had the same prompt (1523 tokens, 1522 cached). The
    omission is the model's sampling on the same input, not the heard line.
- **Against before.** The fix moved this case from the Kitchen 3 of 3 (test 1)
  to the Sonos 4 of 7 here and 5 of 7 in the fix report. What is left is A6,
  which the rulings deferred ("No code check for an omitted `player`").
- **Severity.** It happens in ordinary use, so point 2 would grade it a blocker.
  Its remedy is the deferred A6, and the fix did not cause it. I grade it
  should-fix and leave the call to the coordinator.
- **Question for the coordinator.** Does A6 stay deferred now that it carries
  the rest of F1's symptom? "journey on the sonos" omitted `player` 2 of 3 on
  hand-offs, "some jazz on the sonos" 1 of 3.
- **Reproduce.** POST `{"model":"kronk","messages":[{"role":"user","content":"Play
  journey on the sonos. in the Kitchen"}],"stream":false}` to
  `http://localhost/dev/voice/api/chat`, then read `player=` on tool_service-dev's
  `music request` line.
- **Code.** `orchestrator/tools.py:810` (the `player` description), and the
  absence of any omission check by design (criteria, "Out of scope").

### B. note: the unknown-speaker answer is 333 characters on voice

The refusal reply in §7 reads out every player, the two MacBooks and both
Shields included. On a puck that is a long answer. This is the build's refusal
text (criteria scope 4, "the refusal text, which names the speakers and rooms").
The fix round did not change it. The answer is correct and nothing plays.
Recorded for the voice budget (tenet 12), with no action asked in M56.

### C. note: "Miles Davis radio on Pandora" finds no station, on chat and voice alike

The reply was "I couldn't find a station called Miles Davis radio in Music
Assistant. The closest I found was Ramones Radio." It came back the same on a
hand-off (`befd7765e901c9f59641e6dfd5820ffa`) and on chat with no clause
(`d1eeace662bfe048d3ed6c766e58d938`), so the fix did not cause it. It is outside
M56's scope and is recorded only so the next reader does not chase it here.

### D. note: whether "on Pandora" played from Pandora is not visible in the dry run

`Play the Beatles on Pandora. in the Kitchen` played "the artist The Beatles" on
the Kitchen speaker, the same as on chat. The dry-run line names no provider, so
I could not see whether tool_service read the service from `said`. Unchanged by
the fix: `said` is the sentence without the clause, and "on Pandora" is in it.

## Criteria touched, verdicts

| ruling | verdict |
|---|---|
| F1: clause off on the voice shim only, heard room becomes the origin, fact line, chat untouched, no-clause text untouched | pass. 3 of 3 unnamed hand-offs played in the heard room. Lower case, full stop, stamp and chat were all untouched. The short-name residue is finding A |
| F2: an unlisted name goes as said | pass on the live case ('bathroom boombox' sent as said, refused). Omission of a listed short name: finding A |
| F3: a name pick of a room's one player is spoken as the room | pass, 2 of 2 |
| F4: `after_refusal` on a refusal ending | pass, event quoted |
| Decision 3: services are not speakers | pass, 2 of 2 hand-offs naming Pandora sent no `player` |

## Questions

1. Finding A: does A6 stay deferred, given it now carries the rest of F1's
   symptom on short names (3 of 7 here)?
