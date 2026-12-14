# Feature: Voice music control

**Shipped:** 2026-07-03 · **Plan:** `../plans/MUSIC_ASSISTANT_PLAN.md` · **Journal entries:** `../VOICE_SETUP.md` timeline (2026-07-03)

## What it does

"Play Pink Floyd on the Sonos Move" — spoken or typed — plays music through
Music Assistant on any mapped player. Two tiers, by design (Option C):

| Tier | Path | Latency | Grammar |
|---|---|---|---|
| 1 | **Kronk fork** of the MA local-assist blueprint (`ha/blueprints/mass_assist_kronk.yaml`) | ~2 s | strict: needs a media-type keyword ("play the **artist** X [in Y]") |
| 2 | Kronk `music` agent → `play_music` tool (the `home` agent before M43) | ~4–8 s | fuzzy, anything |

Utterances the blueprint's grammar can't parse fall through HA's Assist
pipeline to Kronk automatically — the user just waits longer. Since work
item M43 the blueprint can also hand chosen trigger types to Kronk
outright (`kronk_plans_types`, below), and every play Kronk makes goes
through one agent.

## One music path: the music agent (work item M43, 2026-11-28)

The blueprint's grammar split titles holding " on ", " in " or " using ":
"Play the song Spirit on the Water by Bob Dylan." matched the track
sentence as `media_name` "Spirit", `area_or_player_name` "Water by Bob
Dylan", and Music Assistant played "12 Door of Holy Spirits.mp3"
(`docs/incidents/INVESTIGATION_2026-11-28_spirit_on_the_water.md`). Drew:
"the model should use tools to craft the request for the play". Plan:
`docs/plans/MUSIC_ONE_PATH_PLAN.md`; criteria and rulings:
`docs/sprint/M43-criteria.md`.

**The agent.** `AGENTS["music"]` in `orchestrator/agents.py`: model
`COORDINATOR_MODEL` (gemma-4-e4b), one tool, `play_music`, terminal.
Prompt `config/prompts/music.md` (290 tokens; the same text in
`prompt_defaults.PROMPTS["music"]`), round budget
`tuning.yaml agent_loop.max_rounds.music`, 3 (2 until M56). The `music`, `music_url` and
`music_another` routing rules pin to it (`music_another` stays a direct
call with no model); `playback`, `now_playing`, `rate` and `taste` stay on
`home`. The coordinator reaches it as `ask_music` (a messy transcript).
Home keeps `play_music` (M43 fix round 1): terminal and verified as before
M43, with no `pick` and no candidate round, because home's loop speaks
model text. Only a play the coordinator hands to `ask_home` reaches it; in
M43's first test the coordinator did that on 2 of 27 plays, and with no
tool home ended once on a false "Playing …" and once on a 25 s timeout.
A pinned run gets the last two exchanges
as chat turns, as home did (M36), so "play that album in the basement"
still works.

**The model's reading.** `play_music` takes `query` (the title or name,
never the artist), `artist`, `media_type`, `player`, `kind`, `shuffle`,
and `pick`. A trailing " by <artist>" equal to `artist` is cut from the
query before `/music` sees it (`tools.strip_artist`); the artist reaches
the resolver as `MusicRequest.artist`, and `/music` searches and scores it
as "<query> by <artist>" (`music_resolve.normalize(..., combine_artist=True)`),
exactly as when the artist came in the query: the combined text and the
bare title. Searched bare, "Destiny Waving" with artist Ulrich Schnauss let
a stranger's "DESTINY WAVE" win (fix round 1, F2). (`/music/voice`, which
kept the older reading, retired in M61.) `said` and the origin are sent as
before.

**No model text is ever spoken.** Two `AgentConfig` fields, off on every
other agent:
- `tools_required`: every round is sent with `tool_choice: "required"`.
  LiteLLM v1.88.1 passes it through; llama.cpp's Gemma 4 handler then
  admits no reply without a tool call (checked live 2026-11-28: with the
  music menu and "hello there", `required` returned a `play_music` call,
  `auto` none; `docs/sprint/M43-build.md`).
- `no_answer`: the agent's tokens are held, never streamed, and every
  exit is a terminal `play_music` result, `escalate` (pinned runs), or a
  code-written sentence. A round with no tool call, a repeated call or an
  exhausted budget (no forced synthesis) ends on "I didn't catch what to
  play." before any candidate list and on "I couldn't tell which one you
  meant. The closest were A by X and B by Y." after one. Each such ending
  emits `music_no_tool_call` with `cause` (`no_tool_call`,
  `duplicate_call`, `budget_exhausted`) and the model's text
  (`telemetry.text`), so it is told apart from tool_service's own "I
  didn't catch what to play." refusal (M23).

**Candidates.** When the search found candidates and none is an exact
match (since M61-step2; until then, none reached
`resolver.play_min_score`), `play_music` gets back up to eight numbered
candidates in rank order, with no score floor (until M61-step2, five, at
or above `resolver.candidate_min_score` 0.70), and the turn goes
back to the model for one more round instead of being spoken
(`ToolResult.continue_turn`, the one place a terminal tool's result is
not terminal). The model answers with `pick: <number>`; the handler maps
it through the run's `tools.Turn` (made by `run_stream`, read only by
`play_music`), so an item that was not offered cannot be named. `pick: 0`
means none of them, named in the tool text as the right answer when no
candidate is what the user said; it ends on the same "I couldn't find …
The closest I found was …" sentence the search would have answered
outside a candidate round (`music_pick_none`). A pick that names no
`player` or `shuffle` takes the searching call's. After the first list
the model may also search once more with a new query (M61-step2); a pick
maps through the latest list. A pick with no list, out of range, or a
third undecided search in the same run ends on the "I couldn't tell"
sentence. Two calls in one round follow the same rules in
order. Everything that plays or fails stays terminal and verified.

The floor, 0.70 (fix round 1, F1, retired in M61-step2): in M43's first
test a candidate round always picked, and 5 of 8 picks were wrong. The
three right picks scored 0.74, the five wrong 0.50 to 0.66
(`docs/sprint/M43-fix1.md`), so a request whose best candidate was under
0.70 answered the old not-found. M61-step2 removed it: the floor also
dropped the item meant before the model saw it (below).

`/music` (`tool_service/main.py`): `candidates` (1 to 8, opt-in) answers an
undecided search with 200, `status: "undecided"`, the list (name,
artist, media type, URI, providers, score) and `not_found`, the 502's
sentence; `pick` (`uri`, `media_type`,
name, artist, providers) plays that item with resolve skipped and verify
and dry run kept. Only the music agent's `play_music` sets them; direct
dispatch (`music_another`) sees today's behaviour. The request log line
names the artist.

**The blueprint input (change 16, version `20250404-kronk16`).**
`kronk_plans_types`, a multi-select of `album`, `track`, `artist`,
`radio`, `playlist`, default empty. A trigger whose id is in it goes
straight to Kronk with `kronk_text`: no `play_media`, no playlist library
lookup, the same `conversation.process` step a failed play used (the
tracer's `handed_to_kronk` outcome and `music_stages.py`'s
`blueprint_then_kronk` path read it; the report's
`blueprint_then_kronk:planned` bucket separates these). Empty is the
behaviour before change 16. `audiobook` is not offered (`play_music` has no
audiobook type); "… using radio mode" has no tool argument, so `artist`
and `radio` wait for the second rollout stage. Pause, skip, volume and
HA's built-in intents are untouched. The same change fixes the hand-off
text's rung 1: a named target counts only when it resolved to a player or
a room, so the incident sentence from the kitchen reaches Kronk as "…by
Bob Dylan. in the Kitchen" instead of bare.

The input is read through a variable (`plans: !input kronk_plans_types`;
`!input` cannot appear in a template). `default: []` is load-bearing: the
automation's stored inputs lack the key, and HA fills it from the default
(an input with none raises `MissingInput`).

Install and set, no restart: `docker cp` the file into
`homeassistant:/config/blueprints/automation/kronk/`, `automation.reload`,
then set the input on `automation.kronk_music_assistant_voice_device_first`
through HA's automation config API (the UI's own path). Rollout: `track`
and `album` first (the types whose titles split); the rest once three real
handed-off track or album runs read `played == asked` in
`music_stages.py report` with none wrong.

**Rollback.** Seconds: the input back to empty. Then, if needed, the old
blueprint file. On the Kronk side, two things block a rollback to
item-M42 once they exist in `kronk-config/prod`: `prompts/music.md` (an
unknown prompt file to M42's loader) and a `music:` line under
`tuning.yaml agent_loop.max_rounds` (an unknown key). Undo each with a
revert commit in the live directory, then `deploy_tag.sh plan` again.
While the file is absent the music agent runs its built-in default with a
warning (`docs/features/config-directory.md`, "Prompt files").

**Latency.** The music agent's round one is about 1,050 input tokens
(1,260 on a pinned run, which adds `escalate` and its guidance) against
home's 4,033. Measured per stage before and after in
`docs/bench/music_stages_2026-11-28_m43-{pre,post}.md`.

**Reasoning off: tried and reverted (M44 step 1, 2026-11-28).** M44 step 1
sent the music agent's model calls with reasoning off
(`chat_template_kwargs` `{"enable_thinking": false}`). The median music
round 1 fell from 1,731 to 724 ms, but gemma-4-E4B on llama.cpp b9611
still opened a thought on some calls and wrote the tool call as text, which
the `tool_choice: "required"` grammar did not stop. On the bench, 16 of 103
rows made no `play_music` call (3 before), 8 lost the query (1 before) and
15 ran into the 25 s voice deadline (1 before). The change was reverted; a
retry needs a new llama.cpp build. Figures and traces:
`docs/sprint/M44-e2e.md`.

## Tier 1 targeting: the device that asked (2026-09-04)

Plan: `../plans/VOICE_MUSIC_DEVICE_FIRST_PLAN.md`. Upstream's blueprint
resolves by *area*; with two satellites in one room that means both play,
unsynchronized. The fork resolves **named player → named room →
own device → own device's room → default**, and a room with a Music
Assistant sync group (`mass_player_type == group`) targets the group
only. "Own device" is a MAC join inside the blueprint: the ESPHome
satellite's `connections` MAC → the MA player whose device identifier is
`up` + that MAC. The confirmation says "playing in the Office" when the
match was by device or room, so technical device names are never read
aloud. Verified 2026-09-04 by text runs as each satellite (unnamed →
own device only; "in the office" from the kitchen → office; no device →
default); the group rung is dry-run only until a sync group exists.

**This fork is a maintenance line.** MA's blueprint updates do not flow
into it. The pristine upstream is kept at
`ha/blueprints/upstream/mass_assist_blueprint_en.yaml`; when MA ships a
new version, diff it against that copy and re-apply the three marked
changes (`# KRONK change 1/2/3` in the fork). Install = `docker cp` into
`homeassistant:/config/blueprints/automation/kronk/` + automation reload.
The automation built from it is `automation.kronk_music_assistant_voice_device_first`
(default player: kitchen Voice PE); both upstream-blueprint automations
are disabled and kept for rollback.

## Tier 2 targeting: Kronk knows who asked (2026-09-04)

Plan: `../plans/VOICE_MUSIC_ORIGIN_KRONK_PLAN.md`. Fuzzy requests that
miss every local grammar ("put on some jazz", "shuffle my YouTube
playlist anime bangers") fall through to Kronk, and Kronk now plays them
where they were asked:

- **HA stamps the origin** onto the system prompt it already sends every
  voice request — the Ollama conversation instructions are a Jinja
  template with `llm_context.device_id` in scope. The line (installed
  2026-09-04 by storage edit; also editable via the integration's
  Reconfigure form):
  `[kronk-origin] device={{ llm_context.device_id or '' }} area={{ area_name(llm_context.device_id) if llm_context.device_id else '' }}`
  A template error there breaks every voice request ("Sorry, I had a
  problem with my template") — dry-run any edit through `/api/template`
  first; rollback is deleting the line.
- **The shim reads that one line** (`orchestrator/origin.py`) and still
  discards the rest of HA's prompt; the origin rides a request-scoped
  ContextVar for the whole run (see the module docstring for why not a
  parameter), the play tool adds `origin_device`/`origin_area` to its
  request, and tool_service resolves with the fork's order — named
  player → named room → **own device** (MAC join, in the same template
  call) → own room → default. The model never sees the origin. Every
  request logs an `origin` event (rid-scoped) so a wrong-room play is
  one grep away.
- Web UI / OpenAI shim / other clients carry no stamp and play on the
  default, as before.

**Three local tiers, not two.** HA's built-in `HassMediaSearchAndPlay`
intent catches "play X [in/on Y]" phrasings before the blueprint or
Kronk see them, searches the media player in the requesting device's
area, and answers a terse "Playing media". It is area-aware on its own.
Order of precedence for a spoken request: HA built-in intent → Kronk
blueprint fork → Kronk. (Correction: conversation triggers — the blueprint
— are matched *before* built-in intents; see
`INVESTIGATION_2026-09-15_album_played_one_track.md`.) Since 2026-10-21 the
blueprint (change 9) owns "play some …" / "play something …" and hands them,
and any failed named play, to Kronk — `docs/features/music-taste.md`. "Put on…", "shuffle my…", and other loose
phrasings are what reach Kronk.

**A stripped request still picks (sprint M23 fix 2: built, off).** When
the model drops the subject on the way ("Play right here, right now, bud.
That boy's slow." reached `/music` as "music"), the query is "play some
music" and Kronk picks from the taste profile. Fix 2 can refuse such a
request ("I didn't catch what to play.", with the closest match) by
reading the sentence the user spoke, but it ships off:
`stripped_request.refuse` in `music.yaml`, false in the shipped defaults
and when the key is absent. Both end-to-end tests found it refusing
ordinary requests ("play some music, thank you"; "play whatever's good"),
and saying just "play some music" and getting a pick is a feature (Drew,
2026-11-21). A wrong pick now costs less than it did: every play replaces
the queue (below), and Kronk's own picks no longer feed the profile.
Turn it on on `/settings` (dev first); the rule and its known misses are in
`docs/features/music-taste.md`, "Genre requests".

**Radio (change 11, 2026-11-08).** The radio sentences consume the word
"radio", and MA's library lookup (`get_item_by_name`) is exact-name only,
so the bare name ("Mushroom Jazz") never hit a Pandora station (named
"Mushroom Jazz Radio") and fell to a provider search: 0.6–1 s, and for a
station the account doesn't have, a catalogue seed that may be a song
(`INVESTIGATION_2026-11-07_ma_pandora_and_ui.md`). The blueprint now asks
for `"<name> Radio"` (an owned station plays in ~0.9 s end to end), and a
radio play MA rejects goes to Kronk like the other types, which scores every
library station (near-miss "90s, 2000s and today's hits" → "90s, 2000s,
Today's Hits Radio", 7 s). A name MA *can* match in the Pandora catalogue
still creates a station there; that fix belongs upstream.

**Catch-all (change 12, 2026-11-08).** Any "play / put on / listen to …"
that no music sentence above matches goes to Kronk, never to HA's built-in
search-and-play (which played the first search hit after a 61 s MA artist
fetch, `INVESTIGATION_2026-11-08_anime_pop_radio_hang.md`). The specific
sentences still win; pause/stop/timers never start with those verbs and stay
local.

**Playlists are the household's own (change 13, 2026-11-09).** For "play
the playlist X" the blueprint asks the MA library for X
(`music_assistant.get_library`, read-only) and plays the item whose name
matches exactly, by URI (0.3 s). Any other name, or a failed lookup, goes to
Kronk, which scores every library playlist plus search results ("Hotel
Costas" → the library "Hotel Costes", 6.2 s). Before this, MA's name lookup
fell through to a provider search and played its first hit, a YouTube
"Hôtel Costes - Best 50"; the verify step can't tell a wrong success from a
right one.

**The hand-off to Kronk (changes 9 and 14).** `conversation.process` can't
carry the device id, so the blueprint writes the target into the text it
hands Kronk (`kronk_text`). Since change 14 (2026-11-21) the order is:

1. a target the speaker named: the sentence as spoken, nothing added;
2. the satellite's room, only when the MA players in that room are exactly
   the satellite's own player (one player, and it is the own one):
   `<sentence> in the <room>`;
3. else the satellite's own MA player: `<sentence> on the <friendly name>`;
4. else, with no own player, the room when it holds an MA player:
   `<sentence> in the <room>` (Kronk targets the room's sync group if it
   has one, as the blueprint does);
5. else the bare sentence (Kronk plays it on `MUSIC_DEFAULT_PLAYER`).

Rungs 2 and 3 give the player the blueprint's own-device rung picks.
Rung 2 keeps the room wording, so Kronk's reply still says "the Kitchen
speaker" for the kitchen, office and (after the 2026-11-20 area fix)
basement satellites. Rung 3 covers a room that lacks the own player (the
basement before that fix) or holds other players or a sync group with it,
where "in the <room>" would make Kronk play somewhere else or on several
speakers; the reply then names the player ("the kitchen voice pe ma
speaker"). Rung 2 reads the room's MA players directly (`in_room` in the
template), not `player_entity_id_by_assist_area`, which prefers a sync
group.

Until change 14 the room came first and was written whether or not it held
a player. The basement satellite's ESPHome device was in "Basement
Theater" while its MA device had no area, so every unnamed basement
hand-off asked Kronk for a room it could not play in
(`../incidents/INVESTIGATION_2026-11-19_basement_aerosmith.md`).
`tests/test_blueprint_handoff.py` renders the real `kronk_text` from the
blueprint file for eleven satellite shapes (the own player alone in its
room, three times; the own player in a room without it, with another
player, with a sync group, or in another room; no own player with a room
holding a player or a sync group; neither; a named target) over a fake
registry, resolves it through `resolve_players`, and checks that Kronk's
target equals the blueprint's own `mass_player_entity_id`; on the old
template the basement shape fails. Carrying the device id across the
hand-off would retire the workaround (M11's `rest_command` cutover was to
do it; that path retired in M61).

**tool_service reads the hand-off's room (work item M47, 2026-12-04).** The
room in the words reached `/music` only if the music agent copied it into
`play_music`'s `player`, and it didn't always: "Play the album Sea Monster
by Joey Pecoraro. in the Office" came with no `player` and played on the
default, the kitchen puck (`../sprint/M47-criteria.md`; the M45 test and the
M46 bench had seen the same drop). The target is now chosen by
`resolve_play_target` (`tool_service/main.py`):

1. the model's `player`, when it sent one;
2. else the trailing `in the <X>` / `on the <X>` of `said` (the user's
   sentence, which the orchestrator forwards with every `play_music` call),
   when `<X>` is exactly a Music Assistant player's name or a room that
   holds one (`said_target`, the comparison `resolve_players`' exact rungs
   use, so "the Kitchen speaker" is the Kitchen); clauses are tried from the
   right-hand end, so "Spirit on the Water by Bob Dylan. in the Kitchen"
   reads the Kitchen. A room with no player, an unknown name, a substring,
   or a room mid-sentence ("in the office on shuffle") is not read;
3. else the origin (own device, own room), else `MUSIC_DEFAULT_PLAYER`, as
   before.

The `music.target` span records `music.target_source` (`model`, `said`,
`origin` or `default`), the targets, and the words read
(`music.target_said`); tool_service's `music request` log line ends with
`(target from <source>)`. A play that fell to the default while the sentence
names a room or player logs a warning and sets
`music.default_but_said_names`. Only `/music` (the music agent) reads it:
playback
control, ratings and now-playing carry no `said`, and the blueprint does not
hand them off. `tests/test_m47_handoff_room.py` resolves every rendered
hand-off shape with `player` missing.

**The music agent picks from the house's speaker list (work item M56,
2026-12-12).** On 2026-12-07 "Sonos Move Derp", heard as "Sonos Move Dirt",
played in the kitchen: the blueprint handed off "… on Sonos Move Dirt. in
the Kitchen", the model sent `player: "Sonos Move Dirt in the Kitchen"`,
and rung 4 (substring room) found "kitchen"
(`../incidents/INVESTIGATION_2026-12-07_sonos_move_played_in_kitchen.md`).
The model had never been told which speakers exist. Now:

- **How the agent gets the speakers.** Once per music-agent run, before the
  first LLM call, the orchestrator reads tool_service's `GET /music/players`
  (`agents.speaker_context`, 1 s timeout, no cache). tool_service answers
  from the same HA template call `/music` resolves against
  (`_fetch_players`): every Music Assistant player's name, its room and
  whether it is a group, sorted by name, and the rooms that hold a player.
  Names and rooms only, no state, so the text is the same from one request
  to the next. `agents.speaker_block` writes it into the system text after
  the ambient facts:

  ```
  [Speakers in the house: play_music's player is one name from these two lists, written exactly as here, with nothing added. A speaker or room the user named that is on neither list goes as the user said it, and Kronk will say it does not know it]
  Speakers: Cameron’s MacBook Pro, Home Assistant Voice 0ab117, …, Sonos Move Derp, Upper Shield
  Rooms with a speaker: Basement Theater, Kitchen, Office
  Home Assistant Voice 0ab117 is in the Basement Theater. … The others are in no room.
  ```

  Each name stands alone in its list. The build's first form, one line per
  player with its room in brackets, was copied whole into `player`
  ("Sonos Move Derp (no room)") on 14 of 108 bench rows and refused
  (`../sprint/M56-build.md`). A group reads "X is a group in the <room>",
  with the line "A room with a group plays on its group." A player whose name is a room's (on the strict key below) is
  logged as a warning; the name wins, as rung 1 always has. Every MA player
  is listed, the Shields, TV and MacBooks included. A speaker added in HA
  or MA is on the next request's list. A read that fails or is slow leaves
  the block out, logs a warning, and the run plays as before M56. The home
  agent gets no list.
- **What the model is asked.** The music agent's `play_music` `player` asks
  for a speaker or room from that list, written as listed, and a name on
  neither list as the user said it (`tools.with_speaker_list`; home keeps
  "exactly as the user said it"). The music prompt says a short or
  misheard name for a listed speaker is that speaker.
- **The hand-off's room is where it was heard (fix round 1).** The build
  told the model the hand-off's trailing ` in the <room>` was where the
  request was heard, to pass only when the user named no speaker. It did
  not hold for short names: "Play some jazz on the sonos. in the Kitchen"
  went to the Kitchen 3 of 3 (`../sprint/M56-test.md`, F1). Now, on the
  speech mount only, an unstamped request whose text ends in exactly what
  `kronk_text` appends (` in the <room>`, the room holding a player, or
  ` on the <player>`, the satellite's own player; names as HA writes them,
  case and all) loses that clause before routing and the model
  (`main._handoff_origin`, `origin.handoff_clause`, one read of
  `GET /music/players`). The room becomes the request's origin area; the
  own player is sent on `/music` as `origin_player`, the own-device rung by
  name. The music agent reads the user's sentence alone and one fact line
  ("This request was heard in the Kitchen." or "… heard by the
  <player>."), after the speaker lists until M61-step3 and in the time
  message since (see "The house's music, as facts with every music run"). A model that names no speaker gets
  tool_service's origin rungs, so the play lands where the blueprint
  itself would have put it. A request carrying a `[kronk-origin]` stamp is
  never read this way (a hand-off cannot carry one; the stamp is where it
  was heard), and chat, `/api/chat` and a failed list read leave the text
  as it is. The pipeline span carries `kronk.origin.handoff` and
  `kronk.origin.player`; the `origin` event the same.
  With the room gone from the sentence, "Play French Cafe Radio on
  Pandora." sent `player: "Pandora"` and was refused (5 of 41 bench rows
  named a service so, `../sprint/M56-fix1.md`). `GET /music/players` now
  also lists the streaming services (`services`, from
  `taste.SERVICE_NAMES`, the table tool_service reads a named service from
  `said` with), and the block ends on "Music services, not speakers:
  Pandora, Spotify, YouTube Music. A service the user named never goes in
  player; Kronk reads it from the sentence."
- **How its pick is checked.** A run that had the block sets
  `tools.Turn.speakers_listed`; its `play_music` calls send
  `player_listed: true` on `/music`. tool_service then checks the model's
  `player` on `strict_key` (case, a leading "the"/"my", a trailing
  "speaker"/"player"/"room", punctuation including a trailing full stop,
  and curly against straight apostrophes do not matter): an exact player
  name plays (rung 1), an exact room holding a player plays (rung 2), an
  exact HA area with no player gets M22's "has no Music Assistant speaker"
  sentence; anything else is refused with HTTP 400 and `player_refused:
  true`. The substring rungs (3, 4) and `_no_player_room`'s substring branch
  do not apply. A missing `player` keeps M47's `said_target`, then origin,
  then the default. `control_music`, the home agent's
  `play_music` and a run whose list read failed send no flag and keep every
  rung.
- **The refusal round.** The first refusal in a run goes back to the model
  as a tool result ("Speaker not on the list: I don't know a speaker or room
  called '…'. Speakers: …. Rooms with a speaker: …", then
  `tools.PLAYER_REFUSED_RETRY`), and the model calls `play_music` again. A
  second refusal ends the turn on that sentence, and so does the same call
  again; nothing plays. A call that drops `player` after a refusal takes
  the missing-player path (said, origin, default), as scope 3 says: the
  build's first form ended the turn there, and on the bench that refused
  "We play Justin Johnson Radio on Pandora." (player "Pandora", then none),
  which played right before. The round budget
  (`config/tuning.yaml` `agent_loop.max_rounds.music`) went from 2 to 3: the
  player is checked before any search, so a refusal round comes first and a
  candidate round after it, and both fit.
- **How the pick is spoken.** A pick by a player's name, where the player
  is its room's one player, is spoken as the room ("the Basement Theater
  speaker"), as before M56 (fix round 1, F3). A player sharing its room, or
  with none, is spoken by name.
- **Telemetry.** The `agent.music` span: `music.speaker_list` (`built` |
  `failed`) and `music.player_count`. The `music.target` span:
  `music.player_listed`, and for a refused name `music.player_refused`.
  The event `music_player_refused` carries the count and whether the turn
  ended. A refusal round shows as a second `tool.play_music` span. The
  event `music_no_tool_call` says `after_candidates` only after a candidate
  round and `after_refusal` after a refusal (fix round 1, F4).
- **Known limit: an omitted `player` on a short name.** The model can
  leave `player` out when the user named a speaker by a short name, and
  the play then lands in the heard room (voice) or on the default (chat).
  On dev after M56, "Play journey on the sonos. in the Kitchen" and its
  like reached the Sonos 4 of 7 and the heard room 3 of 7, each miss with
  no `player` sent; the same text with no clause omitted too, so it is the
  model's sampling, not the hand-off (`../sprint/M56-test2.md`, finding A).
  Production voice, 2026-11-08 to 2026-12-13: 3 of 120 plays name a
  speaker at all. Accepted as is (Drew, 2026-12-13, on M59). Fixes
  offered and not taken: `player` made required with a `here` value for
  "named none", or an enum of the listed names. A play that fell to the
  default while the sentence names a listed speaker still logs
  `music.default_but_said_names`; that is where a recurrence shows.

`tests/test_m56_speaker_list.py`, `tests/test_m56_fix1.py`; the corpus rows
`inc-1207-day-before-on-sonos-move-dirt` and `m56f1-*` (casual names and an
unknown name from a puck; `music_stages.py bench` appends the hand-off's
" in the <room>").

**Kronk-side radio (2026-11-08).** MA's Pandora `offer_new_stations` is on
(briefly off the same day, back on by operator decision): a station name the
account doesn't have, by either tier, creates a station from the first
exact-name catalogue item — genre, artist or song. The orchestrator forwards the user's own
sentence with every `play_music` call (`origin.said`); when it names a
station, tool_service treats the request as radio whatever the model passed,
takes the station name from the sentence, and scores spoken numbers as
digits too ("ninety's two thousands" → "90s 2000s"). The model's arguments
are a hint, not the source of truth — a 4B model dropped the radio type in
4/10 runs and cut the name in 3/10 on one request.

Kronk's tier: shipped; the blueprint fork and Kronk agree on targeting.

## How it works (tier 2)

`orchestrator/tools.py:play_music` → `tool_service POST /music` → HA REST
`music_assistant.play_media` → MA resolves the free-text query against its
providers → audio on the player. The route:

1. **Discovers the players from HA** (since 2026-09-04,
   `docs/plans/MUSIC_PLAYERS_FROM_HA_PLAN.md`): one template call lists
   every `media_player` the Music Assistant integration registered — the
   set MA can drive — with friendly name, area and state. Nothing is
   configured in compose except `MUSIC_DEFAULT_PLAYER`.
2. **Resolves in the blueprint's order**, so both tiers agree: exact
   spoken **player name** → exact spoken **area** (every MA player in it)
   → substring on names, then areas (tolerance, deliberately after both
   exact rungs so "kitchen" reaches the Kitchen area rather than a device
   called "kitchen-voice-pe-ma") → the request's **origin area**
   (`origin_area`, filled once the shim knows which satellite spoke —
   follow-on plan) → `MUSIC_DEFAULT_PLAYER`. Ambiguous names and unknown
   rooms are errors that say what exists. Spoken labels come from HA: the
   area when matched by area, else the player's friendly name — so
   technical device names never get read aloud for room requests.
   Since sprint M22 the same template call also lists every HA area
   (`areas`), players or not, and two cases say the cause
   (`INVESTIGATION_2026-11-19_basement_aerosmith.md`, fix 3):
   - a spoken room HA has that holds no MA player (exact, or the only
     substring hit) is refused with "The Bedroom has no Music Assistant
     speaker. Rooms with a speaker: Basement Theater, Kitchen, Office."
     instead of "I don't know a speaker or room called …", which was
     false;
   - when the origin's room holds no MA player (and the origin device has
     none of its own), the request still plays on the default, as before,
     and the label says why: "Now playing … on the Kitchen speaker (no
     Music Assistant speaker in the Bedroom)." The parenthesis rides in the
     label, so every reply that names the target (play, control, now
     playing, the dry-run line, "did not start") carries it, and so does
     "<player> is unavailable (no Music Assistant speaker in the Bedroom)"
     when that default is off. Chosen over
     refusing because the blueprint tier also falls to the default player
     here (its confirmation names the room it played in), and the sprint rule was
     that every request that resolved before resolves the same; the cost
     is a play in another room, now announced instead of silent. With no
     default configured the refusal names the room too.
   Neither changes which players any request picks
   (`tests/test_music_players.py`, `test_ha_areas_never_change_a_target`,
   and the live-path pin).
3. Unavailable targets are caught from the same list (503 "may be
   powered off"); a room with two speakers plays on both.
4. Calls `play_media`, then **polls the targets for `playing`** before
   reporting success — MA queues async, so HA's 200 alone proves nothing.
   Expired provider auth (e.g. YouTube Music) surfaces here as a clean
   failure instead of a silent no-play. Every play carries `enqueue:
   replace` (below).

**The play verify's cadence (work item M44 step 2, 2026-11-28).**
`_play_verified_inner` reads each target's state as soon as `play_media`
returns, then every `verify.poll_s` (`config/music.yaml`, 0.25 s) until
`verify.timeout_s` (8 s); the last read lands on the deadline. Success is
unchanged: a target in `playing` with an item other than the one it had
before the call; a resolve miss skips the reads; a player left on the same
item is accepted at the deadline. Until this step the loop slept a fixed
second before every read. On production (Kronk path, 2026-11-17 to 11-28,
20 plays) the poll's own time, `verify_lag`, was p50 1,003 / p90 1,004 ms:
every verified play was seen on the first read, a second after the call,
so the wait was a second added to every play. At 0.25 s a target that
never starts costs 33 state reads against HA's loopback REST API instead
of 8. Rollback: `verify.poll_s: 1` in the live `music.yaml` and a reload,
which brings back one read a second (the first read stays immediate).
The pause, resume, volume and skip verifies and the shuffle settle still
sleep a second before each read; they are the next candidate.

**Every play replaces the queue (sprint M23, 2026-11-21).** Music
Assistant's per-queue default enqueue option is `replace` for every media
type except a track, whose default is `play`: insert at the current
position, start it, and keep everything after it. Nothing stated the
option, so "play the song X" on a speaker with a queue played X and then
the old queue came back (`../incidents/INVESTIGATION_2026-11-21_cracker_radio.md`).
Now every `music_assistant.play_media` says `enqueue: replace`: the named
play, the literal fallback, stations, links, Kronk's picks and "not that"
in tool_service (`music_resolve.PLAY_ENQUEUE`, sent by
`main._named_play_data` and `taste.Pick.play_data`, shown in the dry-run
`would_play`), and the blueprint's one `play_media` (fork change 15,
`action_data.enqueue`). Albums, artists, playlists, stations and genres
already replaced by default, and no queue overrides the default
(`/data/settings.json` in the MA container holds no
`default_enqueue_option_*`), so only track plays change. "Play X" now means
X, then whatever X itself holds, then silence. No path adds to a queue
("play X next", "add X to the queue"): none existed before, and "queue up
X" has always been a play verb. Pinned by `tests/test_music_enqueue.py`,
which also counts the call sites (one in tool_service, one in the
blueprint, none in the orchestrator). HA's own built-in media intents
(`HassMediaSearchAndPlay`) still use MA's default; Kronk's paths take every
sentence those would. An explicit `replace` clears MA's list of enqueued
items as soon as the call arrives, before the item resolves (MA
`queue_loader.py:820`; the default path clears it after the first item
resolved), so a `play_media` that fails to resolve clears that list on the
queue that is still playing. The list seeds autoplay ("Don't stop the
music", off on every queue) and album credit for what is playing; no effect
on sound (`../sprint/M23-e2e.md` finding 8).

**The two tiers must agree.** The blueprint's Jinja
(`player_entity_id_by_player_name` → `_by_area_name` → `_by_assist_area`
→ default) and `resolve_players()` in tool_service cannot share code;
`tests/test_music_players.py` pins the Python order, and
`tests/test_blueprint_handoff.py` renders the blueprint's own Jinja (its
targeting variables and `kronk_text`) over a fake registry and checks that
Kronk resolves the hand-off to the player the blueprint itself targeted.
If the blueprint's rule ever changes, change both.

## The M11 decision path: retired (work item M61, 2026-12-14)

Sprint M11 (2026-11-17) built a second music path in `tool_service`: a
sentence parser and a rule-based decision order with one model question
(style or named item), reached by `POST /music/say` and run in shadow
(`MUSIC_SHADOW=1`) on every `/music` request, logging a comparison and
playing nothing. It never went live: the music agent (M43) became the one
path instead, and M61 moves judgement to that agent's model, so a second
decider in code had no future. Criteria `../sprint/M61-criteria.md` (step
1), design review `../sprint/M61-review.md` section 4, build report
`../sprint/M61-build.md`; the M11 history is in `../sprint/M11-build.md`.

Gone: `tool_service/music_decide.py`, `music_shadow.py`, `main.py`'s
`ReadOnlyMusic`, `decide_sentence`, the model question
(`ask_style_or_named`, `MUSIC_MODEL_URL`), `POST /music/say`, the shadow
hook in `/music`, `MUSIC_SHADOW` on both tool_services, the `decision:`
block of `music.yaml` and its schema, `scripts/music_shadow_report.py` and
`scripts/voice_replay.py --answers`. The live `music.yaml` files lose
`decision:` at the deploy: the loader is strict, and a file that still
carries it is refused (tool_service then runs on built-in defaults).

**`POST /music/voice` is gone too.** It was the endpoint of HA's
`rest_command.kronk_music`, which nothing in HA calls: the blueprint hands
off with `conversation.process`. HA's `rest_command.kronk_music` entry
(`ha/rest_command.yaml`, installed as `/config/rest_command.yaml`) is now
dead config pointing at a 404; removing it is an HA-side cleanup (a
`rest_command` reload, never a restart), its own step.

**Kept:** `music_resolve.parse_sentence` and the `parser:` block of
`music.yaml`: `/music`'s stripped-request guard (`stripped_request.refuse`,
off) reads a sentence with it. `data/music_shadow.jsonl` and
`data/dev/music_shadow.jsonl` stay on disk and stop growing.

**What replaced the `/settings` check.** A save of `music.yaml` on
`/settings` ran the corpus through the M11 parser and decision order. It
now runs the corpus's **resolver layer** (`tool_service/corpus_check.py`,
the same code as `tests/test_voice_corpus.py::test_corpus_resolver`): each
named `play_music` row goes through `/music`'s own code offline, Music
Assistant and HA replayed from `tests/fixtures/music_snapshot.json`, dry
run on, every socket blocked, with the music agent's request (the row's
item, type and kind, the sentence as `said`, the origin, `candidates` 8
since M61-step2). A row passes when `/music` would play its item
("played") or offers it among the ranked candidates ("candidate"); a
`no-such-item` row passes when nothing plays. A row whose Music Assistant
reads the snapshot lacks is "not judged" on `/settings`, never newly
failing (M61 step 1 test ruling S1); the suite still fails on one. Under the shipped thresholds, 92 rows: 87 played, 2
not found as meant, 3 strict xfails (`xfail.resolver`, reasons on the
rows). Details: `voice-regression-corpus.md`.

## Adding a satellite

Assign an **area** in HA to both of its devices — the ESPHome one that
hears you and the Music Assistant one that plays — and it is playable by
voice with no Kronk change. Each satellite is two HA devices; the join
key is the MAC: the MA device's identifier is `up` + the MAC without
colons, and both original names end in the MAC's last three bytes. List
the pairs from HA's registry:

```bash
docker exec homeassistant cat /config/.storage/core.device_registry \
  | jq -r '.data.devices[] | "\(.name_by_user // .name)\t\(.name)\t\(.connections[]?[1] // .identifiers[][1])"' \
  | grep -i "voice\|satellite" | sort -k2
```

Name devices however you like (`satellite-01-ha` / `-ma` is fine); keep
**area names speakable** — that is what voice addresses. When renaming a
device in HA, decline the offer to rename entity ids.

**Check the pair (sprint M22).** `python3 scripts/satellite_area_check.py`
lists every `assist_satellite`, its area, the MA player that carries its
MAC and that player's area, and says `ok`, `mismatch` (the player is in
another area or none), `no_area` or `no_player`. Reads only: one render of
HA's `/api/template` with `HA_TOKEN` from `.env`, never printed. Exit 0 when
every satellite is ok, 1 otherwise, 2 when HA could not be read. On
2026-11-21 it listed 3 satellites, all ok (basement, kitchen, office). The
basement pair was a `mismatch` from 2026-09-04 until fix 1 on 2026-11-20,
and that is what sent "in the Basement Theater" to Kronk. Run it after
adding or moving a satellite.

## The terminal-tool mechanism (the interesting part)

`play_music` is a **terminal tool** (`AgentConfig.terminal_tools` in
`orchestrator/agents.py`; since M43 on the music agent, with one exception:
a candidate list, `ToolResult.continue_turn`): its result is converted to speech verbatim
(`_terminal_speech`) and the agent turn ends immediately. This is a
*structural* guardrail, added after prompt engineering failed three ways:
gemma-4-e4b narrated fake tool scaffolding aloud, hallucinated "Jazz is now
playing" after a 503, and retried the tool to budget exhaustion. With the
mechanism, the model never gets a chance to editorialize about the result.

## Music sources

Streaming providers are configured in MA's UI. The **Synology library**
(since 2026-09-04) arrives as a host-side read-only CIFS mount
(`/mnt/nas-music`, `/etc/fstab`, credentials root-only in `/etc/kronk/`)
bound read-only into the container at `/media/nas` with `rslave`
propagation, feeding MA's local filesystem provider — no container
capabilities involved. If the NAS was down at boot the directory is
simply empty until `sudo mount /mnt/nas-music`; the container sees the
remount without a restart. Details and the SMB-dialect gotcha:
`../plans/MUSIC_ASSISTANT_PLAN.md` Phase 6.

## Request accuracy: station-first phrasing, and "what song is this" (2026-09-14)

Plan: `../plans/MUSIC_ACCURACY_PLAN.md`. Analysis of a day's requests
found "Play X Radio on Pandora" missing the fork's radio grammar and
being taken by **HA's built-in search-and-play intent**, which searches
plain text across all providers, doesn't verify, and lands on YouTube
Music title matches ("Anime Pop Radio on Pandora" → a song called
"Pandora"). Fork change 4 adds a station-first radio sentence, so those
requests reach MA typed as radio. `now_playing` (terminal, origin-aware,
pinned by `routing._NOW_PLAYING_RE` for "what song is this" and kin)
reads the speaker and answers one sentence: track, artist, station or
album, room, source. Gotcha: MA reports a station as `media_content_type:
music` with the station name in `media_album_name`; the id path
(`…/radio/N`) is what says "station". Rejected on latency: confirming
the fork's fast-tier play from the player's actual title (would add
1–2 s); the fork still echoes the request, so a fuzzy mismatch there is
silent until you ask "what song is this".

## What is playing, as a fact with every request (work item M60, 2026-12-13)

"What song is playing on the kitchen speaker?" misses the `now_playing`
rule (it takes no room, M17), reaches the coordinator, and the coordinator
twice answered from an old play confirmation in its history with no tool
call (`../incidents/INVESTIGATION_2026-12-13_now_playing_wrong.md`).
Criteria: `../sprint/M60-criteria.md`; build: `../sprint/M60-build.md`.

**The fact line.** Every coordinator, home and (since M61-step3) music run
(`AgentConfig.playing_line`; home pinned directly too; not research,
coding, devops, assistant or Talkie) adds what every speaker plays to its time message,
after the time: `[The local time is 4:02 PM EST. Playing: Les professionnels
by Air, on Groove Armada Radio, on the Kitchen speaker, from Pandora.]`, or
"Nothing is playing on any speaker." The time message sits after the
history, so the history keeps its prompt cache; the model decides what to
do with the line (answer, or call `now_playing`). No prompt line was added.
The orchestrator reads tool_service's `GET /music/playing` once per
request, at the first run that carries the line, and a later run in the
same request (home through `ask_home`) reuses it (a request-scoped
ContextVar, `agents.playing_request`); nothing is cached across requests.
The read is bounded at 1 s; on failure the run goes without the line, logs
a warning, and its span says `kronk.playing=failed`. Spans: `agent.*`
carries `kronk.playing` (`built` | `none` | `failed`), `kronk.playing_count`,
`kronk.playing_ms` on the run that read (`kronk.playing_reused` on one that
did not) and `kronk.playing_line` when text recording is on.

**Which players.** `GET /music/playing` lists a player only when HA reports
it playing, paused or buffering from Music Assistant's queue: its `source`
is "Music Assistant Queue" and it has an `active_queue`. A TV app on a
Shield's Music Assistant entity (`source: disney+`, `youtube`, no
`active_queue`) is left out, read from the state, never from a list of
names, so "pause the music" never reaches a Shield through the line. Idle,
off and unavailable players are left out; a paused one stays, as "Paused:
…". Names, rooms and the player set come from M56's template read
(`_fetch_players`); the label is `_label([p], area)`, "the Kitchen speaker"
or "the <name> speaker" for a player with no room. Stated limits: two
players in one room would share a label, and a sync group would list one
track per member; neither exists today. With nothing playing the read is
one template render and Music Assistant is not called.

**The station sentence.** A Pandora station's tracks arrive in HA as
`pandora://track/…` with the track's own album, so `now_playing` used to
read "Playing: X by Y, from the album Z …", the shape of a chosen album.
For a player on Music Assistant's queue, tool_service now reads the queue
(`player_queues/get` on HA's `active_queue`, a read command) and names a
station only when the queue's `sources` is exactly one item with
`media_type: radio`: "Playing: <title> by <artist>, on <station>, on
<player>, from <service>." (the service from the track's scheme). An album
source is never named: don't-stop-the-music refills a queue with other
tracks, so the album a queue started from is not what plays. A content id
under `/radio/` keeps its own sentence. The station read has 300 ms for
connect, auth and the call together (2 to 4 ms from a running process,
38 ms for the first connect in a fresh one); past it, or on any failure,
the sentence is the one without the station, with a warning. The two
budgets nest, so a slow Music Assistant costs the station, never the line.
`now_playing` and `/music/playing` call the same helper (`queue_station`)
and the same function (`describe_playing(state, label, station)`), so the
fact line and the tool cannot disagree; `now_playing`'s span records
`music.station_named`. The sentence says what plays, never who started
it: nothing Kronk can read records that.

## Shuffle, and keep playing when the queue ends (2026-09-16)

- **Shuffle** was always in the blueprint: any matched sentence that starts
  with "shuffle" sets shuffle on the player after `play_media`. "Shuffle my
  YouTube playlist X" did not match (`[the ]playlist` only) and fell to
  Kronk, whose tool had no shuffle, so the playlist played in order.
  Two fixes: KRONK change 5 in the blueprint accepts `[my ][the ][youtube
  [music] ]playlist`, and `play_music` gained a `shuffle` flag —
  tool_service sets `media_player.shuffle_set` after a verified play,
  **on or off every time** (like the blueprint, so a previous shuffle never
  leaks into the next album), and reports the player's own `shuffle`
  attribute back; the spoken line says "shuffled" only if the player says so.
- **Keep playing after the song/playlist ends** — two MA features, both
  supported by YouTube Music (similar-tracks), not by Pandora:
  *radio mode* per request (blueprint: "... with radio mode"; Kronk's tool
  does not pass it) seeds the queue with the item and keeps adding the
  provider's song-radio picks; *Don't stop the music* per player queue
  continues with similar tracks when the queue runs dry. It was turned
  on for the kitchen queue (`up20f83b0ac919`) via the MA API
  `player_queues/dont_stop_the_music` on 2026-09-16. On 2026-11-21 every
  queue read off, the kitchen included
  (`../incidents/INVESTIGATION_2026-11-21_cracker_radio.md`); whether an MA
  restart dropped it or someone turned it off is not known. Turning it back
  on is an MA setting, the operator's call.
- Gotcha kept from the same day: song titles containing "in"/"on" get
  chopped by the blueprint's optional `[(in|on|using) {area_or_player_name}]`
  clause ("The Girl with the Sun in Her Head by Orbital" → media "The Girl
  with the Sun", room "Her Head by Orbital"); it fell through to the kitchen
  and found the track by luck.

## Playback control: stop, pause, resume, skip, volume (2026-09-10)

Plan: `../plans/PLAYBACK_CONTROL_PLAN.md`. `control_music(action)` is a
terminal tool on the home agent next to `play_music`: the model supplies
only the action (and a speaker/room if the user named one); the origin
stamp supplies the speaker that heard the request; tool_service
`/music/control` resolves the target with the same rule as play, calls
the `media_player` service over the websocket helper, and **verifies
the effect** (state reaches paused/playing, or the volume moved) before
answering. **"stop" is pause** — it keeps the queue so "resume" works.
Bare playback verbs ("Stop!", "pause", "skip this song", "louder") are
**pinned** to the home agent by `routing._PLAYBACK_RE` — the coordinator
otherwise answered "Stop what?". Gotchas: MA reports a Sendspin player
`idle` after pause while keeping the queue (resume works from idle);
the spoken label names the player unless its MA device has an HA area.
HA's own "resume" intent sometimes answers first (2 s) — fine, same
result. The ~1 s sentence-trigger fast path is still open (ROADMAP 18).

## Failures are spoken verbatim (2026-09-05)

Plan: `../plans/ERROR_SURFACING_PLAN.md`. Two rules, both structural:

- **tool_service calls HA services over the websocket**, not REST. HA's
  REST API answers a bare "500 Internal Server Error" for any error an
  integration raises during a service call; the websocket returns the
  message ("Playback failed for Portishead Radio - no more tracks
  available"). `ha_call_service()` is the helper; REST stays for reads.
  A failed call is still followed by the playback poll — MA has failed
  the call and played anyway.
- **A delegated specialist's terminal result passes through the
  coordinator untouched.** The home agent ends its turn verbatim on
  `play_music`; the coordinator used to receive that as an ordinary
  `ask_home` result and reword it ("can't play music right now"). Now
  `run_delegated()` reports "ended on a terminal tool" and the
  coordinator ends its own turn with the same text (`terminal_passthrough`
  event). Success sentences pass through the same way.

Limit: the deepest cause (Pandora's HTTP 429 under that Portishead
failure) never leaves MA's own log; HA's message is the most specific
thing obtainable while HA is the broker.

## Gotchas

- `MUSIC_DEFAULT_PLAYER` must be an **MA entity** (`_2`-suffixed, platform
  `music_assistant`) — native Sonos/Cast entities can't be driven by MA.
  Discovery keys on the integration, not on `mass_player_type`: an
  unavailable player drops its attributes.
- The blueprint matches **exact MA player names**: "sonos move" ≠ "Sonos Move
  Derp" → silently plays on the default player. Fix: rename the player in
  MA's UI (entity_id survives renames).
- Blueprint grammar traps: "play the album X **by Y**" stuffs Y into the
  media name; it needs "by the **artist** Y".
- MA 2.8.8's YT Music provider can 500 transiently (`ytmusicapi has no
  attribute YTMusicError` — upstream bug). tool_service logs the full body,
  speaks one clean sentence. **Observed 2026-09-04: `play_media` can
  return 500 and still start playback** ("put on some jazz" — Kronk said
  it failed while the kitchen played). Follow-up on the roadmap: on a
  5xx, poll for `playing` before declaring failure (tenet 6 cuts both
  ways).

- **Local library credits come from the album-artist tag, and ours has
  none.** MA's filesystem provider setting "Action when a track is
  missing the Albumartist ID3 tag" defaults to *Use Various Artists*;
  with that, 85% of the NAS albums were "Various Artists" and "album X
  by Y" resolved to the YouTube Music copy instead of the local one.
  Set to *Use Track artist(s)* (2026-09-15). Name resolution
  (`music_assistant_client.get_item_by_name`) is exact-match on the
  library first, then a provider search — a misheard word never matches
  locally, and streaming search is more forgiving than the library.
- **A rescan does not re-read unchanged files** (size+mtime checksum),
  so a provider setting that changes how files are parsed only applies
  after removing and re-adding the provider — and **removing a
  filesystem provider makes MA reset the whole library database** and
  re-sync every provider, quietly. Back up `/data/library.db` and
  `settings.json` first; never do it as a side effect.

- **YouTube Music runs as a dedicated Google account (2026-10-02).** MA's
  provider searches with the account cookie, so every voice request (often
  one search per media type) landed in the operator's YouTube search
  history. The provider now uses a Kronk-owned account (search history
  off). Cookie recipe: private window, sign in as that account only,
  DevTools → Network → a `browse` request → copy the whole `cookie` header,
  close the window without signing out, paste into the provider's
  reconfigure form. Proving which account is live: MA serves provider
  browse from its library DB, the home feed from a 1 h cache, and searches
  from a 7-day cache — only a fresh, unique search shows up in the right
  account's history. The library then follows the new account at the next
  YT sync; the operator's playlists must be shared to it to stay playable.

- **The daily music canary checks the cookie without touching MA (work
  item M50, 2026-12-06).** A dead cookie still streams signed-out (format
  140) while MA calls the provider available, and MA only checks at provider
  load. The canary (`scripts/music_provider_canary.sh`,
  `kronk-music-canary.timer`, 07:00) used to reload the provider daily to
  re-run that check; on 2026-12-06 the reload upgraded yt-dlp in place and
  took YouTube Music down until a restart
  (`docs/incidents/INVESTIGATION_2026-12-06_ytmusic_down.md`). Now it reads
  MA's provider state and `last_error`, greps MA's log since its start for
  "yt-dlp was updated … restart the server", and runs MA's Premium check
  (format 141) in a separate process inside the MA container
  (`scripts/lib/ytmusic_cookie_probe.py`): the stored cookie is decrypted
  in-process and never printed, rotated cookies stay in that process,
  nothing is installed or cached in MA's paths. The push says "paste a
  fresh cookie" for a dead cookie and "MA restart needed (Drew's step)" for
  an in-place upgrade; the canary never restarts MA.

- **Kronk never lets the coordinator answer a music request (2026-10-05).**
  Blueprint misses ("Start an orbital radio station on YouTube Music")
  used to land on the coordinator, which answered with invented refusals
  or copied failure text and no tool call. `_MUSIC_RE` in `routing.py`
  pins request-verb-at-start music phrasings to the home agent (the music
  agent since M43); the play
  tool's verbatim result is what gets spoken. Known miss: a STT-mangled
  verb ("like massive attack radio") still reaches the coordinator.

- **MA 2.11 refuses shuffle on a dynamic radio** ("Cannot change shuffle
  while the queue is in dynamic mode"). The blueprint's shuffle step is
  `continue_on_error: true` (KRONK change 7, 2026-10-07) — without it the
  script aborted after the station had started and Assist said "Done".
  `/music` wraps its own shuffle_set the same way.

## Exact plays only (work item M61-step2, 2026-12-14)

Code plays a named request only when it is an exact match; everything
else goes to the music agent's model as ranked candidates. Until then
`/music` played the top candidate when it scored 0.75 or more and dropped
candidates under 0.70: of 47 production plays (2026-11-28 to 12-14), 4
played the wrong item and 7 were refused while the item existed, both on
those thresholds. Criteria `../sprint/M61-step2-criteria.md`, build report
`../sprint/M61-step2-build.md`.

**The exact rule** (`music_resolve.exact_match`). The candidates are
folded (`fold`: case, accents, punctuation) and merged: the same name,
artist and type on several providers is one item, kept on the provider
the user named, else the household's library copy. The request is exact
when exactly one item matches the name, and the artist and the type when
the call gives them (the artist is one of the credited). Radio compares
with one trailing "radio", "station" or "radio station" off both sides
("Nujabes" with type radio is "Nujabes Radio"). Playlists match on name,
and on the provider when one was named. M43 F7 stays: `artist` equal to
the query with no type is the artist. A title with " by " in it is also
read whole ("Stand by Me"). The check runs on the model's query; the name
cut from the user's sentence (`said`) is searched too and only adds
candidates, never vetoes an exact match. Two items of one name (a title
by two artists, "Pulse" as album and artist with no type) are not exact:
the model chooses. The merge reads an inverted "Last, First" credit as
"First Last" (`music_resolve.artist_key`; fix round 1, F5): the library
holds "Beans and Cornbread" credited both "Louis Jordan" and "Jordan,
Louis". One comma with words on both sides and no "and" or "&" on either,
so "Crosby, Stills & Nash" stays a band.

**No floor.** Anything not exact answers `undecided` with the top eight
ranked candidates (`tools.MAX_CANDIDATES` and tool_service's
`CANDIDATE_CAP`), whatever their score. The scores stay for ranking only;
`resolver.play_min_score`, `coverage_min` and `candidate_min_score` left
`music.yaml` and its schema (a live file that still sets one is refused
and tool_service runs on built-in defaults; the coordinator removes them
from the live files before the deploy). `hint_min_score` stays: it only
decides whether a not-found names "the closest I found".

**No hidden fuzzy plays.** `_pandora_station` (`music/item_by_name`) now
plays its answer only when the name folds equal to the query under the
radio rule: MA's own fallback, its first global search hit, no longer
plays. The lookup uses the model's query (it used the name cut from the
sentence). The literal `play_media` by name is for links and URIs only: a
name with no candidates at all is the honest 502 not-found, and Music
Assistant not answering any search is a 503, "Music Assistant could not
be searched: it did not answer, so nothing was played." The resolver span
`music.resolve`'s `music.outcome` reads `exact`, `candidates`, `nothing`
or `unreachable` (it read `winner` / `below_threshold` / `nothing`).

**What the model is told with the list** (fix round 1, F1). With eight
candidates and no floor, the first test's model answered pick 0 in 15 of
27 rounds, 7 times with the right item first: "Parapstellar Radio" is,
spelled as heard, none of them. The candidate result now carries facts,
in code text (`tools.candidates_text`), then the numbered list, then the
ask: on a voice request (`origin.voice`), that the request came through
speech recognition, which often mishears names, with the sentence as
heard (`origin.said`); "in the household's library" on each candidate the
library holds (tool_service's `library` field, `Candidate.in_library`);
and that the list is ranked, number 1 closest to the name asked. Pick 0
is "none of them could be what the user meant". No floor and no code pick:
the model still chooses.

**Same-named items are named, never "couldn't find"** (fix round 1, F2).
When two or more items match the asked name exactly
(`music_resolve.Resolution.ties`), the not-found is
`_same_name_sentence`: "I found The Division Bell by Pink Floyd and by
Amiteve, and couldn't tell which you meant." It is the 502's detail, the
undecided answer's `not_found` (with `same_name: true`), and what the
music agent says after pick 0 or any undecided ending, as written.

**A genre call gets no candidate round** (fix round 1, F4). A call the
model marks `kind: genre` that the genre plan does not read as a genre
falls through to the named resolver (it has since the resolver,
4394732). It plays an exact name, else ends on the not-found: never a
named pick from search hits. "play some Asset Jazz." played the ytmusic
playlist "Asset" that way in the first test.

**Two searches a turn.** The first candidate list tells the model it may
pick by number, pick 0, or call `play_music` once more with another query
(another spelling, a name it knows). The second list says it is the last;
a third undecided search ends on the "I couldn't tell" sentence
(`music_search_refused`). A pick maps through the latest list. The music
agent's round budget is 4 (`tuning.yaml agent_loop.max_rounds.music`):
search, search, pick, and the speaker-list refusal (M56).

**Home plays exact names only.** Home keeps `play_music` (for a play the
coordinator sends it) without the candidate round, and asks `/music` for
candidates only to name them. A play that is not exact, in a run the
coordinator delegated and offered the hand-back (M62), ends the run by
code with no model round: `ToolResult.handback` carries a note naming the
ask and the five closest ("No exact match for the play "X" by Y (track)
on kitchen; the home specialist plays exact names only, and choosing among
close matches is the music specialist's. Closest: …. Nothing is
playing."), the coordinator gets M62's hand-back result and picks again,
expected `ask_music` (`handback_by_code` event, span attribute
`kronk.handback.by_code`). With no hand-back offered (home pinned, or the
request's one hand-back used) the run ends on the code-written not-found
naming the closest. Home's menu text (`AGENTS["home"]`) offers
"controlling music playback", not "playing music", and its routing hint
drops "play music, songs, albums".

**Latency.** An exact play costs what a play cost before. A candidate
round adds a model round and a second `/music` call: about +2.1 s a round
(`llm_music_round_2` p50 2,097 ms; the 17 rows that went from no round to
one added a median 2.09 s; `../sprint/M61-step2-e2e.md`, criterion 6).
The before-bench (47 graded plays, dev,
`docs/bench/music_stages_2026-12-14_m61s2-pre.md`): rows with no candidate
round p50 2.03 s, p90 3.88 s (37 rows); rows with one round p50 4.34 s,
p90 5.05 s (10 rows). A second search adds another round. All inside the
Kronk tier's 15 to 25 s voice budget.

## The house's music, as facts with every music run (work item M61-step3, 2026-12-14)

The music agent knew the speakers (M56) and nothing about the music: not
the stations the house owns, so "Nugivus Radio" could not be read as
Nujabes Radio from a list. Criteria: `../sprint/M61-step3-criteria.md`;
build: `../sprint/M61-step3-build.md`; design: `../sprint/M61-review.md`
section 5.

**The five facts.** tool_service's `GET /music/facts` answers five blocks,
each with its own outcome (`built`, `empty`, `failed`) and count:

| Block | Source | Where in the prompt |
|---|---|---|
| `stations` | every MA library radio (`music/radios/library_items`), name and provider from `provider_mappings` | system text |
| `playlists` | every MA library playlist (`music/playlists/library_items`) | system text |
| `taste` | `music_taste.yaml`'s love, never and genre words; the top 15 learned artists (`taste.top_artists`, `/music/taste/profile`'s order) | system text |
| `recent` | `music/recently_played_items`, `limit` 10, `user_initiated_only` true: the household's asks (a station, an album), newest first; name, media type, provider | time message |
| `services` | each music provider configured and enabled in MA (`config/providers`, never with values) with up or down from `providers` (`available`; configured but not loaded is down), by MA's provider name | time message |

The speakers come from M56's read, what plays from M60's line; the music
agent now carries `playing_line` and reuses a read the coordinator made in
the same request. No artist or album lists (1,563 artists and 1,372 albums
do not fit), and nothing is spelled for a particular mishearing.

**Placement, and why: the prefix cache.** llama.cpp keeps the longest
prefix equal to the last prompt. The system text holds what changes
rarely, sorted so the same library gives the same bytes: the prompt,
`kronk_facts`, the speaker block, then stations, playlists, taste. The time
message, after the history, holds what changes by the minute: the time,
what plays, the heard room (moved out of the speaker block, where a
request from another room re-evaluated every fact after it and the tool
block), recent plays, services. Each block opens with one bracketed line
saying what it is ("[Radio stations in the house's Music Assistant
library, by service]"), never an instruction; the music prompt is
unchanged. Stations and playlists are one name per line under their
provider's name: two live station names carry commas ("90s, 2000s,
Today's Hits Radio"), and a name stands alone on its line with nothing
after it (M56's lesson). Taste lists join with "; ".

**The reads and their bounds.** `/music/facts` runs its reads concurrently,
each on its own MA websocket (stations, playlists, recent, the two
provider reads; taste off the event loop through `db_readonly`, so the
facts read creates nothing), under 800 ms; a block whose read fails or has
not answered by then is `failed` with its cause and the others still
answer. Read live per request, no cache. The three MA commands it added
to `MA_READ_COMMANDS` are reads (`LIBRARY_READ`, `PROVIDERS_READ`,
`CONFIG_PROVIDERS_READ`), by exact name; `ma_read` refuses
`config/providers` with `include_values`. On the orchestrator side the
facts read, the speaker read and the playing read run together
(`agents.music_reads`) under one 1 s bound, as M56 and M60.

**Fails soft.** A failed block is left out of the prompt and logs one
warning naming the block and its cause ("music facts: stations left out of
the music agent's prompt: …"); an empty block adds nothing; the run goes
on. With every read failed, an exact ask plays as before. Span attributes
on `agent.music`: `music.facts.<block>` (`built`, `empty`, `failed`) and
`music.facts.<block>_count` for the five blocks, `music.facts_ms`.

**Measured on dev (2026-12-14).** Today 50 stations, 21 playlists, 10
recent plays, taste 16 (one genre word, 15 artists), 5 services, all up.
`/music/facts` answers in 21 to 39 ms; `music.facts_ms` 49 to 50 ms from
the orchestrator. The system text grew from about 2,460 to 4,588
characters; the time message by about 630. The music agent's round-1
prompt: 2,271 tokens uncached (prompt evaluation 634 ms), against 1,343
tokens (397 ms) for the uncached row of step 2's after-bench and 1,542 p50
over its 46 rows: about +730 tokens, about +0.24 s when the cache misses.
On the 47-row bench (M61-step3-e2e.md, criterion 5), rows that play an
exact match in both runs (n 19) went from 1.35 s to 1.77 s p50, +0.42 s
(median per-row change +0.38 s): the reads add about 40 ms before round 1,
a cache miss about 200 ms of prompt evaluation, and the rest is the model
writing a little more before its call. Round-1 prompt tokens p50 1,542 to
2,273; cached share 72.1 % to 70.4 %; `music.facts_ms` p50 48 ms.

## Refreshing the stations and playlists (work item M61-step4, 2026-12-14)

Music Assistant re-reads the house's Pandora stations and YouTube Music
playlists on its own every 12 hours, so a station made this morning is on
neither list in the facts. The music agent can ask for that re-read now.
Criteria: `../sprint/M61-step4-criteria.md`; build:
`../sprint/M61-step4-build.md`; design: `../sprint/M61-criteria.md`
rulings 1.7, 2.4 and 6.

**The tool.** `refresh_music_library`, the music agent's only (home and
the coordinator do not get it): no arguments, not terminal. Its
description states what it does as facts (re-reads the Pandora stations
and YouTube Music playlists the accounts have; MA otherwise does it every
12 hours; it does not search and plays nothing). The result is one block:
what was refreshed and how long it took, the station and playlist names
added (or "none"), the counts after; or `[No refresh: <reason>.]`; or
`[refresh_music_library error: <cause>]` (flagged failed). The system text
is not rewritten mid-run, so the cached prefix stays; the added names
reach the model in the tool result. The music prompt is unchanged; the
music round budget is 4 (ruling 1.7: refresh, play, pick, refusal).

**The route.** tool_service `POST /music/refresh`, no body, always 200
with an `outcome`:

1. The cap (below): `capped_busy` or `capped_window`, answered at once.
2. Targets from `providers`: each loaded, available provider whose
   **domain** is in `MUSIC_REFRESH_TARGETS` (`pandora` → radio, `ytmusic`
   and `spotify` → playlist), by instance id. None: `no_provider`.
3. If a target's sync task (`music_sync_<instance_id>_<type>`, read with
   `tasks/get`) is pending or running: `skipped_running`, nothing sent.
4. Read the station and playlist lists (step 3's readers), send
   `music/sync` once with the targets' media types and instance ids, poll
   `tasks/get` every 0.25 s until no returned task is pending or running,
   at most 10 s, read both lists again.
5. Answer `synced` (or `timeout` when the 10 s ran out; the lists are
   read anyway and say what MA had by then), the targets, each task's final
   status, `ms`, and for stations and playlists the count after and the
   names added and removed (compared folded, as the facts sort).

A read or the sync failing answers `failed` with its cause. Each MA read's
reply wait is 2 s, so the route answers inside the tool's 20 s timeout
(`tool_timeouts.per_tool.refresh_music_library`, a code default).

**Why not the NAS.** A sync of `filesystem_local` rescans the whole music
share (M61 ruling 6), so it is not in the table and is never sent, loaded
or not. MA syncs every media type listed for every provider listed,
skipping a pair the provider does not support: Pandora declares library
radios only, YouTube Music and Spotify library playlists only, so the
cross product is the table. `music/sync` is sent from one function,
`_send_music_sync`, which builds its arguments from the targets and
refuses an empty or foreign list (MA reads no `providers` as every
provider). `ma_read` stays reads: `tasks/get` joined `MA_READ_COMMANDS`
by exact name (`SYSTEM_READ`); `music/sync`, `tasks/run`, `tasks/cancel`
and every other `tasks/*` write are refused there.

**The cap**, in tool_service's memory (tenet 4): one refresh at a time
(`capped_busy`), and one per 600 s, counted from the last call that sent a
sync, or in dry run would have (`capped_window`, with the minutes since
and the time it frees). Refusals, skips and `no_provider` do not start the
window; a sync that was sent and then failed does. A tool_service restart
clears it; MA's own 12-hour schedule bounds the cost. **Once per request**
is the orchestrator's: the run's `tools.Turn` holds the first call's
outcome, and a second call answers from it without a request to
tool_service. The same call repeated exactly (no arguments both times)
meets the loop's M43 duplicate rule first and ends the run on the music
agent's no-answer sentence.

**Dry run.** Under `MUSIC_DRY_RUN=1` the route makes every read and sends
no `music/sync`: it logs the sync it would have sent ("music refresh: dry
run, would send music/sync media_types=['playlist', 'radio']
providers=['ytmusic--kGmHoQDn', 'pandora']") and answers `dry_run` with
the lists as read. The cap applies, so tests on dev see it. On dev
(2026-12-14): `dry_run`, 50 stations, 21 playlists, 36 ms; the second
call `capped_window`.

**Telemetry.** A `music.refresh` span in tool_service:
`music.refresh.outcome`, `music.refresh.targets` ("Pandora/radio"),
`music.refresh.ms`, `music.refresh.stations_added`,
`music.refresh.playlists_added`. The orchestrator's `tool_complete` event
for the call carries `outcome`, and its `tool.refresh_music_library` span
`kronk.tool.outcome`. A refused or failed refresh logs one warning naming
the reason ("music refresh: capped_window: …").

**Latency (estimate, until the after-bench measures it).** Only a run
that calls the tool pays: one more music round (about +1.6 s p50,
`llm_music_round_2`), the sync (0.1 to 0.4 s by MA's own task timings)
and two list reads (about 20 ms). Every music run's tool block grows by
the one definition, cached after the first request.

## Blog hooks

- One decision-maker for music: a parser that reads rooms from the
  right-hand end, a decision order with one function per step, and the
  model kept for a single two-word question (0.3 s with thinking off).
- Shadow mode that cannot play by construction: hand the shadow a
  read-only function, not a flag.
- The selection effect: what reaches the fallback path is what the fast
  path could not read, so a rules-only shadow mostly declines it.

- Terminal tools: when prompt engineering loses to a 4B model, change the
  loop, not the prompt.
- An agent that cannot speak (M43): `tool_choice: "required"` on every
  round and code-written endings, so a false "Now playing" with no tool
  call is not a prompt problem any more but an impossible state.
- Facts, not rungs (M56): a model that was never told which speakers exist
  cannot pick the right one; give it the list, let it pick, and let code
  check the pick and send a wrong one back once.
- The model answered "what's playing" from yesterday's reply (M60): a
  history with no ages looks like the present. One live line of what each
  speaker plays, with every request, after the history, so the present is
  the newest fact in the prompt.
- The facts the model needs, placed for the cache (M61-step3): what
  changes rarely in the system text, sorted, what changes by the minute
  after the history; one moved line (the heard room) keeps the system
  text and the tool block the same bytes from one room to the next.
- The one write, kept narrow (M61-step4): the agent may refresh MA's
  library, but the providers come from a constant table, the call from one
  function, and the cap from code; the model only decides when.
- A threshold fails both ways (M61-step2): 0.75 played a title with the
  artist word ignored and refused a near miss the model would have
  caught. Code decides only what it can decide exactly; the model gets the
  rest as a numbered list, with no floor in front of it.
- Picking by number, not URI: the 4B model copying `ytmusic://album/MPREb_…`
  is the weakest step, so the list is numbered and an unoffered item cannot
  be expressed at all.
- A title that holds the word "on": why "Spirit on the Water" broke a
  sentence grammar, and the one-line rung that sent it to the wrong room.
- "HTTP 200 means nothing": verifying async playback actually started.
- Two-tier voice design: strict-grammar fast path + LLM fuzzy fallback.
