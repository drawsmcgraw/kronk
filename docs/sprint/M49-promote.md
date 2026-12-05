# M49 promotion: devops knows where the mirror's config lives

Coordinator, 2026-12-05. No tag and no container deploy: the change is a
live-config value (`prompts/devops.md`), reloaded at about 20:25 UTC.

## What shipped

- Devops' system prompt gains one sentence after "the magic mirror is
  host 'magicmirror'.": MagicMirror runs from `/home/pi/MagicMirror`; what
  it shows (modules and settings: calendars, weather, layout) is in
  `/home/pi/MagicMirror/config/config.js`; for a question about what the
  mirror shows or misses, read that file first; secrets come back as
  `[masked]`.
- `kronk-config/dev` `c99a0b6`, `kronk-config/prod` `caa1ad3`;
  `scripts/config_reload.sh dev` and `prod`: 200, "prompts/devops.md:
  changed (811 -> 1146 chars)".

## Checks

- Dev, devops' first `remote_exec` commands from the Tempo trace, the
  incident sentence and "Check the calendar config on the magic mirror.
  The family calendar is missing.", 5 each. Before: devops reached 9 of
  10, the right file 0 of 9 (`systemctl …` 6, `ps aux | grep -i
  calendar`, `find / -name config.js`, `journalctl -u
  family_calendar_service…`, `cat config.js` with no path). After:
  devops 10 of 10, first command `cat
  /home/pi/MagicMirror/config/config.js` 10 of 10.
- No other devops behaviour moved: "what is the uptime of the magic
  mirror" → `uptime` 2 of 2; "check the disk space on the magic mirror"
  → `df -h` 2 of 2.
- Production, the incident sentence once through `/api/chat`, 10.6 s:
  "The 'family' calendar is not configured in the Magic Mirror. The
  current setup only includes calendars for "beer," "gamepad," and "cat."
  To add the 'family' calendar, you must add a new entry to the
  `calendars` array in the `config/config.js` file, including the
  calendar's symbol and its corresponding iCal URL." Audit: `cat
  /home/pi/MagicMirror/config/config.js`, exit 0, `out_len` 18198,
  `masked` 8.
- The repo's shipped default (`config/prompts/devops.md`) was not
  changed: the sentence there fails three prompt pins in
  `tests/test_m21_pins.py` (`test_base_prompt_text_is_byte_identical`,
  `test_every_prompt_variant_is_byte_identical`,
  `test_loader_defaults_equal_the_shipped_files`), which are test code,
  not the coordinator's. The shipped default lags the live prompt;
  leftover. No repo code changed, so no suite run is owed; the pins pass
  on the reverted tree (9 passed).

## Seen in passing

- `config_reload.sh prod` warns `config/prompts/music.md` is missing from
  production's live config ("the built-in default prompt is in effect");
  dev warns the same. Leftover.

## Testing cost

No agents. The dev measurement (24 requests) was the test. Escapes: none.
