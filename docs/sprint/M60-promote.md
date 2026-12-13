# M60 promotion checks

Item: every coordinator and home-agent request carries one live line of
what each speaker is playing, and a station track is described as a
track on that station, so "what's playing" is answered from the
speakers, not from an old reply.

Tag `item-M60` on b2f776f (build 5155b17, fix round 1 deaf3fa).
Deployed 2026-12-13 with `scripts/deploy_tag.sh deploy item-M60`. Tier 3:
design review, before measurements, build, test, one fix round (the voice
replay's grading only; no orchestrator or tool_service change), a fresh
narrow retest.

## Checks (coordinator, 2026-12-13)

- **Suite on the tagged tree:** `9517 passed, 3 skipped, 65 xfailed, 6
  warnings in 239.45s (0:03:59)`.
- **Deploy plan:** no pin changed between `item-M57` and `item-M60`
  (compose, litellm, nginx, searxng, requirements, lockfiles: empty
  diff). Live config diffs are the known ones (prod devops prompt,
  music.yaml; no prod `prompts/music.md`); production config valid
  against item-M60's schema.
- **Deploy script's checks:** `ok /api/status`, `ok /api/chat (shim)`.
- **Live, production:** `GET 127.0.0.1:8003/music/playing` 200 in 15 ms,
  `{"players":[],"line":"Nothing is playing on any speaker."}`; the
  kitchen puck read from HA at the same time: `idle`. `/voice/api/chat`
  and `/api/chat` "What song is playing on the kitchen speaker?" →
  "Nothing is playing on the Kitchen speaker." both (6.2 s, 4.3 s);
  `/api/chat` "What day is it today?" → "Today is Sunday, December 13,
  2026." (0.23 s, 2,288 of 2,298 prompt tokens cached). Tempo: production
  `agent.coordinator` span `kronk.playing=none`, `kronk.playing_ms=17`.
- The station sentence on production is not re-measured (nothing plays);
  dev measured it with the same code (`M60-e2e.md`, criterion 7).

## Results against the criteria

- Criterion 3 (the incident, full 40-message window): before 5 of 10
  echoed yesterday's song and 1 invented one; after 0 of 10 echoed, 0
  invented. Three after-answers respelled "Sadeness" as "Sadness"; ruled
  a match (criteria, "Test rulings").
- Criterion 5 (cost): the read p50 23 ms, max 34 ms over 69 reads; the
  line 23-30 tokens per playing player; the cold no-history coordinator
  call 701 ms before, 691-700 ms after. Bench `m60-pre` / `m60-post`:
  no regression.
- Criterion 6 (voice): one replay row flipped on the path the model took;
  fix 1 grades it by what the answer says (5 of 5 pass on the retest;
  m60-post's failing run regrades to pass).

## Owed by Drew

One "Okay Nabu, what's playing in the kitchen?" with something playing
(criterion 6).

## Testing cost

Review 6.5 min (five blockers, all upheld: the TV in the line, nested
timeouts, the label, the before set placed before the build, the voice
replay). Before set one agent (found the 4-row history does not reproduce
the incident; the full window does). Build, one test round (found one
thing that happens: the replay row that flips on the path, a false
rollback in the monthly patch run), fix round 1 (fixed it), narrow
retest (nothing that happens; four by-construction shapes left over).
