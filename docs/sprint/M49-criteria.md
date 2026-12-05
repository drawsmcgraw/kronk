# M49 pass criteria: devops knows where the mirror's config lives

Source: Drew, 2026-12-05 (M48's order): "The devops agent can't check
configs on the magicmirror … I asked it for a calendar config and kronk
told me it couldn't do that." M48 got the question to devops and made the
config readable; at M48's promotion devops did not open it.

Handoff line: asked about what the magic mirror shows, devops reads
`/home/pi/MagicMirror/config/config.js` first.

Plan doc: this file. **Tier 2**: one sentence in devops' system prompt
(live config, `prompts/devops.md`); no code. The coordinator tries the
value on dev (CLAUDE.md, "To try a value on dev"); no build agent (agents
do not edit live config directories). No test agent: the measurement
below is the test, taken once.

## What the premise check found (coordinator, 2026-12-05, 20:00 UTC)

- Production, M48's promotion check, the incident sentence once through
  `/api/chat`: `ask_devops`, then `remote_exec` `ps aux | grep calendar`,
  `systemctl status | grep -i calendar`, `journalctl -u magicmirror -n 50
  --since "1 hour ago"`; reply "…I cannot verify the specific
  configuration of the 'family' calendar feed…".
- Devops' prompt (`kronk-config/prod/prompts/devops.md`, identical in dev
  and in the repo's `config/prompts/devops.md`) names the host and status
  commands, not where MagicMirror lives.
- Dev, before (two sentences, 5 each; first two `remote_exec` commands
  read from the Tempo trace): devops reached 9 of 10; the right file 0 of
  9. Commands: `systemctl …` 6, `ps aux | grep -i calendar`, `find / -name
  config.js`, `journalctl -u family_calendar_service…`, `cat config.js`
  (no path; would miss).

## Scope

1. One sentence in devops' system prompt: MagicMirror lives in
   `/home/pi/MagicMirror` on host `magicmirror`; what it shows (its
   modules and their settings: calendars, weather, layout) is in
   `/home/pi/MagicMirror/config/config.js`; for a question about what the
   mirror shows, read that file first; secrets in it come back as
   `[masked]`.
2. Dev first (`kronk-config/dev`, `config_reload.sh dev`), then production
   (`kronk-config/prod`, `config_reload.sh prod`), then the repo's shipped
   default (`config/prompts/devops.md`) to match.

## Pass criteria

1. Dev, the same two sentences, 5 each: devops' first or second
   `remote_exec` command reads `/home/pi/MagicMirror/config/config.js`
   (cat, grep or head/tail) in at least 8 of the runs that reach devops.
2. No other devops behaviour moved: "what is the uptime of the magic
   mirror" (2) still starts with `uptime`; "check the disk space on the
   magic mirror" (2) with `df`.
3. Production, after the reload, the incident sentence once through
   `/api/chat`: devops reads `config.js` and the answer names the
   calendars it found. Suite passes for the repo default's change.

## Expected latency (tenet 12)

A full `config.js` read is about 6,100 tokens, about 1.8 s of prefill
(M48 build); it replaces two or three status commands.
