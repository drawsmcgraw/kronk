# M56 fix round 1: the player the model sent and the target, per bench row

Read from Tempo for each row of `music_stages_2026-12-13_m56-fix1.json` (the fix: the hand-off's
clause off the sentence, the heard room as origin, F2's wording) and `m56-fix1b.json` (the same plus
the services line in the speaker block), beside `m56-post2` from
`music_stages_2026-12-12_m56-players.md` (the build, commit 73049c1). The rows are the 41 whose bench
text carries the hand-off clause (`bench_text`): the shape this round touches. Player per `play_music`
call, in order; target is tool_service's last `music.target` (`-` none: refused, or no call), with
its source. `expect` from the corpus row (`origin` → the row's room). ✗ = not the expected target
(an `unknown:` row expects no target). Dry run throughout.

| row | expect | post2: player | post2 target | fix1: player | fix1 target | fix1b: player | fix1b target |
|---|---|---|---|---|---|---|---|
| plan-anime-pop-radio-wet | kitchen | 'Kitchen' | kitchen | (none) | kitchen (origin) | (none) | kitchen (origin) |
| inc-1108-anime-pop-transcript | kitchen | 'Kitchen' | kitchen | (none) | kitchen (origin) | 'Kitchen' | kitchen (model) |
| plan-orbital-station-youtube | kitchen | 'Kitchen', (none) | kitchen | (none), (none) | kitchen (origin) | 'Kitchen', (none) | kitchen (model) |
| inc-1004-tell-kronk-orbital | kitchen | 'Kitchen' | kitchen | 'YouTube music', 'YouTube music' | - ✗ (model) | (none) | kitchen (origin) |
| inc-1004-play-orbital-radio | kitchen | 'Kitchen' | kitchen | (none) | kitchen (origin) | (none) | kitchen (origin) |
| plan-like-massive-attack-radio | kitchen | 'Kitchen' | kitchen | no call | - ✗ (None) | (none) | kitchen (origin) |
| inc-1004-well-play-orbital | kitchen | 'Kitchen' | kitchen | (none) | kitchen (origin) | (none) | kitchen (origin) |
| inc-1004-french-dinner-pandora | kitchen | 'Kitchen' | kitchen | no call | - ✗ (None) | 'Kitchen' | kitchen (model) |
| inc-1004-french-dinner | kitchen | 'Kitchen' | kitchen | (none) | kitchen (origin) | (none) | kitchen (origin) |
| inc-1004-french-cafe-pandora | kitchen | 'Kitchen' | kitchen | 'Pandora' | - ✗ (model) | (none) | kitchen (origin) |
| inc-0915-daisies-album-eels-ytm | kitchen | 'Kitchen' | kitchen | 'YouTube Music' | - ✗ (model) | (none) | kitchen (origin) |
| inc-0930-search-deep-house-ytm | kitchen | 'Kitchen' | kitchen | 'YouTube Music' | - ✗ (model) | 'Kitchen' | kitchen (model) |
| inc-1021-ninetys-no-verb | office | 'Satellite1 d8d1bc' | office | (none) | office (origin) | (none) | office (origin) |
| inc-1021-ninetys-from-pandora | office | 'Satellite1 d8d1bc' | office | (none) | office (origin) | (none) | office (origin) |
| inc-1021-woodstock-from-pandora | office | 'Office' | office | (none) | office (origin) | (none) | office (origin) |
| inc-1101-ask-kronk-groove-armada-radio | kitchen | 'Kitchen' | kitchen | 'Pandora' | - ✗ (model) | (none) | kitchen (origin) |
| inc-1107-ask-kronk-ask-home-french-dinner | kitchen | 'Kitchen' | kitchen | (none) | kitchen (origin) | (none) | kitchen (origin) |
| m19-find-deep-house-and-play-it | office | 'Satellite1 d8d1bc' | office | (none) | office (origin) | (none) | office (origin) |
| m19-ask-kronk-to-play-some-jazz | office | 'Satellite1 d8d1bc' | office | (none) | office (origin) | (none) | office (origin) |
| m14-over-word-limit | kitchen | 'Kitchen' | kitchen | (none) | kitchen (origin) | (none) | kitchen (origin) |
| m14-lookalike-mr-brightside | office | 'Office' | office | (none) | office (origin) | (none) | office (origin) |
| m14-lookalike-st-vincent-radio | office | 'Office' | office | (none) | office (origin) | (none) | office (origin) |
| m14-lookalike-rem | office | 'Satellite1 d8d1bc' | office | (none) | office (origin) | (none) | office (origin) |
| m14-lookalike-dr-dre | office | 'Office' | office | (none) | office (origin) | (none) | office (origin) |
| m14-lookalike-u2 | office | (none) | office | (none) | office (origin) | (none) | office (origin) |
| m14-lookalike-mambo-no-5 | office | 'Satellite1 d8d1bc' | office | (none) | office (origin) | (none) | office (origin) |
| m14-lookalike-ellipsis | office | 'Office' | office | (none) | office (origin) | (none) | office (origin) |
| m14-lookalike-panic-at-the-disco | office | 'Office' | office | (none) | office (origin) | (none) | office (origin) |
| m11-handcuffed-in-mississippi-radio | office | 'Office' | office | (none) | office (origin) | (none) | office (origin) |
| inc-1119-get-a-grit-aerosmith-basement | basement | 'Basement Theater' | basement | (none) | basement (origin) | (none) | basement (origin) |
| inc-1121-fatboy-slim-heard-as-two-sentences | kitchen | n/a | - ✗ | 'right here' | - ✗ (None) | (none) | kitchen (origin) |
| inc-1128-spirit-on-the-water-kitchen | kitchen | 'Kitchen' | kitchen | (none) | kitchen (origin) | 'Kitchen' | kitchen (model) |
| inc-1129-search-ytm-chill-hop | kitchen | 'Kitchen' | kitchen | (none) | kitchen (origin) | (none) | kitchen (origin) |
| inc-1129-search-ytm-lofi-chill-hop-radio | kitchen | 'Kitchen' | kitchen | (none) | kitchen (origin) | (none) | kitchen (origin) |
| inc-1108-play-some-anime-pop | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen (model) | (none) | kitchen (origin) |
| inc-1204-sea-monster-album-office | office | 'Office' | office | (none) | office (origin) | (none) | office (origin) |
| inc-1207-day-before-on-sonos-move-dirt | sonos | 'Sonos Move Derp' | sonos | 'Sonos Move Derp' | sonos (model) | 'Sonos Move Dirt' | - ✗ (model) |
| m56f1-jazz-on-the-sonos-from-kitchen | sonos | n/a | n/a | 'Sonos Move Derp' | sonos (model) | 'Sonos Move Derp' | sonos (model) |
| m56f1-journey-on-the-sonos-from-office | sonos | n/a | n/a | 'Sonos Move Derp' | sonos (model) | 'Sonos Move Derp' | sonos (model) |
| m56f1-jazz-on-the-move-from-kitchen | sonos | n/a | n/a | 'Sonos Move Derp' | sonos (model) | 'Sonos Move Derp' | sonos (model) |
| m56f1-jazz-on-the-bathroom-boombox-from-kitchen | unknown:bathroom boombox | n/a | n/a | 'bathroom boombox' | - (model) | (none) | kitchen ✗ (origin) |
