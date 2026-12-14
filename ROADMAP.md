# Kronk Roadmap

**This is the single source of truth for "what's next."** If a feature idea,
open item, or half-plan isn't on this page (or linked from it), it isn't on
the roadmap. The README's Roadmap section points here; `TECH_DEBT.md` tracks
what's *wrong* (this page tracks what's *wanted*); `docs/plans/` holds design
docs; `docs/features/` holds docs for shipped features.

Conventions:
- **Admission (operator, 2026-11-04):** an item goes on this page only if it
  matters and is worth doing. A defect found in passing is fixed, recorded in
  its incident doc, or dropped; it is not parked here. Pruned 2026-11-04 from
  57 open entries to 14.
- An entry is at most a few lines: what, status, why, a link. History and
  evidence live in the plan and incident docs.
- **Now** holds only work in flight. Items move Later → Next → Now → Shipped;
  anything bigger than a day gets a plan doc in `docs/plans/` before build
  (for a work item run under `docs/sprint/WORKFLOW.md`, its criteria file
  is the plan doc).
- When something ships: distill the plan/journal into `docs/features/<name>.md`
  (including a "blog hooks" section), mark the plan doc shipped, move the line
  here to Shipped, and add/refresh the `docs/BLOG_TOPICS.md` entry.
- Entries are no longer numbered. Older docs that cite "item N" refer to the
  page before the 2026-11-04 prune (commit `3bfabe8`).

---

## Now — in flight

- **Home Assistant major upgrade** — 2026.5.4 to 2026.11.2, the first
  major under the upgrade cadence. Waits for Drew's greenlight and a
  window: `docs/upgrades/2026-11-18.md`, `docs/runbooks/major-upgrade.md`.

- **Kronk's voice: TTS trial** *(sprint M20, bench run 2026-11-18)* —
  a go/no-go on replacing Piper, voice customization counted as a benefit.
  Done without clips: speed, stability, idle GPU and model slowdown with
  preset voices (`docs/bench/tts_bench_2026-11-18.md`). Provisional:
  Chatterbox and Turbo no-go here (slow first audio, ROCm idle-spin);
  Pocket TTS (MisterEcks server) passes so far. Waits for Drew's voice clips
  for the cloning run and the household listening test; material in
  `~/kronk-tts-trial/samples/`. `docs/sprint/M20-build.md`.

## Next — agreed, not started

- **Music selection refinement** — Kronk plays what was meant, not the
  literal words. Done 2026-11-08: the household's stations imported to the
  Kronk Pandora account; blueprint change 11 asks MA for `"<name> Radio"`
  (owned station = exact library hit) and hands a rejected radio play to
  Kronk's station scoring; Kronk reads "radio" and the station name from the
  user's sentence, not the model's arguments. MA's `offer_new_stations` is
  on (operator, 2026-11-08: Kronk must be able to create stations, wrong
  ones accepted as the cost). Next: creation only on an explicit ask ("make
  a station from X") — the blueprint plays owned stations from
  `music_assistant.get_library` and hands everything else to Kronk, Kronk
  plays a seed only on an explicit create. No new MA code; the song-title seed ranking
  goes upstream (`INVESTIGATION_2026-11-07_ma_pandora_and_ui.md`).
  *Why: four radio misfires in three weeks, two of them wrong successes.*
- **One music path: the model plans every play** *(Drew, 2026-11-28)* —
  every spoken play goes to a Kronk music agent that searches and plays
  through tools; the HA blueprint only hands the sentence over. Measure
  first (M42, shipped 2026-11-28: `docs/features/music-measurement.md`,
  baselines in `docs/bench/music_stages_2026-11-28_*`), then the path
  (M43, shipped 2026-11-28 for track and album; the other blueprint types
  follow as a second stage), then speed by the measured breakdown (M44, shipped 2026-11-28: the play verify reads at once, then every 0.25 s; reasoning off for the music agent tried and reverted, it breaks tool calls on llama.cpp b9611). The M11 decision path (shadow, `/music/say`) and `/music/voice` retire with M61 step 1 (built 2026-12-14); the `/settings` corpus check's music half is the resolver layer since.
  `docs/plans/MUSIC_ONE_PATH_PLAN.md`.
  *Why: the blueprint's grammar keeps playing the wrong item and calling it
  success ("Spirit on the Water", 2026-11-28).*
- **Remove Ollama: the deletes** — the unit is stopped and the library
  directory renamed aside (Drew, 2026-11-24); dev Whisper and Talkie
  started clean without it. Left, with sudo: `/usr/share/ollama` (241 GB),
  `/usr/local/lib/ollama.removed`, `/usr/local/bin/ollama`, the unit file,
  three April unit files and the user. `docs/sprint/PROMOTIONS.md`, "M26".
- **Voice accuracy** — track and improve STT accuracy on real household
  speech. Known misses: "Played the album…" (rid `2881890a`), "stop" →
  "What's up?", Satellite1 "pause" → "Pasta". Capture real utterances first,
  then bench candidates against them one at a time (Parakeet TDT via
  sherpa-onnx on CPU, already supported by the installed
  `wyoming-faster-whisper` 3.1.0; distil-large-v3.5; VAD filter). Switch only
  on fewer command-form errors at no worse p95 latency. Capture built in
  sprint M12 (`docs/features/voice-capture.md`): transcripts in traces, two
  weeks of puck audio, a wrong-action mark, the labelling sheet; the
  recordings and the ~200 hand labels are what the bench runs on.
  Sprint M13 (built 2026-11-18): the household vocabulary prompt
  (`scripts/build_stt_prompt.py`) on a second, dev-only Whisper instance
  that HA's `kronk-dev` pipeline uses, and the bench that decides it
  (`scripts/stt_prompt_bench.py`, reads the M12 sheet). Production's
  Whisper has no prompt until the labelled clips show WER and command-form
  errors better at the same p95 latency; that call is Drew's
  (`docs/sprint/M13-build.md`, "Deciding production").
- **SearXNG stays healthy** — search must not silently degrade (a lapsed pin
  made every search junk for a month). Built 2026-10-05: weekly
  `kronk-searxng-canary.timer` and `docs/runbooks/searxng-bump.md`. Hand-run
  once so far (2026-11-09, `INVESTIGATION_2026-11-09_search.md`). Patch
  bumps are part of the monthly patch run since sprint M18; the canary
  stays.

- **Build workflow: agent isolation and code gates** *(admitted
  2026-11-24)* — four changes to how work items are built, from the
  comparison recorded in `docs/sprint/WORKFLOW.md` ("Where the steps came
  from"). In this order, each its own work item:
  1. **Auto permission mode for agents**, in place of skipped permissions.
     Trial on one work item first: does an unattended agent in a herdr
     pane stall on a refused action. *Why: three guard-rail breaches in
     the 2026-11 run (M5, M16, M20), none stopped by the brief.*
  2. **A git worktree per build and fix agent.** Work reaches `main` only
     by merge, so `main` stays clean for the monthly patch run. Open: the
     one dev pair builds from the working tree, so tests stay one at a
     time unless it can be pointed at a worktree.
  3. **A land gate in code.** Rebase the agent's branch, run the suite
     once, merge on green, refuse on red, record the run. Needs 2.
  4. **Release as code.** A merge is tagged, deployed, verified and, on a
     failed check, rolled back to the previous tag with no session in the
     loop. First piece: automatic rollback in `scripts/deploy_tag.sh`
     (today it stops and says to redeploy the previous tag). Open before
     the rest is designed: picking a quiet moment (the patch run's check),
     and items that also need an HA change or a host unit, which code may
     not do.

## Later — wanted

- **Shopping list** — HA owns the list, Kronk speaks and shows it, an
  encrypted read-only copy on Netlify for the family, no inbound traffic.
  Approved 2026-09-17, parked 2026-09-19. Includes one planned HA restart.
  `docs/plans/SHOPPING_LIST_PLAN.md`.
- **Per-client web UI sessions** — every browser shares the one `webui`
  session today. Operator decision pending: per device, per conversation, or
  threads shared across devices. *Why: two devices on one thread interleave.*
- **Instant Pot cook times** — "how long for black beans?" answered from a
  curated local table behind a home-agent tool, not model recall or web
  search. Honest "not in my table" fallback.
- **MagicMirror read-only investigation** — the devops agent answers
  questions about the mirror through the audited read-only `remote_exec`
  path and makes no changes. Open, in order: pick the model (Ministral Q4
  next; `docs/bench/devops_bench_2026-09-14_*`), voice-shaped answers,
  a test battery, satellite routing. The classifier quirks are closed:
  `git -C` and quoted pipes were classifier bugs, fixed in sprint item M3
  (`docs/sprint/M3-build.md`); `2>/dev/null` and `2>&1` are accepted since
  M3 fix 1 (`docs/sprint/M3-fix1.md`); `journalctl --user` is Pi behaviour, not a
  classifier bug (user-unit logs land in the system journal there, so read
  them with `journalctl -u <unit>`).
- **Wi-Fi visibility for the satellites** — a ping-history probe for the
  named satellites, plus HA's UniFi Network integration on the read-only
  account in `.env`. *Why: the 2026-09-30 stutter took a console login and
  three rounds of pings to diagnose* (`INVESTIGATION_2026-09-30_kitchen_stutter.md`).

## Chores

- **Dirty MagicMirror modules** — the 2026-10-24 update skipped
  MMM-DarkSkyRadar and MMM-RAIN-RADAR as dirty. Investigate read-only via
  `/ops/exec`; any change on the Pi needs the operator's per-action go.

## Shipped

Newest first; feature docs in `docs/features/`. A line for a work item
points at its checks, `docs/sprint/<item>-promote.md` (items before M34:
`docs/sprint/PROMOTIONS.md`).

- **A delegated agent can hand an ask back** *(2026-12-14, work item M62)* —
  an agent the coordinator delegated to can end its turn with a note that
  its tools cannot do the ask; the coordinator picks again (another agent,
  its own answer, or an honest decline). Once per request, the agent that
  handed back is not asked again, and the note is never spoken. Music is
  not offered it. `docs/features/agents-as-tools-routing.md`,
  `docs/sprint/M62-promote.md`.

- **The M11 music decision path is retired** *(2026-12-14, work item M61,
  step 1 of 4)* — the shadow, `POST /music/say`, `POST /music/voice`,
  `MUSIC_SHADOW` and the `decision:` config block are gone; the
  `/settings` check of a `music.yaml` save runs the corpus through the
  live resolver. What `/music` plays and says is unchanged. Step 2
  (M61-step2, 2026-12-14): code plays only an exact match (one item
  matches the model's query; name, and artist and type when given; radio
  ignores a trailing "radio"/"station"); anything else goes to the music
  agent as up to 8 ranked candidates with no score floor, the model told
  the words were heard by speech recognition and which items the house
  owns. The fuzzy auto-play, the threshold refusals and the Pandora
  fallback hit are gone; home plays exact matches only and hands the rest
  back by code. On the 47 graded production plays: right 34 → 33, wrong
  played as success 4 → 2, honest not-found 9 → 12; the criteria's bar was
  missed and Drew ordered it promoted, step 3 re-measuring. Step 3
  (M61-step3, 2026-12-14): the music agent gets the house's music as
  facts with every run (the library's stations and playlists, what each
  speaker plays, the last 10 asked plays, taste, which services are up),
  read live in about 50 ms and placed for the prefix cache; on the 47,
  production failures right 2 → 6 of 11, the rest unchanged; two misheard
  stations still refused with the right one listed first (Drew: promote
  as is). Step 4 (M61-step4) follows.
  `docs/features/voice-music-control.md`, `docs/sprint/M61-promote.md`,
  `docs/sprint/M61-step2-promote.md`, `docs/sprint/M61-step3-promote.md`.

- **Nightly AI-artist review** *(2026-12-13, work item M58)* — each night
  at 04:20 Kronk reads the artists the house played from HA's history,
  gathers MusicBrainz and search facts, and a batch-only `artist_check`
  agent decides the artists with a signal; suspects are listed on
  `/ai-artists` for Drew to block or dismiss, and a blocked artist is kept
  out of Kronk's own picks. The review sends nothing to Music Assistant.
  The guard (M58-step2, 2026-12-13), off until Drew switches it on at
  `/ai-artists`, thumbs down and skips a blocked artist's track when a
  Pandora station or autoplay picked it, never one someone asked for.
  `docs/features/ai-artist-review.md`, `docs/sprint/M58-promote.md`,
  `docs/sprint/M58-step2-promote.md`.

- **"What's playing" is answered from the speakers** *(2026-12-13, work
  item M60)* — every coordinator and home-agent request carries one line
  of what each Music Assistant speaker plays, read once per request; a
  Pandora station's track is described as a track on that station.
  `docs/features/voice-music-control.md`, `docs/sprint/M60-promote.md`.

- **One page lists every Kronk page** *(2026-12-13, work item M57)* —
  `/pages` lists every Kronk page from one registry with what it is for,
  plus Home Assistant, Music Assistant, Grafana and the dev copies, and
  every page links back to it. `docs/features/pages-hub.md`,
  `docs/sprint/M57-promote.md`.

- **The music agent picks the speaker from the house's live speaker list**
  *(2026-12-13, work item M56)* — every music request carries the house's
  speakers and rooms; the model picks, and tool_service plays only a
  name or room on the list, sending an unknown name back once before it
  says so; the blueprint's appended room is read as where the request was
  heard. `docs/sprint/M56-promote.md`.

- **The patch run re-asks a failing replay sentence and names a failing
  test** *(2026-12-08, work item M55)* — a replay row that fails once is
  asked again before anything rolls back; tempo and grafana are judged on
  image, health and stack checks without the suite or the voice replay;
  a failed suite's output is kept and its FAILED lines quoted.
  `docs/sprint/M55-promote.md`.

- **The patch run vets every version it would apply** *(2026-12-07, work
  item M54)* — before applying, the monthly run looks each target version
  up in OSV, PyPI and GitHub's advisories, holds back any with a finding
  and names it to Drew; `scripts/upgrades.py vet` does the same by hand.
  `docs/sprint/M54-promote.md`.

- **The patch run no longer declines on its own replay** *(2026-12-07,
  work item M53)* — the replay claims every `kronk-dev` run it starts, its
  player guard sets aside a player going unavailable or coming back, an
  exit-3 decline quotes the replay's stop reason, and a month with nothing
  applied lists each night's cause. `docs/sprint/M53-promote.md`.

- **A deploy's config check writes nothing in the release** *(2026-12-06,
  work item M52)* — `scripts/config_check.py` imports the tag's loaders
  with `python -B`, so `plan` and `deploy` leave no `__pycache__` in
  `kronk-releases/<tag>`. `docs/sprint/M52-promote.md`.

- **`/ops/exec`'s read-only commands write nothing on the host**
  *(2026-12-06, work item M51)* — remote read-only commands run with git's
  optional locks and index refresh off and npm's logs, cache and update
  check off; `pm2` is refused on the mirror (it would start a daemon).
  `docs/features/remote-exec.md`, `docs/sprint/M51-promote.md`.

- **The music canary has no side effects** *(2026-12-06, work item M50)* —
  the daily canary reads Music Assistant and checks the YouTube cookie in a
  separate probe process; it no longer reloads the provider (the reload
  upgraded yt-dlp in place and took YouTube Music down on 2026-12-06), and
  it names "MA restart needed" apart from a dead cookie.
  `docs/sprint/M50-promote.md`.

- **Devops knows where the mirror's config lives** *(2026-12-05, work item
  M49)* — devops' prompt names `/home/pi/MagicMirror/config/config.js` for
  questions about what the mirror shows; "the family calendar isn't
  showing" is now answered from the config. `docs/sprint/M49-promote.md`.

- **A calendar question about the magic mirror reaches devops** *(2026-12-05,
  work item M48)* — the coordinator's menu names the mirror's config and
  module diagnosis under devops; `/ops/exec` masks secrets in its output
  (private calendar addresses, API keys), returns up to 20,000 characters
  and says when it cuts. `docs/plans/MAGICMIRROR_PLAN.md`.

- **A handed-off play goes to the room the blueprint named** *(2026-12-05,
  work item M47)* — when the music blueprint hands a play to Kronk with the
  room in the sentence ("… in the Office"), tool_service plays in that
  room even if the model leaves the player out; the play span records
  where the target came from. `docs/features/voice-music-control.md`.

- **Genre requests play what was asked** *(2026-11-29, work item M46)*
  — a genre phrase is matched whole, with spellings folded ("lo-fi" =
  "lofi", "chillhop" = "chill hop"), not rewritten by a mapped word
  inside it and not matched by a broader tag; a service named in the
  request leads; a station-seeded artist plays the household's station.
  "Search YouTube Music for some chill hop" plays a YouTube Music chill
  hop playlist. `docs/features/music-taste.md`.
  `docs/sprint/M46-promote.md`.
- **The gemma server on llama.cpp b12844** *(2026-11-29, work item
  M45)* — the official b12844 Vulkan build replaces b9611 on the same
  flags: uncached prompts processed at 3,363 against 1,578 tok/s; on the
  dev music bench coordinator round 1 p50 2,268 to 1,411 ms, music round
  1 1,731 to 1,396 ms, no-call rows 3 to 0. `README.md`.
  `docs/sprint/M45-promote.md`.
- **The play verify sees the player start at once** *(2026-11-28, work
  item M44)* — after the play call
  returns, the verify reads the player at once and then every
  `verify.poll_s` (0.25 s) instead of waiting a fixed second; production
  `verify_lag` p50 1,003 ms before, 2 ms on the first spoken play after.
  Step 1, reasoning off for the music agent, broke tool calls on llama.cpp
  b9611 and was reverted. `docs/features/voice-music-control.md`.
  `docs/sprint/M44-promote.md`.
- **One music path: a music agent plans every play** *(2026-11-28, work
  item M43)* — a `music` agent (short prompt, `play_music` only, every
  round a forced tool call, code-written answers) takes every play the
  routing table catches; a search that cannot decide offers numbered
  candidates with a way to say none; the HA blueprint hands track and
  album sentences to Kronk behind its `kronk_plans_types` input, so
  "Spirit on the Water" no longer splits into a title and a room.
  `docs/features/voice-music-control.md`. `docs/sprint/M43-promote.md`.
- **Music requests measured per stage** *(2026-11-28, work item M42)* —
  every spoken music request gets one per-stage record from end of speech
  to the player playing, on the blueprint and the Kronk path: llama.cpp's
  own timings on each LLM span, the blueprint hand-off joined to its Kronk
  run, a played-against-asked verdict, a report, Grafana panels and a dev
  bench. The baseline M43 and M44 are measured against.
  `docs/features/music-measurement.md`. `docs/sprint/M42-promote.md`.
- **The PO-token server matches its plugin** *(2026-11-28, work item
  M40)* — `bgutil-pot-provider` moved from 2.0.0 to 2.0.2, the plugin
  version Music Assistant installs; MA no longer warns of the mismatch
  on each YouTube Music load. `docs/sprint/M40-promote.md`.
- **YouTube Music streams again** *(2026-11-27)* — Music Assistant moved
  to stock 2.11.0b11, which installs yt-dlp 2026.11.23 and its fixed
  challenge solver; the wait on yt-dlp/ejs#80 is over. The daily canary
  reports ytmusic available since (2026-11-28 07:02).
  `docs/incidents/INCIDENT_2026-11-27_ytmusic_challenge_solver.md`.
- **The music canary says why a provider is down** *(2026-11-28, work
  item M39)* — the canary's log line and push carry Music Assistant's own
  `last_error` (and the reload error) for each provider it finds down; the
  cookie hint only when the error is about the cookie or login.
  `docs/sprint/M39-promote.md`.
- **The coordinator clears its session between work items**
  *(2026-11-27, work item M41)* — at an item's promotion the coordinator
  arms a one-shot user unit (`scripts/coord_handoff.py arm`) and ends its
  turn; the unit waits for an idle pane with an empty input line, types
  `/clear` through herdr, and sends the resume prompt, so every item
  starts in a fresh session read from the work-state database. Off by
  default (`work.py handoff on|off`). `docs/features/coordinator-handoff.md`.
  `docs/sprint/M41-promote.md`.
- **The clock leaves the system prompt** *(2026-11-27, work item M37)*
  — the time of day is a message of its own just before the request,
  and the weather block states the time its data was fetched, so a
  request with history a minute after the last one reuses the cached
  prompt (home: 4,035 of 4,056 tokens, was 893). A request with no
  history keeps only part (decision #107). `docs/sprint/M37-promote.md`.
- **The status probe asks no model for a completion** *(2026-11-27,
  work item M38)* — `/api/status` reads LiteLLM's liveliness and each
  model server's health from the host exporters' file instead of
  LiteLLM's `/health`, which ran a completion on every server and
  emptied Gemma's prompt cache on every poll of the chat page or
  `/services`. A server down now answers 503 by name.
  `docs/features/resources-live-memory.md`. `docs/sprint/M38-promote.md`.
- **A follow-up can refer to the turn before** *(2026-11-26, work item
  M36)* — a pinned specialist gets the last two exchanges as chat turns
  instead of a text block in its system prompt, so "play that album"
  after "play the album Pulse by Pink Floyd" plays Pulse (typed, and
  through the shims when the client resends the conversation; a spoken
  "play …" is a new conversation in the music blueprint).
  `docs/features/agents-as-tools-routing.md`,
  `docs/incidents/INVESTIGATION_2026-11-26_play_that_album.md`.
  `docs/sprint/M36-promote.md`.
- **`/work` for a wall display** *(2026-11-27, work item M32)* — the
  page polls every 3 s and shows it is alive, survives deploys and
  outages without a touch, and reloads itself after one; every item is a
  row that unfolds to what it is, why (Drew's words), its steps and its
  open leftovers and decisions, patched in place; the item under way
  shows its stations, with motion while an agent works. Three steps,
  three tags (`item-M32-step1` to `-step3`). No display mode until a
  panel is picked. `docs/features/work-page.md`.
  `docs/sprint/M32-promote.md`.
- **`/work` drawn from the work-state database** *(2026-11-26, work
  item M34)* — the page shows what `scripts/work.py` recorded (what is
  under way, the queue in order, promotions with their tags) within a
  minute, from the database's dump; `docs/sprint/PROMOTIONS.md` is
  frozen. `docs/features/work-page.md`, `work-state.md`.
  `docs/sprint/M34-promote.md`.
- **A kept record of what Whisper heard, and "Heard" on `/work`**
  *(2026-11-26, work item M30)* — every voice run kept for good in
  `~/.local/state/kronk-voice/voice_runs.db` (words, reply, route, whole
  trace, its recording), exported from Tempo every minute, backed up
  monthly and weekly; `/work` opens with a folded "Heard" section over
  the last 90 days; production Whisper starts offline. Feature docs:
  `docs/features/voice-dataset.md`, `work-page.md`.
  `docs/sprint/PROMOTIONS.md`, "M30".
- **Time and date in the house's zone** *(2026-11-26, work item M35)* —
  every prompt's "Today is …; the local time is …" line reads
  `KRONK_TZ` (America/New_York), not the container's UTC clock, so
  "tomorrow" asked in the evening is the house's tomorrow; the
  forecast's hourly labels keep the Weather Service's own offset.
  `docs/sprint/PROMOTIONS.md`, "M35".
- **Work-item state and the queue in a database** *(2026-11-25, work
  item M33)* — `scripts/work.py`: items, the ordered queue, steps,
  promotions, leftovers and decisions in one SQLite database outside the
  repo; `resume` for a fresh session, `check` against git and herdr.
  Docs: `docs/features/work-state.md`.
- **Devstral retired** *(2026-11-24, work item M31)* — coding and
  devops run on `gemma-4-e4b`; the server, its catalog entry and the
  `/devstral/` route are gone; 42 GB of memory freed.
  `docs/sprint/PROMOTIONS.md`, "M31".
- **A tool for launching and checking on agents** *(2026-11-24, work
  item M28)* — `scripts/agent.py`: `launch`, `status`, `wait`, `peek`,
  `prompt`, `close`, `list`, one line of JSON each, the guard rails added
  to every brief by the tool. Docs: `docs/features/agent-tool.md`;
  `docs/sprint/PROMOTIONS.md`, "M28".
- **`/work`: the work items in a page** *(2026-11-24, work item M27)* —
  the backlog, each work item under way with its stage (planning,
  reviewing, implementing, testing, fixing, waiting, promoting), and what
  is done, at `kronk/work`. Read every minute from `ROADMAP.md`, the step
  files under `docs/sprint/`, `PROMOTIONS.md`, git tags and herdr's list
  of agents; nothing is kept twice. `docs/features/work-page.md`,
  `docs/sprint/PROMOTIONS.md`, "M27".
- **/resources shows real usage** *(2026-11-24, work item M25)* — every
  figure on the page is measured or read from the running server (context,
  slots, model file, GPU memory and RAM per process, model files on disk,
  GPU busy), with its source and age, and withheld when the source is
  stale; calls and tokens per model over 24 hours; loading it no longer
  runs a model completion on every server. The hand-written `kronk:`
  blocks are gone from the catalog. `docs/features/resources-live-memory.md`,
  `docs/sprint/PROMOTIONS.md`, "M25".
- **Kronk's own ROCm libraries** *(2026-11-24, work item M26)* — both
  Whisper units and Talkie load ROCm 7.2 libraries extracted from the
  image they were built in (`scripts/build_rocm_libs.sh`, pinned by
  digest, with a manifest), in `~/services/rocm-7.2`, in place of the
  rebuild they had borrowed from Ollama's install. `README.md`,
  `docs/sprint/PROMOTIONS.md`, "M26".
- **Reclaim storage and memory; Talkie kept** *(2026-11-24, work item
  M24)* — the retired model servers (gemma-3-4b, bonsai, mistral-nemo,
  devstral Q8) are gone from the host, the repo and the catalog; 212 GB of
  unused GGUF files deleted; about 4 GB of GPU memory freed. Talkie runs
  again, on the CPU, and answers "ask talkie …" on every route, capped at
  120 tokens when spoken. `docs/sprint/PROMOTIONS.md`, "M24".
- **`refactor` merged to `main`** *(2026-11-21)* — the last step of the
  2026-11 run. The working tree stays on `main`, and
  `~/.config/kronk/upgrade.env` names `main`, the branch the monthly
  patch run expects (`docs/features/upgrade-cadence.md`).
- **The queue incident** *(2026-11-21, sprint M23)* — every play states
  `enqueue: replace` (tool_service and blueprint change 15), so a single
  track no longer hands the speaker back to the earlier queue; Kronk's own
  picks are left out of what the nightly taste learning reads, so a pick
  no longer reinforces itself. A guard that refuses a request the model
  stripped down to "music" is built and off
  (`stripped_request.refuse`): in two tests it refused ordinary requests
  for music. `docs/incidents/INVESTIGATION_2026-11-21_cracker_radio.md`,
  `docs/features/music-taste.md`.
- **The basement hand-off** *(2026-11-21, sprint M22)* — the blueprint
  (change 14) names the satellite's room only when that room's one speaker
  is the satellite's own, and its own player otherwise; tool_service says
  "The <room> has no Music Assistant speaker" instead of "unknown room",
  and a play that falls to the default from a room without a speaker says
  why. A read-only registry check: `scripts/satellite_area_check.py`.
  `docs/incidents/INVESTIGATION_2026-11-19_basement_aerosmith.md`,
  `docs/features/voice-music-control.md`.
- **Backups** *(2026-11-20, sprint M16 and M16b)* — a monthly config tar
  (about 5 MB: secrets, HA `.storage`, live config, units, `solar.db`,
  Music Assistant's login database and playlists, the model checksum list)
  and a weekly archive of the voice recordings to the NAS share, with a
  daily stale check and a restore runbook (`docs/runbooks/restore.md`)
  shown once from the NAS tar on scratch containers. The share is mounted
  and the three timers are on. The tar is not encrypted (Drew's decision,
  2026-11-21: not needed; secrets are in the clear on the NAS).
  `docs/features/backups.md`.
- **Upgrade cadence** *(2026-11-18, sprint M18)* — a monthly run applies
  patch releases and reports them; a quarterly check writes a
  major-upgrade report and asks Drew for a window. Timers installed; first
  monthly run 2026-12-01. Open: the notice path when HA itself failed
  (built default: status file and `/services` warning).
  `docs/features/upgrade-cadence.md`.
- **`/settings` page and live config directories** *(2026-11-18, sprint
  M21)* — every prompt and tuning value in effect on one page. Live on
  production, read-only until Drew runs `scripts/settings_passphrase.sh`
  and production is redeployed. `docs/features/config-directory.md`.
- **Refactor sprint** *(2026-11-15 to 2026-11-21)* — what was promoted,
  when and from which tag: `docs/sprint/PROMOTIONS.md`. In short: tagged
  deploys from release directories and a dev pair (M17); removal of the
  retired services (M1, M1b); ops and fetch guards (M3, M4, M4b, M5;
  `docs/features/fetch-address-block.md`); the voice signal on its own
  mount (M2); direct dispatch (M7, `docs/features/direct-dispatch.md`);
  the lead-in (M19, `docs/features/lead-in.md`); the messy-transcript gate
  (M14, `docs/features/messy-transcript-gate.md`); the music resolver in
  shadow (M11); the spoken-reply line, sentence streaming off (M8); one
  lock per model server (M9, `docs/features/model-locks.md`); voice
  capture (M12, `docs/features/voice-capture.md`).
- **Telemetry v2** *(2026-11-08)* — every interaction is one OpenTelemetry
  trace: orchestrator pipeline → agent rounds → LLM calls → tool calls,
  continued into tool_service (MA websocket commands, HA service calls, the
  playback-verify wait) by `traceparent`; HA's voice runs (STT, intent, TTS)
  and the music blueprint's runs read by the new `voice_tracer` and linked
  to Kronk's trace by satellite device + time window. Grafana Tempo (90-day
  retention) + Grafana with four provisioned dashboards replace Langfuse
  (six containers, 131 GB of volumes left for the operator to delete).
  `kronk.events` lines carry `trace_id`. See `docs/features/telemetry.md`,
  `docs/plans/TELEMETRY_V2_PLAN.md`, `docs/plans/TELEMETRY_V2_REPORT.md`.
- **Music that knows the household** *(2026-10-21)* — named requests resolve
  through search + scoring (misspellings, STT, provider hints, YouTube Music
  links); genre requests ("some deep house", "something chill") pick from
  household taste learned nightly from MA play history, Pandora stations
  and the NAS library, plus an operator-editable `data/music_taste.yaml`
  that "we love X" / "never play X" also write; "not that" plays the next
  pick; skips/stops/long listens on Kronk's picks feed back. The HA music
  blueprint (change 9) hands loose phrasings and failed named plays to
  Kronk. Subsumes the "media_type miss" chore. See
  `docs/features/music-taste.md`, `docs/plans/MUSIC_TASTE_AGENT_PLAN.md`.

- **Pandora station creation** *(2026-10-21; search-cache fix in kronk.9)* —
  "play X radio" creates the Pandora station when it doesn't exist, through
  a patched MA provider in the derived image. Upstream PR pending.
  `docs/plans/PANDORA_CREATE_STATION_PLAN.md`.
- **Music provider canary** *(2026-10-08)* — daily `kronk-music-canary.timer`
  alerts when YouTube Music, Pandora or the NAS provider stops reporting
  available (`INVESTIGATION_2026-10-06_youtube_cookie.md`).
- **Pandora thumbs by voice** *(2026-10-06; on MA's `set_favorite` since
  2026-10-16)* — "thumbs up/down" trains the playing station. See
  `docs/features/pandora-thumbs.md`.
- **SearXNG canary** *(2026-10-05)* — weekly quality and pin-age check with
  a phone alert, plus the bump runbook `docs/runbooks/searxng-bump.md`.
- **Skip on a Pandora station** *(2026-09-19)* — MA 2.11.0b2 serves stations
  as track queues, so `next` works. `INVESTIGATION_2026-09-19_pandora_skip.md`.
- **NAS library credited to the right artists** *(2026-09-15)* — MA's
  filesystem provider set to use track artists when the album-artist tag is
  missing; 910 of 1,063 albums had been "Various Artists".
- **Leaked thinking never reaches the user** *(2026-09-14)* — text a
  model produces in a round that ends with a tool call is retracted by
  the loop before it is spoken or stored (voice drops it, the web UI
  parks it in the stage log, delegations and history get the clean
  text; streaming API shims keep today's behaviour). Trigger: "pause"
  answered with "5. Construct the tool call…" when the reasoning cap
  closed the channel mid-thought. See
  `docs/plans/TOOL_ROUND_RETRACT_PLAN.md`; the cap itself was item 19 on the page before the 2026-11-04 prune.
- **Playback control + now-playing by voice (Kronk tier)** *(2026-09-10,
  2026-09-14)* — `control_music` (stop == pause, effect verified) and
  `now_playing` terminal tools on the home agent, origin-aware, with
  routing pins for bare verbs ("Stop!") and the "what song is this"
  questions; fork change 4 routes station-first phrasing ("Anime Pop
  Radio on Pandora") to MA as radio instead of HA's built-in
  search-and-play, which had been playing YouTube title matches. See
  `docs/plans/PLAYBACK_CONTROL_PLAN.md`, `docs/plans/MUSIC_ACCURACY_PLAN.md`.
- **Real errors reach the speaker** *(2026-09-05)* — the cause of a
  failed play was being dropped three times: HA's REST API answers a
  bare 500 for integration errors (the message lives only in HA's log),
  tool_service spoke a generic sentence, and the coordinator reworded
  the specialist's terminal sentence. Now tool_service calls HA services
  over the **websocket** (which returns the message), speaks it
  verbatim after still verifying playback, and a delegated specialist
  that ended on a terminal tool passes through the coordinator
  untouched (the news_brief rule generalized). Live: "Could not resolve
  Zorblax Fnordwave Nonexistent to playable media item" came out of the
  pipeline word for word. See `docs/plans/ERROR_SURFACING_PLAN.md`.
- **Synology NAS music in Music Assistant** *(2026-09-04)* — the host
  mounts `//atlas.local/music` read-only over SMB (root-only credentials
  under `/etc/kronk/`, `nofail` so a NAS outage never blocks boot) and
  binds it read-only into the MA container with `rslave` propagation;
  MA's local filesystem provider at `/media/nas`. No container
  capabilities — the in-container SMB feature stays off. Three read-only
  layers: NAS user, mount, bind. See `docs/plans/MUSIC_ASSISTANT_PLAN.md`
  Phase 6.
- **Gemma 4 E4B — July-2026 weight refresh** *(2026-09-14)* — Google
  re-issued every Gemma 4 checkpoint on 2026-07-15 (tool-calling and
  chat-template fixes; E4B +8/+6 on two agentic benchmarks); our QAT
  GGUF was the June file. New unsloth QAT UD-Q4_K_XL + MTP drafter,
  hash-verified, stored as `*-202607.gguf` beside the old files for
  rollback. Coordinator battery 28/28, 0 leaks, 112 tok/s (was 104),
  median reasoning 530 chars (was 712); devops battery unchanged
  (22/23). `systemd/llama-gemma4-e4b.service` and the live unit point
  at the new files; restarted and verified through `/api/chat`.
- **Model bench — K2 Horizon vs incumbents, no swap** *(item 11,
  2026-09-03)* — Gemma 4 12B tied E4B at half the speed; K2-Horizon-7B
  (IFM's llama.cpp fork, own quants) tied-minus-one at a quarter to a
  third of the speed and keeps its thinking out of the reply only at
  `reasoning_effort=high`; ties Devstral on the devops battery at 2.6×
  tok/s but equal wall-clock; answers more research questions than E4B
  but confabulated stale officeholders where E4B abstained. Harness
  `scripts/coordinator_model_bench.py` stays. Revisit when upstream
  llama.cpp parses K2's fast-thinking markers or IFM ships a draft
  head/QAT checkpoint. See `docs/plans/MODEL_BENCH_K2_HORIZON_PLAN.md`.
- **Voice music plays on the device that asked (Kronk tier)**
  *(2026-09-04)* — HA stamps the requesting satellite's device id and
  area onto the prompt it already sends (one Jinja line in the Ollama
  conversation instructions); the shim reads that line into a
  request-scoped origin (`orchestrator/origin.py`), the play tool passes
  it to tool_service, which resolves named player → named room → own
  device (MAC join) → own room → default, matching the blueprint fork.
  Verified live: "put on some aerosmith" from the office played in the
  office. Finding: HA's built-in `HassMediaSearchAndPlay` intent is a
  third, area-aware local tier ahead of both. See
  `docs/features/voice-music-control.md`,
  `docs/plans/VOICE_MUSIC_ORIGIN_KRONK_PLAN.md`.
- **Voice music plays on the device that asked (HA tier)** *(2026-09-04)*
  — a Kronk fork of the MA voice blueprint resolves named player → named
  room → **own device** (MAC join) → own room → default, prefers a room's
  sync group, and says "playing in the Office" instead of reading device
  names. Verified by pipeline runs as each satellite; the group rung
  awaits the second kitchen satellite. Maintenance line: re-apply the
  three marked changes when MA updates the blueprint. See
  `docs/features/voice-music-control.md`,
  `docs/plans/VOICE_MUSIC_DEVICE_FIRST_PLAN.md`.
- **Music players discovered from HA** *(2026-09-04)* — the compose-side
  player map is gone; the play tool asks HA for every Music Assistant
  player with its area and resolves spoken speaker/room in the MA
  blueprint's own order (name → area → origin area → default), so a new
  satellite only needs an area in HA. `origin_area` slot reserved for
  "play from the device that asked". See
  `docs/features/voice-music-control.md`,
  `docs/plans/MUSIC_PLAYERS_FROM_HA_PLAN.md`.
- **Solar dashboard** *(2026-08-27)* — `/solar` page: now-strip, power
  curve, daily energy bars, and the inverter-health heatmap with
  per-panel drill-down (1/7/30/90-day windows); `GET /solar/series`
  aggregation endpoint; zero new dependencies. Counter baseline shipped
  with it: every poll now snapshots `site_load_en`/`net_en` alongside
  `pv_en` — this install mirrors them (no consumption CTs), so
  consumption views are gated until the data is real, but history counts
  from today. See `docs/features/solar-viz.md`,
  `docs/plans/SOLAR_VIZ_PLAN.md`.
- **Render profiles** *(2026-08-25)* — canonical markdown inside, one
  render seam at the transport boundary: display (default) passes
  through, speech (`/voice` mount, an explicit client declaration)
  deterministically scrubs markdown for TTS. HA's Ollama integration
  re-pointed at `/voice` via storage edit (main entry not reconfigurable
  by API), so all voice devices ride the speech profile with no
  per-device or per-skill work; the news prompt's markdown suppression
  deleted. See `docs/features/render-profiles.md`,
  `docs/plans/RENDER_PROFILES_PLAN.md`.
- **News brief** *(2026-08-24)* — pre-generated editions (6am/noon/6pm)
  from 8 RSS feeds (world + tech/AI + cybersecurity), one LiteLLM
  summarize call, cached in tool_service and delivered VERBATIM by the
  coordinator's first terminal service tool — fixes the
  double-summarization tax (754-char briefs) and the confabulated-brief
  failure. Follow-ups by story name ride ask_research. 1.7 s delivery.
  See `docs/features/news-brief.md`, `docs/plans/NEWS_BRIEF_PLAN.md`.
- **Coordinator-default routing** *(2026-08-18)* — routing collapsed to
  narrow deterministic shortcuts or the coordinator; the gemma-3-4b LLM
  classifier deleted (a shortcut miss now costs seconds, never a wrong
  lane). Shortcut precision audit (bare solar/weather/forecast/search
  released; mirror update = exact phrase), `ask_*` menu sharpened as the
  routing surface, multi-domain composites now compose (kWh × rate in
  14 s — the 2026-08-17 misroute, fixed). Phase 2 (specialist escalation
  terminal) shipped the same day after the shortcut-stranded-composite gap
  bit within hours: pinned specialists can hand composites back to the
  coordinator (trace `02e8b817` → fixed, 29.9 kWh × rate = $4.83 in 18.5 s).
  See `docs/features/coordinator-default-routing.md`,
  `docs/plans/COORDINATOR_ROUTING_PLAN.md`.
- **Solar health + energy monitoring** *(2026-07-14 → 2026-07-17)* —
  SunPower PVS5 per-inverter failure detection (peer-ratio vs array median,
  3-consecutive-bad-days confirmation → one HA persistent notification per
  episode) plus `solar_status` / `solar_detail` / `solar_energy` tools on
  the home agent; energy history via 15-min lifetime-counter snapshots
  (the PVS keeps none of its own). Superseded the original PVS6-DeviceList
  sketch — the PVS5 varserver API turned out reachable via the bridge Pi.
  See `docs/features/solar-monitoring.md`,
  `docs/plans/SOLAR_MONITOR_PLAN.md`.
- **Timers via HA native intents** *(item 3, 2026-07-12)* — a spoken
  timer is caught by HA's local Assist intent and runs on the Voice PE
  on-device; Kronk's timer tool, route, and env were decommissioned.
  Operator leftover: the unused `timer.voice_timer` helper and the
  broken timer-finished announce automation in HA.
- **Financial expert, phase 1** *(2026-07-10; removed 2026-11-15, sprint
  M1)* — positions store with liquid vs age-gated accounts and
  zero-question ingestion (CSV, XLSX, statement PDF; LLM extraction behind
  a reconciliation gate). `docs/history/FINANCIAL_EXPERT_PLAN.md`.
- **MagicMirror updates by voice** *(2026-07-06; repaired 2026-08-16 and
  2026-10-22)* — backup-then-update over a forced-command SSH key.
  `INVESTIGATION_2026-08-14_mm_banner.md`,
  `INVESTIGATION_2026-10-22_mm_core_lockfile.md`.
- **Verbose error reporting** *(item 2, 2026-07-05)* — every layer surfaces
  its most specific failure cause; failed turns marked ERROR in Langfuse;
  "an unexpected error occurred" is now a bug by tenet. Includes the
  `ERROR_STYLE` toggle (rendering only, capture always full; since sprint
  M2, `ERROR_STYLE_VOICE` covers only the speech mount and defaults to
  friendly). With the P0
  correctness batch and the forecast-misroute fixes (weather routing
  shortcut, repeat-tool-call guardrail, research budget 5→8) from the same
  review. See `docs/features/verbose-errors.md`,
  `docs/incidents/INVESTIGATION_2026-07-05_forecast_misroute.md`.
- **Docs reorganization** *(item 1, 2026-07-05)* — this file as single
  source of truth; `docs/features/`; status headers on all plan docs;
  engineering tenets + definition-of-done + incident rule in `CLAUDE.md`.

- **Voice music control** (2026-07-03) — two-tier: MA's local-intent
  blueprint catches strict "play the artist X on Y" grammar in ~2 s; fuzzy
  requests fall through to Kronk's `home` agent + `play_music` terminal
  tool. Also fixed the voice-path router 400 (HA local-intent fallback
  sends non-alternating history; LiteLLM's normalize hook was dead —
  `call_type` mismatch).
- **Voice pipeline** (2026-05) — HA Voice PE → Home Assistant broker →
  Wyoming faster-whisper STT (host, GPU) / Piper TTS (container) → Kronk
  via the Ollama shim. Build journal: `docs/VOICE_SETUP.md`.
- **Langfuse telemetry v1** (2026-06-10) — prototype; retired 2026-11-08 by Telemetry v2.
- **Unified-streaming agent loop** — every agent streams token-by-token;
  `llm.stream()` accumulates `tool_calls` from deltas.
- **Agents-as-tools routing** (2026-06-12) — router misses self-heal via
  the coordinator's `ask_<agent>` tools.
- **Router → specialist → coordinator pipeline**, replacing regex intent
  detection.
- **Migration from Ollama to from-source llama.cpp** behind a LiteLLM
  proxy.
- **`query_health` tool + `/health` dashboard** (removed 2026-11-15,
  sprint M1); Infisical retired.
