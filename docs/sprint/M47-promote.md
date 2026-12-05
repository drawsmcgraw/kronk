# M47 promotion: a handed-off play goes to the room the blueprint named

Coordinator, 2026-12-05. Tag `item-M47` at `b9d6fa4`, deployed about
19:00 UTC.

## What shipped

- tool_service reads the music blueprint's hand-off suffix (a trailing
  "in the <room>" / "on the <player>") from `said` when the model sends no
  `player`, and only when it names a real Music Assistant player or a room
  holding one (`said_target`, `resolve_play_target`; `6f21056`). Order:
  the model's `player`, then the said target, then origin, then the
  default.
- The `music.target` span records the source (`model`, `said`, `origin`,
  `default`); a play that falls to the default while the sentence names a
  room logs a warning; the log line ends `(target from <source>)`.
- Also in the tag: the music bench and the voice replay no longer wait on
  a playing player (`b9d6fa4`, Drew's ruling of 2026-12-04).

## Checks

- Suite on `b9d6fa4`: `9072 passed, 3 skipped, 64 xfailed, 6 warnings in
  253.03s`.
- Test (`M47-e2e.md`, ITEM PASSES): criterion 2 passed on dev (the
  incident text 5 of 5 to the office player; the said path by direct POST
  with `player` absent). Criterion 3 (bench, voice replay) waived by Drew
  after his own production test (`M47-criteria.md`, "Rulings on the
  test").
- Quiet-house check at 18:59 UTC: satellites idle, no orchestrator request
  in the ten minutes before; the kitchen puck was playing through Music
  Assistant, which the deploy does not touch.
- `deploy_tag.sh deploy item-M47`: `/api/status` and the `/api/chat` shim
  ok. Then both production shims, "what is two plus two": `/voice/api/chat`
  200 in 0.38 s, `/api/chat` 200 in 0.56 s, both "Four.". `resolve_play_target`
  present in the production container; no error line in tool_service's
  log in the two minutes after.
- No music request to production by the coordinator. Drew's spoken test
  ("Okay Nabu, play the album Sea Monster by Joey Pecoraro" in the office)
  stays his; his production test of 2026-12-04 ran before the deploy, on
  `item-M46`, so it shows the model sending the player that time, not the
  new path.

## Testing cost

Build 1. Test 1 (criterion 3 waived). No design review (tier 2, not
large). No fix round. Escapes: none.
