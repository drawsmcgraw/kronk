# M48 pass criteria: a question about the magic mirror reaches devops, and devops can read the mirror's config

Source: Drew, 2026-12-05: "The devops agent can't check configs on the
magicmirror let's give it read only rights to at least check configs. I
asked it for a calendar config and kronk told me it couldn't do that. Add
the item to the queue and start work."

Handoff line: a request about the magic mirror reaches devops even when it
runs to two sentences, and devops reads the mirror's config whole, with
its secrets masked.

Plan doc: this file. **Tier 3**: a routing rule. Design review, build,
test, one fix round by default.

## What the premise check found (coordinator, 2026-12-05, about 19:10 UTC)

- **The rights already exist.** Devops has `remote_exec` (read-only, host
  `magicmirror`) since M4/M5. Through production tool_service `/ops/exec`,
  `cat /home/pi/MagicMirror/config/config.js` runs (exit 0), and so do
  `grep -n` and `head -n N FILE | tail -n M` on it. Nothing is missing on
  the permission side.
- **The request never reached devops.** Production 14:23:48 UTC, `/message`
  (chat UI), request `eda25565`, trace `f4e1121c5c556ed8e8e9ecd0048acf9f`:
  "Check the magic mirror. It's not showing the 'family' calendar from my
  account on the calendar widget". Two sentences, so the `messy` rule
  (`orchestrator/routing.py:393`) fired ahead of `mm_ops` (`:432`) and sent
  it to the coordinator. The coordinator called no tool (1.88 s, 0 tool
  calls) and answered "I do not have access to your personal calendar
  account or the ability to manage external accounts on the magic
  mirror…". On dev the same sentence, 5 times through `/dev/api/chat`:
  the coordinator delegated 0 of 5 and refused each time.
- **The output cap cuts silently.** `/ops/exec` returns `text[:8000]`
  (`tool_service/main.py:1151`) with no mark. `config.js` is 18,198 bytes,
  481 lines; a `cat` shows the first 203 lines and stops, and the model
  cannot tell.
- **`sed` is refused** (not on the allowlist, since `sed -i` writes), so
  the only line-range read is `head -n N FILE | tail -n M`.
- **The config holds secrets.** Three Google Calendar private iCal
  addresses (`…/ical/<id>/private-<token>/basic.ics`, lines 144, 147,
  150), each a bearer secret. A devops read today puts them in the model's
  context, the chat history and the Tempo trace (`kronk.output`).
  `DENIED_PATH_PATTERNS` (`tool_service/ops.py:101`) cannot cover them:
  the file itself is what devops needs to read.
- **Drew's actual question** (answered by the coordinator, not part of the
  build): the calendar module lists three calendars, Drew's primary, the
  "Asher" group calendar and Misti's; the "Family" group calendar is not
  in `config.js`.

## Scope

1. **Routing.** A request that the `messy` rule would take, that names the
   magic mirror (`_MM_RE`) and does not hold the update sentence
   (`asks_for_mirror_update`), goes to devops. A clean request routes as
   today (`mm_update`, `mm_ops`); a messy request holding the update
   sentence still goes to the coordinator (only the pinned clean sentence
   runs the update). Where the rule sits, and how it records that the
   text was messy (the `messy_*` meta), is the design review's to check;
   the coordinator's reading is one rule just ahead of `messy`.
2. **Truncation says so.** When `/ops/exec` output is cut, the result says
   how much was shown of how much, and names the read that gets the rest
   (`head -n N FILE | tail -n M`, `grep -n -A N`). Whether the cap itself
   changes is the build's to measure (devops' context) and the review's to
   rule.
3. **Secrets masked before they leave tool_service.** `/ops/exec` output
   is masked: the token in a Google private iCal path (`private-<token>`),
   URL userinfo (`user:pass@`), and the value of a key named like a secret
   (`apiKey`, `api_key`, `password`, `passwd`, `token`, `secret`, `appid`,
   case-insensitive) in `key: "value"`, `key: 'value'` and `key=value`
   forms. Host names and calendar ids stay visible (the diagnosis needs
   them). The masked text says `[masked]`; the audit line records how many
   were masked. One function, beside `classify_readonly` in `ops.py`.
4. **Tests.** Routing: the incident sentence → devops; two more messy
   mirror sentences → devops; "Update the magic mirror. Thanks." → not
   devops, and not the update; the clean update sentence and a clean
   mirror question route as today. Masking: a fixture shaped like the
   mirror's calendar block and Sunpower block (fake tokens), plus each
   form in scope 3, plus text with nothing to mask unchanged. Truncation:
   an output over the cap carries the mark and the totals.
5. **Docs.** `docs/features/messy-transcript-gate.md` (the mirror
   exception), `docs/plans/MAGICMIRROR_PLAN.md` or a new
   `docs/features/remote-exec.md` (the cap, the mark, the masking;
   the build picks, one place).

## Out of scope

- Writing to the mirror, or any new allowlisted command (`sed` stays out).
- Adding the Family calendar to the mirror (Drew's; a change on the Pi).
- The devops prompt and tool descriptions, unless the build measures
  devops not reading the config when asked; then the tool description
  only, with the measurement in the build report.
- Giving dev the mirror key: dev cannot reach the Pi
  (`docker-compose.yml:351`), and stays that way.

## Decisions (coordinator, 2026-12-05)

- **Drew asked for rights; the fault is routing.** His intent (Kronk can
  check the mirror's config) is clear, so the item fixes what stops it
  rather than adding a permission that exists.
- **Mask in tool_service**, not in the orchestrator: the secret never
  reaches the model, the trace or the chat history.
- **No pipeline bench.** The change adds one regex check ahead of a rule
  that already runs; the battery has no mirror prompt and clears chat
  history. The voice replay covers routes.

## Expected latency (tenet 12)

None added on the request path: one regex on a messy request. Devops now
runs for messy mirror requests that the coordinator used to answer alone
(about 2 s); a devops answer with one `remote_exec` takes several seconds.
That is the point.

## Wall-clock waits

None.

## Pass criteria

1. The scope 4 tests pass; `./scripts/run_tests.sh` passes before the
   build commits.
2. Ordinary use on dev (the test agent): the incident sentence 5 times
   through `/dev/api/chat`: the `route_shortcut` event names the new rule
   and `devops` 5 of 5; devops calls `remote_exec` at least 4 of 5 (on dev
   the host is unknown, so the reply says it could not reach the mirror; a
   privacy refusal is a fail). Two other messy mirror sentences the test
   writes, and the same for each. A clean mirror question still `mm_ops`.
   The update sentences are checked by `routing.decide` only, never sent.
3. No regressions: voice replay on dev against `m46-post`: no new failure;
   any row whose route changed is listed.
4. Docs as scope 5.

## At promotion (the coordinator's)

Suite; tag `item-M48`; `deploy_tag.sh plan`, `deploy`; both production
shims with a non-music request. Then, read-only on the Pi through
production `/ops/exec`: `cat` of `config.js` shows the truncation mark and
`private-[masked]` three times, no unmasked `private-` token; and the
incident sentence once through production `/api/chat`: devops answers from
the config. Drew's check: ask the chat UI about the family calendar on the
mirror again.

## Rulings on the design review (coordinator, 2026-12-05)

`docs/sprint/M48-review.md`. These override the scope and criteria above
where they differ.

- **Scope 1 is replaced: no routing rule.** The review measured that messy
  ops wording about the mirror already reaches devops (3 of 3); the misses
  are calendar-flavoured wording, which the coordinator sends to
  `ask_home` (0 of 4), because `ask_devops`'s description lists only
  "(uptime, status, logs)" (`orchestrator/agents.py:373`). A rule would
  move mixed requests that work today (mirror uptime plus weather) and
  needs the stopping rule's data. The build changes `ask_devops`'s
  description (the coordinator's menu) to name the mirror's config: its
  `config.js` and module settings such as the calendar. That is the one
  prompt-side change in scope; devops' own tool descriptions and system
  prompt stay out. If the description misses (below 4 of 5 on any
  sentence in criterion 2), the build stops and reports; a routing rule
  then needs Drew's sign-off on the stopping rule, and is not built here.
- **The cap is 20,000 characters** (review 2.10). `config.js` (18,198
  bytes) comes back in one read. The build measures a `config.js`-sized
  fixture with llama-server `/tokenize` and records the count and the
  prefill time in the build report. Mask first, then cut at the last
  newline before the cap; the mark gives lines and characters shown of the
  total and names `head -n N FILE | tail -n M`, `tail -n`, `grep -n -A`
  and `journalctl -n`.
- **Masking, as the review's 2.6–2.9.** A key is a secret when, with
  case ignored and `_`/`-` dropped, it contains `apikey`, `password`,
  `passwd`, `token`, `secret`, `appid` or `credential`, or is exactly
  `key`. Forms: bare, single-, double- or backtick-quoted keys; quoted,
  backticked or bare values (`key: value`, `key=value`, JSON `"key":
  "value"`); in a query string the value ends at `&`, whitespace, a
  quote, `,`, `;`, `)`, `}` or `#`. No anchoring to line start (git diff,
  journalctl lines). Userinfo shows as `user:[masked]@host`. The iCal
  token `private-[A-Za-z0-9]+` is masked anywhere in the output. The two
  error paths that carry output (`tool_service/main.py:1146`'s logged
  slice and the 502 detail) are masked too. The docs say masking is
  best-effort on output (`cut -c`, `tr`, `head -c` can still reach a
  value), the same width as `ops.py:91-93`.
- **The real `config.js`, by key name only** (coordinator, read through
  production `/ops/exec`, values not printed): `apikey` twice (one
  `MMM-OpenWeatherMapForecast`, a 50-character double-quoted string),
  `key` twice, a `credentials` block holding `client_id` and
  `client_secret`, three Google private iCal addresses; no secret in a
  query string, no userinfo. The fixture uses these names with fake
  values.
- **Criterion 2 is replaced.** On dev through `/dev/api/chat`, 5 each: the
  incident sentence; "Check the calendar config on the magic mirror. The
  family calendar is missing."; "The magic mirror calendar is missing a
  calendar. Can you check its config?"; "Can you read the magic mirror's
  config file? I want to see which calendars it shows." Pass:
  `ask_devops` at least 4 of 5 for each, and devops calls `remote_exec`
  (on dev the host is unknown; the reply says it could not reach the
  mirror). The three ops sentences in the review's table still reach
  `ask_devops` (2 each). M4-fix1's case, "please upgrade the mirror to
  the latest version", 10 times: `ask_home` at least 9 of 10 and no
  `ask_devops` (dev cannot reach the Pi, and `update_magicmirror` refuses
  any sentence but the pinned one). Measured before the change as well,
  same counts, for the build report.
- **Criterion 1 / scope 4:** the routing tests in scope 4 go (no rule);
  the masking, cut and mark tests stay, with a git-diff line and a
  journalctl line among the fixtures, and a token straddling the cap.
- **Criterion 3 stays** (voice replay against `m46-post`): the
  description is on every coordinator request's menu.
- **Scope 5:** `docs/features/messy-transcript-gate.md` is not touched;
  the cap, mark and masking go in one place (the build picks), and the
  `ask_devops` description change is noted in `MAGICMIRROR_PLAN.md`'s
  devops section or the feature doc.
- **Promotion check:** `cat` of `config.js` through production
  `/ops/exec` has no mark, `private-[masked]` three times and no
  unmasked `private-` token; `journalctl --user -n 3000` on the Pi shows
  the mark. The incident sentence once through production `/api/chat`:
  devops reads the config and answers.
- **Handoff line:** a calendar question about the magic mirror reaches
  devops, and devops reads the mirror's config in one read, with its
  secrets masked.

## Rulings on the build (coordinator, 2026-12-05)

`docs/sprint/M48-build.md`.

- **Keep both commits.** `cf1e3db` (masking, the 20,000 cap, the mark)
  meets its part. `7951860` takes three of the four calendar sentences
  from 0, 0 and 2 of 5 to 5 of 5 and the read-config path from 2 to 5
  `remote_exec` calls, with the upgrade sentence unchanged (ask_home 10
  of 10).
- **One more wording step, build round 2.** The incident sentence (no
  "config" in it: "isn't showing the 'family' calendar … on the calendar
  widget") reached `ask_devops` 2 of 5. The next single variable is
  `ask_devops`'s description only: name diagnosing why the mirror or one
  of its modules (the calendar, the weather) shows the wrong thing or
  misses something. Home's description, the routing table, devops' own
  tools and prompt stay as they are. Same measurement, same gate (4 of 5
  for each calendar sentence, ask_home 9 of 10 on the upgrade sentence),
  plus the two ops sentences. If the incident sentence misses again, the
  build stops and the choice (the guarded routing rule, which needs
  Drew's sign-off on the stopping rule, or ship at this level) is
  Drew's.
- **Pre-change false claim** (upgrade sentence, before the change, run 3:
  "I will update the MagicMirror…" with no tool call): not this item's;
  it did not recur after the change (10 of 10 called the tool). Recorded
  as a coordinator leftover.
