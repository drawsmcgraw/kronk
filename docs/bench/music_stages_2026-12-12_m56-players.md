# M56: the player the model sent and the target, per bench row

Read from Tempo for each row of `music_stages_2026-12-12_m56-pre.json` (commit 343011a),
`m56-post.json` (the build's first block form, one line per player with its room in brackets)
and `m56-post2.json` (the form committed: names alone in lists). Player per `play_music` call,
in order; target is tool_service's last `music.target` (`-` none: refused, not found before the
target, or no call). `expect` from the corpus row (`origin` → the row's room, else dev's default,
the Office). ✗ = not the expected target. Dry run throughout.

| row | expect | pre: player | pre target | post: player | post target | post2: player | post2 target |
|---|---|---|---|---|---|---|---|
| plan-anime-pop-radio-wet | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| inc-1108-anime-pop-transcript | kitchen | (none) | kitchen | (none) | kitchen | 'Kitchen' | kitchen |
| inc-1108-anime-pop-wet-basement | basement | 'basement voice pe ma' | - ✗ | (none) | office ✗ | 'Home Assistant Voice 0ab117' | basement |
| inc-1108-mushroom-jazz-basement | basement | 'basement voice pe ma' | - ✗ | 'Home Assistant Voice 0ab117 (Basement Theater)' | - ✗ | 'Home Assistant Voice 0ab117' | basement |
| inc-1108-artist-portishead-basement | basement | 'basement voice pe ma' | - ✗ | 'Home Assistant Voice 0ab117 (Basement Theater)' | - ✗ | 'Home Assistant Voice 0ab117' | basement |
| plan-orbital-station-youtube | kitchen | 'Kitchen', 'Kitchen' | kitchen | 'Kitchen', (none) | kitchen | 'Kitchen', (none) | kitchen |
| inc-1004-tell-kronk-orbital | kitchen | 'the Kitchen' | kitchen | 'Home Assistant Voice 0ac919 (Kitchen)', 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| inc-1004-play-orbital-radio | kitchen | 'the Kitchen' | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| plan-like-massive-attack-radio | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| inc-1004-well-play-orbital | kitchen | 'the Kitchen' | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| inc-1004-french-dinner-pandora | kitchen | 'the Kitchen' | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| inc-1004-french-dinner | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| inc-1004-french-cafe-pandora | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| plan-girl-with-the-sun | office | (none) | office | (none) | office | (none) | office |
| plan-shuffle-anime-bangers | office | (none) | office | (none) | office | (none) | office |
| plan-put-on-some-jazz | office | (none) | office | (none) | office | (none) | office |
| plan-ninetys-two-thousands | basement | 'the basement voice pe ma' | - ✗ | 'Home Assistant Voice 0ab117 (Basement Theater)', 'Basement Theater' | basement | 'Home Assistant Voice 0ab117' | basement |
| inc-0915-daisies-album-eels-ytm | kitchen | 'the Kitchen' | kitchen | 'Home Assistant Voice 0ac919 (Kitchen)' | - ✗ | 'Kitchen' | kitchen |
| inc-0930-search-deep-house-ytm | kitchen | 'the Kitchen' | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| inc-1019-destiny-waving | office | (none) | office | (none) | office | (none) | office |
| inc-1019-destiny-waving-ytm-kitchen | kitchen | 'kitchen' | kitchen | 'Home Assistant Voice 0ac919 (Kitchen)', 'Home Assistant Voice 0ac919' | kitchen | 'Kitchen' | kitchen |
| inc-1017-hotel-costes-albums-atlas | kitchen | 'the kitchen' | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| inc-1017-pay-the-album-hotel-costes-3 | kitchen | 'kitchen' | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| inc-1021-ninetys-no-verb | office | 'The Office' | office | 'Office' | office | 'Satellite1 d8d1bc' | office |
| inc-1021-ninetys-from-pandora | office | 'the Office' | office | 'Office' | office | 'Satellite1 d8d1bc' | office |
| inc-1021-woodstock-from-pandora | office | 'the Office' | office | 'Office' | office | 'Office' | office |
| inc-1021-shuffle-old-man-sings-basement | basement | (none) | office ✗ | 'Home Assistant Voice 0ab117 (Basement Theater)', 'Basement Theater' | basement | 'Home Assistant Voice 0ab117' | basement |
| inc-1025-ninetys-quoted-kitchen | kitchen | 'kitchen' | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| m17-play-some-jazz-office | office | 'the office' | office | 'Office' | office | 'Office' | office |
| m11-some-deep-house-chill | office | (none) | office | (none) | office | (none) | office |
| m11-italian-music | office | (none) | office | (none) | office | (none) | office |
| m11-deep-house | office | (none) | office | (none) | office | (none) | office |
| m11-portishead | office | (none) | office | (none) | office | (none) | office |
| eval-play-top-pink-floyd-songs-on-the | sonos | 'Sonos Move Derp' | sonos | 'Sonos Move Derp', (none) | sonos | 'Sonos Move Derp', 'Sonos Move Derp' | sonos |
| eval-play-k-pop-radio-on-sonos-move | sonos | 'Sonos Move Dirt' | - ✗ | 'Sonos Move Derp' | sonos | 'Sonos Move Derp', 'Sonos Move Derp' | sonos |
| eval-shuffle-the-anime-bangers-playlist-on-sonos | sonos | 'Sonos Move Derp' | sonos | 'Sonos Move Derp' | sonos | 'Sonos Move Derp' | sonos |
| eval-play-music-by-pink-floyd | office | (none) | office | (none) | office | (none) | office |
| eval-play-pink-floyd-on-sonos-move | sonos | 'sonos move' | sonos | 'Sonos Move Derp (no room)', 'Sonos Move Derp (no room)' | - ✗ | 'Sonos Move Derp' | sonos |
| eval-play-some-jazz-on-the-sonos-move | sonos | 'sonos move' | sonos | 'Sonos Move Derp' | sonos | 'Sonos Move Derp' | sonos |
| eval-play-the-beatles-in-the-kitchen | kitchen | 'the kitchen' | kitchen | 'Kitchen' | kitchen | 'Home Assistant Voice 0ac919' | kitchen |
| eval-put-on-some-mellow-pink-floyd-in | kitchen | 'the kitchen' | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| eval-play-albuquerque-by-weird-al-yankovic | office | (none) | office | (none) | office | (none) | office |
| eval-play-top-songs-by-weird-al-yankovic | sonos | 'Sonos Move Dirt' | - ✗ | 'Sonos Move Derp' | sonos | 'Sonos Move Derp' | sonos |
| eval-play-journey-on-the-sonos | sonos | 'sonos' | sonos | 'Sonos Move Derp' | sonos | 'Sonos Move Derp' | sonos |
| eval-play-pink-floyd-on-the-blue-group | - | 'blue group' | - | (none) | office ✗ | (none) | office ✗ |
| eval-play-pink-floyd-on-the-sonos-move | sonos | 'sonos move' | sonos | 'Sonos Move Derp' | sonos | 'Sonos Move Derp' | sonos |
| eval-play-don-t-stop-me-now-by | office | 'Satellite 1' | - ✗ | 'Satellite1 d8d1bc (Office)' | - ✗ | 'Satellite1 d8d1bc' | office |
| eval-play-the-artist-aerosmith-in-the-office | office | 'the office' | office | 'Office' | office | 'Satellite1 d8d1bc' | office |
| eval-play-toys-in-the-attic-by-aerosmith | office | (none) | office | (none) | office | (none) | office |
| eval-played-the-album-toys-in-the-attic | office | (none) | office | (none) | office | (none) | office |
| eval-shuffle-my-youtube-music-playlist-anime-bankers | office | (none) | office | (none) | office | (none) | office |
| eval-shuffle-my-youtube-playlist-old-man-video | office | (none) | office | (none) | office | (none) | office |
| eval-shuffle-my-youtube-playlist-anime-bangers | office | (none) | office | (none) | office | (none) | office |
| eval-shuffle-the-youtube-music-playlist-anime-bangers | office | (none) | office | (none) | office | (none) | office |
| eval-play-some-aerosmith-please | office | (none) | office | (none) | office | (none) | office |
| eval-put-on-some-aerosmith | office | (none) | office | (none) | office | (none) | office |
| eval-oh-play-portishead-radio | office | (none) | office | (none) | office | (none) | office |
| eval-put-on-the-radio-station-zorblax-fnordwave | office | (none) | office | (none) | office | (none) | office |
| eval-i-have-to-play-the-radio-station | office | (none) | office | (none) | office | (none) | office |
| eval-play-groove-armada-radio-from-pandora-in | kitchen | 'the kitchen' | kitchen | 'Kitchen' | kitchen | 'Home Assistant Voice 0ac919' | kitchen |
| eval-play-the-albo-daisies-of-the-galaxy | office | (none), (none) | office | (none), (none) | office | (none) | office |
| eval-shuffle-my-youtube-playlist-video-game-pretty | office | (none) | office | (none) | office | (none) | office |
| eval-shuffle-the-youtube-playlist-old-man-video | office | (none) | office | (none) | office | (none) | office |
| eval-i-shuffled-my-youtube-playlist-old-man | office |  | - ✗ |  | - ✗ |  | - ✗ |
| eval-late-evening-from-radio-on-pandora | office | (none) | office | (none), (none) | office | (none) | office |
| eval-j-envoie-my-youtube-playlist-video-game | office | (none) | office | (none) | office |  | - ✗ |
| eval-play-deep-chill-house-radio-from-pandora | kitchen | 'kitchen' | kitchen | 'Kitchen', 'Kitchen' | kitchen | 'Kitchen', (none) | kitchen |
| eval-clay-thief-recreperation-radio-on-pandora | office | (none), (none) | office | (none), (none) | office | (none), (none) | office |
| eval-look-for-some-good-deep-house-chill | office | (none) | office | (none) | office | (none) | office |
| eval-search-youtube-music-for-some-deep-chill | office | (none) | office | (none) | office | (none) | office |
| eval-play-lunchlady-land-by-adam-sandler-in | kitchen | 'the kitchen' | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| eval-play-lunchlady-land-by-adam-sandler-in-2 | kitchen | 'kitchen' | kitchen | 'Home Assistant Voice 0ac919 (Kitchen)', 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| eval-play-the-song-lunchlady-land-by-adam | kitchen | 'the kitchen' | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| eval-i-hope-you-play-anime-pop-radio | office | (none) | office | (none) | office | (none) | office |
| eval-we-play-justin-johnson-radio-on-pandora | office | (none) | office |  | - ✗ | 'Pandora', (none) | - ✗ |
| eval-start-a-zzqx-florbent-radio-station-on | office | (none) | office | (none) | office | (none) | office |
| inc-1101-ask-kronk-groove-armada-radio | kitchen | 'the Kitchen' | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| inc-1107-ask-kronk-ask-home-french-dinner | kitchen | 'the Kitchen' | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| m19-find-deep-house-and-play-it | office | 'the office' | office | 'Office' | office | 'Satellite1 d8d1bc' | office |
| m19-ask-kronk-to-play-some-jazz | office | 'the Office' | office | 'Office' | office | 'Satellite1 d8d1bc' | office |
| m19-ask-kronk-play-jazz-in-the-office | office | 'the office' | office | 'Office' | office | 'Satellite1 d8d1bc' | office |
| m14-over-word-limit | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| m14-lookalike-mr-brightside | office | 'Office' | office | 'Office' | office | 'Office' | office |
| m14-lookalike-st-vincent-radio | office | 'the Office' | office | 'Office' | office | 'Office' | office |
| m14-lookalike-rem | office | 'the Office' | office | 'Office' | office | 'Satellite1 d8d1bc' | office |
| m14-lookalike-dr-dre | office | 'the Office' | office | 'Office' | office | 'Office' | office |
| m14-lookalike-u2 | office | 'the Office' | - ✗ | 'Office' | office | (none) | office |
| m14-lookalike-mambo-no-5 | office | 'the Office' | office | 'Office' | office | 'Satellite1 d8d1bc' | office |
| m14-lookalike-blueprint-room-suffix | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| m14-lookalike-ellipsis | office | 'the Office' | office | 'Office' | office | 'Office' | office |
| m14-lookalike-panic-at-the-disco | office | 'the Office' | office | 'Satellite1 d8d1bc (Office)', 'Office' | office | 'Office' | office |
| m11-jazz-music-style | office | (none) | office | (none) | office | (none) | office |
| m11-the-song-jazz-music | office | (none) | office | (none) | office | (none) | office |
| m11-burning-down-the-house | office | (none) | office | (none) | office | (none) | office |
| m11-girl-with-the-sun-in-the-office | office | 'the office' | office | 'Office' | office | 'Office' | office |
| m11-toys-in-the-attic-in-the-kitchen | kitchen | 'the kitchen' | kitchen | 'Home Assistant Voice 0ac919 (Kitchen)' | - ✗ | 'Kitchen' | kitchen |
| m11-handcuffed-in-mississippi-radio | office | 'the Office' | office | 'Office' | office | 'Office' | office |
| m11-some-jazz-on-the-basement-player | basement | 'the basement voice pe ma' | - ✗ | 'Home Assistant Voice 0ab117 (Basement Theater)' | - ✗ | 'Home Assistant Voice 0ab117' | basement |
| inc-1119-get-a-grit-aerosmith-basement | basement | 'Basement Theater' | basement | 'Home Assistant Voice 0ab117 (Basement Theater)' | - ✗ | 'Basement Theater' | basement |
| inc-1121-fatboy-slim-heard-as-two-sentences | kitchen |  | - ✗ | 'Kitchen', 'Kitchen' | kitchen |  | - ✗ |
| inc-1128-spirit-on-the-water-kitchen | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| m43-thunder-on-the-mountain | office | (none) | office | (none) | office | (none) | office |
| m43-dancing-in-the-dark | office | (none) | office | (none) | office | (none) | office |
| inc-1129-search-ytm-chill-hop | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| inc-1129-search-ytm-lofi-chill-hop-radio | kitchen | 'the Kitchen' | kitchen | 'Kitchen', 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| inc-1108-play-some-anime-pop | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen | 'Kitchen' | kitchen |
| inc-1204-sea-monster-album-office | office | 'the Office' | office | 'Office' | office | 'Office' | office |
| inc-1207-day-before-on-sonos-move-dirt | sonos | (not run) |  | 'Sonos Move Derp in the Kitchen', 'Sonos Move Derp' | sonos | 'Sonos Move Derp' | sonos |
