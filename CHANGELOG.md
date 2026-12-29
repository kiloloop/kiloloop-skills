# Changelog

Notable changes to this repository, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and releases follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

A release is a snapshot of the whole collection. Skills are distributed
together but installed independently, so the exact tool versions each release
pins are also recorded in [Pinned tool versions](#pinned-tool-versions).

## [0.4.11] - 2026-12-29

### Added

- Install any skill, or agent-estimate, by name in Claude Code from the `kiloloop` [plugin marketplace](README.md#claude-code).
- Check the figures in a report or other document with [verify-numbers](skills/verify-numbers/SKILL.md#check-the-figures-in-a-document).

### Changed

- Explain how to check a brief by reading it, separately from the lint, in [dispatch-brief](skills/dispatch-brief/SKILL.md#checking-a-brief).

### Fixed

- Mark a claim that gives one field two values `UNVERIFIED` in [proof-before-done](skills/proof-before-done/SKILL.md#build-the-claims-file).
- Refuse a claims file with two different `claims` arrays in [proof-before-done](skills/proof-before-done/SKILL.md#build-the-claims-file).
- Mark an empty `string_present` check `UNVERIFIED` in [proof-before-done](skills/proof-before-done/SKILL.md#build-the-claims-file).
- Tell Unix from Windows line endings in `string_present` in [proof-before-done](skills/proof-before-done/SKILL.md#build-the-claims-file).
- Judge a command that leaves a background process by its exit code in [proof-before-done](skills/proof-before-done/SKILL.md#execute-and-decide).
- Refuse a `--timeout-seconds` value that is not a finite number in [proof-before-done](skills/proof-before-done/README.md#tradeoffs).
- Read Codex's compressed rollouts (`.jsonl.zst`), and count any it cannot read, in [usage-cost](skills/usage-cost/SKILL.md#codex).
- Count a request whose text holds a line separator such as U+2028 in [usage-cost](skills/usage-cost/SKILL.md#claude-code).
- Read a Claude Code project folder that is a link in [usage-cost](skills/usage-cost/SKILL.md#claude-code).
- Count a transcript or rollout reached under two names once in [usage-cost](skills/usage-cost/SKILL.md#claude-code).
- Report fast-mode and cache-write price differences in [usage-cost](skills/usage-cost/SKILL.md#refreshing-from-the-modelsdev-catalog).
- Find requests that wrap, use bold or italics, or follow a condition in [dispatch-brief](skills/dispatch-brief/SKILL.md#how-the-lint-reads-wording).
- Read "don’t" with a curly apostrophe as a negation in [dispatch-brief](skills/dispatch-brief/SKILL.md#how-the-lint-reads-wording).
- Catch a page wider than an emulated phone's screen in [render-check](skills/render-check/SKILL.md#3-capture-every-cell).
- Refuse a file named twice through a hard link in [verify-numbers](skills/verify-numbers/SKILL.md#counting-with-the-helper).
- Print the receipts on a terminal that is not UTF-8 in [proof-before-done](skills/proof-before-done/SKILL.md).
- Print the report on a terminal that is not UTF-8 in [usage-cost](skills/usage-cost/SKILL.md).
- Print the report on a terminal that is not UTF-8 in [render-check](skills/render-check/SKILL.md).
- Print the report on a terminal that is not UTF-8 in [verify-numbers](skills/verify-numbers/SKILL.md).

## [0.4.10] - 2026-12-21

### Added

- Price Claude Opus 5.6, fast mode included, and Claude Sonnet 5.6 at published Anthropic rates in [usage-cost](skills/usage-cost/SKILL.md#rate-table).

## [0.4.9] - 2026-12-13

### Added

- Price GPT-6.3 Astra usage at Standard and Fast API rates in [usage-cost](skills/usage-cost/SKILL.md#rate-table).

### Changed

- Price GPT-5.6 Sol and its `gpt-5.6` alias at OpenAI's current Standard and Fast API rates in [usage-cost](skills/usage-cost/SKILL.md#rate-table).

## [0.4.8] - 2026-11-18

### Added

- Price GPT-6.2 Astra and Sol usage at Standard, Fast, and promotional Ultrafast API rates in [usage-cost](skills/usage-cost/SKILL.md#rate-table).
- Price Codex Ultrafast requests for GPT-6 Astra and GPT-6.1 Sol in [usage-cost](skills/usage-cost/SKILL.md#rate-table).
- Price GPT-5.4 and GPT-5.5 Fast requests within their short-context limit in [usage-cost](skills/usage-cost/SKILL.md#rate-table).

### Changed

- Show the priced subtotal and coverage for partially priced model and tier rows in [usage-cost](skills/usage-cost/SKILL.md#rate-table).

## [0.4.7] - 2026-11-11

### Added

- Price Claude Fable 5.2 usage, fast mode included, at published Anthropic rates in [usage-cost](skills/usage-cost/SKILL.md#rate-table).

### Changed

- Skip Claude Code transcripts last written over a day before `--since` rather than parsing the whole store, in [usage-cost](skills/usage-cost/SKILL.md#claude-code).
- Show Codex auto-review in ChatGPT-signed-in sessions as plan-exempt, split out of the plan total and uncosted, in [usage-cost](skills/usage-cost/SKILL.md#codex).

### Fixed

- Read the models.dev catalog's schema-2 layout in `refresh_rates.py`, which exited `2` on every current catalog commit, in [usage-cost](skills/usage-cost/SKILL.md#refreshing-from-the-modelsdev-catalog).
- Refuse a shadowing `memory_lint` on `PYTHONPATH` or in the working directory, exiting `2` before any of its code runs, in [memory-lint](skills/memory-lint/SKILL.md#install).

## [0.4.6] - 2026-10-31

### Added

- Add [dispatch-brief](skills/dispatch-brief/README.md), a delegation brief template and side-effect lint with Codex skill-picker metadata.
- Price GPT-6.1 Terra usage at published OpenAI rates in [usage-cost](skills/usage-cost/SKILL.md#rate-table).

### Fixed

- Stop counting a final line that ends in a bare carriage return as a full-line match in [verify-numbers](skills/verify-numbers/SKILL.md#limits).
- Keep every receipt when a command prints non-UTF-8 output, escaping the undecodable bytes, in [proof-before-done](skills/proof-before-done/SKILL.md#execute-and-decide).
- Report a command containing a NUL byte as `UNVERIFIED` in [proof-before-done](skills/proof-before-done/SKILL.md#execute-and-decide).
- Keep claims with line separators or lone surrogates on one receipt line in [proof-before-done](skills/proof-before-done/SKILL.md#execute-and-decide).
- Keep dollar amounts in the [usage-cost](skills/usage-cost/SKILL.md) instructions intact when the skill is invoked with arguments.

## [0.4.5] - 2026-10-15

### Added

- Price GPT-6.1 Sol, GPT-5.6 models and documented API-key Codex models in [usage-cost](skills/usage-cost/SKILL.md#rate-table).

## [0.4.4] - 2026-10-15

### Added

- Add `claude-sonnet-5-5` and `claude-haiku-5-5`, with Haiku 5.5's over-100K-token prompt tier, to the [usage-cost](skills/usage-cost/SKILL.md#rate-table) rate table.

## [0.4.3] - 2026-09-23

### Added

- Report Codex usage by service tier with GPT-6 Astra API list pricing in [usage-cost](skills/usage-cost/SKILL.md#codex).
- Filter Codex token totals by session working directory in [usage-cost](skills/usage-cost/SKILL.md#codex).
- Add `claude-opus-5-5`, `gpt-6-sol` and `gpt-6-luna` to the [usage-cost](skills/usage-cost/SKILL.md#rate-table) rate table.

### Fixed

- Select the newest weekly Codex meter window across legacy records and timing jitter in [usage-cost](skills/usage-cost/SKILL.md#codex).
- Skip models.dev entries without a price instead of aborting the rate-table cross-check in [usage-cost](skills/usage-cost/SKILL.md#refreshing-from-the-modelsdev-catalog).

## [0.4.2] - 2026-09-05

### Added

- Read Codex rollout token usage with duplicate suppression and counter-reset handling in [usage-cost](skills/usage-cost/SKILL.md).
- Show Codex's latest recorded account-limit meter with window-scoped data and timestamp diagnostics in [usage-cost](skills/usage-cost/SKILL.md).
- Price server-side tool calls per call from a `server_tools` block in the rate table, starting with web search, in [usage-cost](skills/usage-cost/SKILL.md).

### Changed

- Accept an ISO 8601 datetime on `--since` / `--until` so a window can start or end mid-day in [usage-cost](skills/usage-cost/SKILL.md).

## [0.4.1] - 2026-09-02

### Added

- Add `claude-fable-5-1` and `claude-mythos-5-1` to the `usage-cost` rate
  table at $10 / $50 per million tokens, with cache reads at 0.025x input
  ([SKILL.md](skills/usage-cost/SKILL.md)).
- Add `refresh_rates.py` to `usage-cost`, which compares the rate table with
  the models.dev catalog at a pinned commit and merges new or changed rows on
  request ([README](skills/usage-cost/README.md)).

### Changed

- Allow a `usage-cost` rate-table entry to carry its own `cache_multipliers`,
  overriding the table default for the tiers it names; a malformed override is
  a rate-table error ([SKILL.md](skills/usage-cost/SKILL.md)).

## [0.4.0] - 2026-08-28

### Added

- Add `render-check`, a vendored skill that reviews the surface a reader
  actually sees across a declared viewport × theme × state matrix
  ([README](skills/render-check/README.md)).
- Ship a standard-library `render_check.py` that enumerates uncaptured cells,
  rejects findings without real screenshot bytes, and surfaces measured
  horizontal overflow ([SKILL.md](skills/render-check/SKILL.md)).

### Fixed

- Report `UNVERIFIED` from `proof-before-done`'s `file_exists` when the path
  cannot be inspected, matching `string_present`, instead of reporting the
  file absent or aborting the run
  ([README](skills/proof-before-done/README.md)).

## [0.3.0] - 2026-08-27

### Added

- [`proof-before-done`](skills/proof-before-done/README.md) — a vendored receipt
  checker that executes declared completion predicates, emits paste-ready
  `PASS`/`FAIL`/`UNVERIFIED` evidence whose `EXEC`/`STATIC` labels identify the
  attempted verification method, and exits nonzero when any claim fails or
  lacks verification.
- [`verify-numbers`](skills/verify-numbers/README.md) — a vendored skill that
  distinguishes measured, calculated, estimated, and recalled quantities;
  ships an LF- and CRLF-aware full-line counter with inspectable match evidence
  and deterministic phantom-count and bare-CR fixtures; and documents
  copy-paste request and reply shapes plus explicit visibility limits.

## [0.2.0] - 2026-08-18

### Added

- Human-facing [`memory-lint` README](skills/memory-lint/README.md) with output
  captured from the shipped synthetic defect corpus, the exact wrapper and
  exit-status contract, configuration choices, and explicit limits. The root
  and skill indexes now link directly to that guide.
- `usage-cost` — a vendored skill that reads a coding agent's local session
  records and reports both the tokens used and what that usage would have cost
  at published API list rates. It deduplicates the repeated records the
  transcript format writes for a single request, prices uncached input, output,
  cache reads, and each cache-write lifetime separately from a versioned rate
  table, and reports server-side tool requests as a count rather than folding
  them into a token cost. A model id with no published rate has its tokens
  counted and its cost withheld, and the run exits `3` with the total marked
  incomplete rather than pricing it at a guessed rate; a runtime with no
  readable local records exits `4` with a stated reason instead of an estimate.
  Claude Code is the supported runtime in this release.

  Repeated transcript records are reconciled to the largest snapshot per
  request rather than deduplicated by first-seen, because the copies a
  streaming response leaves behind are not identical and the earliest one can
  hold a small fraction of the final output tokens. Days bucket in a real IANA
  local zone so each timestamp gets the offset that applied at that moment.
  Records carrying negative counters or no request identity are excluded and
  counted rather than silently reducing or collapsing the total, a directory
  holding no readable transcripts reports unavailable instead of a confident
  zero, and impossible calendar dates are rejected as usage errors.

  The skill's instructions state the pricing scope explicitly — every request
  is priced at the synchronous list rate, with batch processing's 50% discount
  deliberately not modeled because coding-agent requests are interactive — and
  include a short reading guide relating a report's cache-read, cache-write,
  and output shares to the published rate ratios.

## [0.1.0] - 2026-08-15

First public release.

### Added

- `memory-lint` — a version-pinned wrapper skill that runs the published
  `memory-lint` CLI as a read-only diagnostic over a Markdown memory or
  documentation corpus. The adapter never installs dependencies while running.
  When the pinned distribution is absent, version-mismatched, or present but
  unimportable it exits `2` and prints the exact pin alongside a runnable
  install command. Otherwise it preserves the CLI's own output and exit status,
  so `1` continues to mean "lint findings" rather than a failure to run, and
  abnormal termination of the delegated CLI is normalized to `2` rather than
  leaking a raw signal status.
- Repository contract in [CONTRIBUTING.md](CONTRIBUTING.md) — the two validated
  skill forms, vendored implementation and version-pinned wrapper, with
  exact-pin syntax, failure-message obligations, and clean-environment
  requirements.
- Fixture harness (`scripts/run_skill_fixtures.py`) — validates every skill
  unit. For wrapper-form skills it proves the absent-dependency error, resolves
  each exact pin from the public package index in a fresh virtual environment,
  asserts the installed version matches the pin, and runs the declared smoke
  command plus the skill's own fixtures.
- Continuous integration running the same gates on every pull request.

## Pinned tool versions

Wrapper-form skills delegate to an exact published version. This table records
which release carried which pin, so a pin change stays traceable without
reading every entry above.

| Release | Skill | Pinned distribution |
| --- | --- | --- |
| 0.4.11 | `memory-lint` | `memory-lint==0.1.0` |
| 0.4.10 | `memory-lint` | `memory-lint==0.1.0` |
| 0.4.9 | `memory-lint` | `memory-lint==0.1.0` |
| 0.4.8 | `memory-lint` | `memory-lint==0.1.0` |
| 0.4.7 | `memory-lint` | `memory-lint==0.1.0` |
| 0.4.6 | `memory-lint` | `memory-lint==0.1.0` |
| 0.4.5 | `memory-lint` | `memory-lint==0.1.0` |
| 0.4.4 | `memory-lint` | `memory-lint==0.1.0` |
| 0.4.3 | `memory-lint` | `memory-lint==0.1.0` |
| 0.4.2 | `memory-lint` | `memory-lint==0.1.0` |
| 0.4.1 | `memory-lint` | `memory-lint==0.1.0` |
| 0.4.0 | `memory-lint` | `memory-lint==0.1.0` |
| 0.3.0 | `memory-lint` | `memory-lint==0.1.0` |
| 0.2.0 | `memory-lint` | `memory-lint==0.1.0` |
| 0.1.0 | `memory-lint` | `memory-lint==0.1.0` |

[0.4.11]: https://github.com/kiloloop/kiloloop-skills/compare/v0.4.10...v0.4.11
[0.4.10]: https://github.com/kiloloop/kiloloop-skills/compare/v0.4.9...v0.4.10
[0.4.9]: https://github.com/kiloloop/kiloloop-skills/compare/v0.4.8...v0.4.9
[0.4.8]: https://github.com/kiloloop/kiloloop-skills/compare/v0.4.7...v0.4.8
[0.4.7]: https://github.com/kiloloop/kiloloop-skills/compare/v0.4.6...v0.4.7
[0.4.6]: https://github.com/kiloloop/kiloloop-skills/compare/v0.4.5...v0.4.6
[0.4.5]: https://github.com/kiloloop/kiloloop-skills/compare/v0.4.4...v0.4.5
[0.4.4]: https://github.com/kiloloop/kiloloop-skills/compare/v0.4.3...v0.4.4
[0.4.3]: https://github.com/kiloloop/kiloloop-skills/compare/v0.4.2...v0.4.3
[0.4.2]: https://github.com/kiloloop/kiloloop-skills/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/kiloloop/kiloloop-skills/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/kiloloop/kiloloop-skills/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/kiloloop/kiloloop-skills/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/kiloloop/kiloloop-skills/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/kiloloop/kiloloop-skills/releases/tag/v0.1.0
