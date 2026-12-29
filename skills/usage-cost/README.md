# usage-cost

Report a coding agent's locally recorded token usage, and what that usage would
have cost at published API rates, including documented promotions.

A subscription bills a flat fee, so nothing attaches a price to any individual
request. The tokens are recorded on disk anyway and API rates are published, so
the two combine into one number: **what this period's work would have cost had
it been billed per token through the API.**

That number is an equivalence, not an invoice. It does not predict a bill and it
is not what anyone was charged. It answers a narrower question — how much
metered work went through a flat-rate plan — computed entirely from files
already on the machine, with no network calls.

## What it looks like

```
Runtime: claude-code    Window: all recorded usage
Rate table: 2026-08-16 (USD, list rates)    Days: America/Los_Angeles

Period                          Requests      Tokens          Cost
------------------------------------------------------------------
Today (2026-08-15)                   974      228.5M        232.25
Yesterday (2026-08-14)             1,754      333.9M        435.29
This week (from 2026-08-10)        9,060        1.7B      2,503.72

By model, over the full window:

Model                               Requests          Tokens          Cost
--------------------------------------------------------------------------
Claude Fable 5                        28,615   6,594,388,669     11,226.52
Claude Opus 4.8                        7,348   1,695,400,179      1,707.17
Claude Opus 4.7                        8,516   1,515,189,685      1,453.50
Claude Opus 5                          2,701     702,639,489        533.76
Claude Sonnet 5                        3,260     214,884,210        141.14
Claude Sonnet 4.6                      2,202      81,621,428         76.97
Claude Haiku 4.5                          14         588,882          0.30
<synthetic>                               22               0  not billable
--------------------------------------------------------------------------
Total                                 52,678  10,804,712,542     15,139.36

Excluded as non-billable: <synthetic>.

Read 978 transcript file(s); merged 71,653 repeated record(s) into their requests.
4,580 request(s) had copies whose counts differed; the most complete snapshot of each was used.
```

> The shape of this example is a real run — the model mix, the cache-dominated
> token profile, the duplicate volume — but every count is perturbed by up to
> ±10% so it does not publish an actual usage volume. Costs are recomputed from
> the perturbed counts at the shipped rates, so the arithmetic remains
> self-consistent. Treat it as illustrative, not as a figure to check against.

An at-a-glance block leads, with tokens rounded to B/M/K; the per-model table
below keeps exact counts, because that is the figure worth recomputing by hand.
Passing an explicit window suppresses the block — the window is the same
question asked precisely.

## Run it

```bash
python scripts/usage_cost.py
python scripts/usage_cost.py --since 2026-08-01 --until 2026-08-31
python scripts/usage_cost.py --format json
```

A window edge can be an instant rather than a whole day, for the questions a
calendar day cannot ask -- usage since a seat switch part-way through the
afternoon, or usage up to right now:

```bash
python scripts/usage_cost.py --since 2026-08-11T17:20 --until 2026-08-11T18:00
```

A datetime `--since` includes the record stamped exactly at it and a datetime
`--until` excludes it, so two adjacent windows sum to the whole instead of both
counting the record on the boundary. A datetime written without an offset is
read in `--tz`; one written with an offset, or a trailing `Z`, is taken as
written. The two forms mix, and a date-only window behaves exactly as before.

For Codex's local rollouts and the recorded weekly account meter:

```bash
python scripts/usage_cost.py --runtime codex --since 2026-08-10 --until 2026-08-11 --tz UTC
```

The model table splits requests and tokens by Standard, Fast, Ultrafast and
unknown tier. Requests without a rate for their model, tier or prompt size
make the report incomplete (exit `3`). When the window contains a weekly
Codex meter, a separate block looks like this illustrative, synthetic example:

```text
Codex account rate limit — server snapshot at 2026-08-11T00:02:00Z
Used: 62.5%    Window: 10,080 minutes (weekly)
Resets: 2026-08-12T00:00:00+00:00 (UTC)
Highest observed usage in the newest weekly reset cluster (10-second tolerance).
This server figure is not derived from the local token total.
```

Codex uses `~/.codex/sessions` or `$CODEX_HOME/sessions`; `--data-root` can point
to another sessions directory. Rollouts that Codex has compressed (`.jsonl.zst`)
are read with Python 3.14 or later, or with the `zstd` command. Without either,
the report counts the ones it could not read and exits `3`. Repeated cumulative snapshots count once, and a
counter decrease starts a new segment. Input includes both cache subsets and
output includes reasoning, so neither is added twice. The recorded turn model
labels each increment; `Requests` counts increments, not necessarily user turns.
The meter is the server's account figure at the named instant, not a live read.

| Flag | Purpose |
| --- | --- |
| `--runtime` | Which runtime's records to read. Default `claude-code`. |
| `--data-root` | Override where those records live. |
| `--since` / `--until` | Restrict the window: a day (`YYYY-MM-DD`, the whole day in `--tz`) or an ISO 8601 datetime (an instant; `--since` inclusive, `--until` exclusive). |
| `--tz` | Zone whose calendar days usage is bucketed into. Default `local`. |
| `--rates` | Use a different rate table. |
| `--cwd` | Codex only: exact session working-directory match; meter stays account-wide. |
| `--format` | `table` (default) or `json`. |

Standard library only. Nothing to install (except the `zstd` command, if you
want compressed Codex rollouts read on Python 3.13 or earlier), no dependency
on any package index, and the report makes no network calls. (The optional rate-table refresh
described below is the one script that does.)

To scope tokens to one Codex project, add `--cwd /path/to/project`. Matching is
exact after lexical normalization, so child worktrees are separate. Sessions
without a recorded cwd are excluded. The meter remains account-wide, including
snapshots from excluded sessions, and the report labels that distinction.
The `cwd_filtered_out` diagnostic counts excluded increments only inside the
selected date or time window.

The meter accepts `codex` weekly windows (or legacy records with an absent or
null limit ID and an explicit weekly duration). Weekly durations allow ±1 minute
(10079–10081), preserving the reported value. It omits other limits and takes the highest
usage within 10 seconds of the newest reset epoch. A later stale-window record
cannot replace it. Tier attribution follows the most recent preceding
`thread_settings_applied` event in each file. See the
[Codex rules and pricing sources](SKILL.md#codex) for selection details and
limitations of per-increment cost estimates.

### Exit codes carry meaning

| Exit | Meaning |
| --- | --- |
| `0` | Report produced with complete pricing for billable usage. |
| `2` | Usage, configuration, or rate-table error. |
| `3` | Report produced with a partial total: some billable requests are unpriced, or some compressed Codex rollouts could not be read. |
| `4` | The requested runtime has no readable local usage source. |

Exit `3` is a successful run with a caveat, not a failure.

## Choices worth knowing about

**Days follow your local zone.** Records are stamped in UTC, but "today" means
your today, and bucketing in UTC files a US evening's work under tomorrow —
enough to move a third of a day's spend into the wrong row. The zone resolves to
a real IANA zone so each timestamp gets the offset that applied at that moment,
not the one in force today; a frozen offset would misplace winter records by an
hour and can shift them across midnight. The zone is printed in the header and
carried in JSON.

**Repeated records are reconciled, not deduplicated.** The transcript format
appends one API response several times as it streams, under a single
`message.id` / `requestId` pair — and the copies are *not* identical. Early
copies hold partial counts; later ones grow toward the final total. Summing
every line overstates usage badly, and keeping the first copy understates it
just as badly, because an early snapshot of a long response can hold a small
fraction of its final output tokens. Copies are merged per request to the
largest snapshot. In the rare case where copies tie at the same magnitude but
disagree — on how the tokens divide across classes, or on model or speed — the
latest-stamped copy wins; with nothing to order them, the request is dropped
and the drop reported rather than priced by read order. Both the merged count
and the number of requests whose copies actually differed are reported.

**Cache lifetimes are priced apart.** 5-minute and 1-hour cache writes bill at
different multiples of the input rate. The flat total is used whenever the split
carries nothing usable — including when the split field is present but empty —
and is attributed to the cheaper 5-minute tier, so such a record understates
rather than inflates. A split that falls short of the flat total has the
remainder carried at the 5-minute tier and the shortfall counted; one that
claims *more* than the flat total — the multi-iteration record shape, where the
legacy flat field lags the split — is used as stated, with the disagreement
counted.

**Untrustworthy records are excluded and counted.** Every raw counter is
validated before any fallback runs: a present counter must be a non-negative
integer, so corrupt values are rejected rather than masked as zeros, and a
record with no request identity is counted individually rather than merged with
every other identity-less record.

**Unknown model ids are never guessed at.** Resolution is an exact match, then
the same id with a trailing `-YYYYMMDD` removed — nothing matches by prefix or
similarity, so `claude-opus-5-turbo` resolves to nothing rather than to
`claude-opus-5`. A near-miss would produce a confident figure at the wrong rate,
which is worse than reporting the id as unpriced.

**Pricing coverage.** The token total counts every record observed. The cost
total covers priced, billable requests. A row with a mix of priced and
unpriced requests shows its priced subtotal as partial. JSON puts that
subtotal in `priced_cost`, with `priced_requests` and `priced_tokens`, and
leaves the full-row `cost` null.

**Decimal arithmetic throughout.** Rates are stored as decimal strings, so no
binary floating-point error enters the figure.

**Cache tiers are multiples of the input rate, per model.** The table's
`cache_multipliers` are the default — reads at 0.1x, 5-minute writes at 1.25x,
1-hour writes at 2x — and an entry may override any tier for itself. Claude
Fable 5.2, Claude Fable 5.1 and Claude Mythos 5.1 read cache at 0.025x input,
so a cache-heavy day on any of them would be over-priced four times over at the
default.

## What it cannot see

- **Only what this machine wrote.** Sessions with no local transcript or
  rollout, including work on other machines and deleted records, are invisible.
  Local token counts and Codex's server account meter have different scopes.
- **Server-side tools are priced per call.** Web search bills per call rather
  than per token, so it gets its own table row carrying its call count and
  cost, included in the total; it adds no tokens. A tool the rate table does
  not rate is counted and marked `UNPRICED`, like an unpriced model.
- **Rates can be stale.** `scripts/rates.json` is a versioned data file stamped
  by `rate_table_version`. Wrong rates produce a confidently wrong report, and
  the tests cannot catch that — they pin arithmetic, not rates. The refresh
  script below narrows the window; it does not close it.

## Runtime support

| Runtime | Status |
| --- | --- |
| `claude-code` | Supported — reads local session transcripts. |
| `codex` | Local rollout token counts and recorded account meter. Per-tier costs use published API rates, including documented promotions. Exits `4` without a source. |

Adding a runtime means one adapter class plus one registry entry — deduplication,
pricing, and reporting are all runtime-agnostic.

## Prior art

[`ccusage`](https://www.npmjs.com/package/ccusage) (npm, MIT) is the established
tool for reading Claude Code's local usage data and is more featureful for
interactive exploration. This skill is not a reimplementation and takes no
dependency on it. It differs in being agent-instructions-plus-a-script rather
than a CLI a person drives, in pinning its central cost claim to a synthetic
fixture with hand-derived arithmetic, and in treating unknown models and
unsupported runtimes as first-class reported states with their own exit codes.
For browsing personal usage interactively, `ccusage` is the better experience.

## Codex model price coverage

The table includes GPT-6.3 Astra, GPT-6.2 Astra and Sol, GPT-6.1 Sol and
Terra, GPT-5.6 Sol/Terra/Luna (and the documented `gpt-5.6` Sol alias), plus the API-key
models still named in the [Codex model guide](https://learn.chatgpt.com/docs/models).
The API-key models include GPT-5.5, GPT-5.4, GPT-5.4 Mini, GPT-5.2 and
GPT-5.3 Codex. Each row cites its official model page. GPT-6.3 Astra, the
GPT-6.2 pair and GPT-6.1 Terra are cross-checked
against [OpenAI's API pricing](https://developers.openai.com/api/docs/pricing).
Every row in this list except the GPT-6.2 pair and GPT-6.1 Terra also
carries a pinned OpenAI catalog cross-check.
All five GPT-6.3, GPT-6.2 and GPT-6.1 models listed above price cached input
at 0.05× the uncached input rate.
For GPT-6.3 Astra and the GPT-6.2 pair, the table uses the published 30-minute write rate for
unsplit Codex cache writes. GPT-5.5 and earlier charge no cache-write premium,
so separately recorded write tokens use 1× input.

GPT-5.5 and GPT-5.4 have Fast rates for prompts up to 272,000 input tokens.
Above that limit, their Fast requests are unpriced.

Ultrafast rates cover GPT-6.2 Astra and Sol, GPT-6 Astra, and GPT-6.1 Sol,
including long context. GPT-6.3 Astra does not support Ultrafast, so its
Ultrafast requests are unpriced. The GPT-6.2 promotion is 3× Standard through
February 28, 2027 Pacific time. Recheck the scheduled 6× rate on March 1,
2027 Pacific time and update `rate_table_version`. Each report applies one
rate snapshot to its whole window.

No published API price was established for `codex-auto-review` or
`gpt-6.1-astra` on 2026-10-15 UTC. They remain `UNPRICED`; neither is treated
as a free, non-billable local message or an alias of another model. Auto-review
in a ChatGPT-signed-in session is plan-exempt instead, shown with no cost and
split out as `totals.plan_exempt_tokens` (see [SKILL.md](SKILL.md#codex)).

## Refreshing the rate table

`scripts/refresh_rates.py` compares the table with the
[models.dev](https://models.dev) catalog (open source, MIT) read from its
repository at one exact commit, and merges new or changed rows with `--write`.
Run it when a model launches; the report itself never fetches anything.

```
$ python scripts/refresh_rates.py --commit 749384554e50b632adb5fdcd6950cff04123380f
anomalyco/models.dev@749384554e50 (anthropic) vs rates.json (rate_table_version 2026-12-21)
  note     claude-opus-4-8: table's fast variant is absent upstream
  note     claude-opus-5-6: table's fast variant is absent upstream
  absent upstream, left as-is: claude-mythos-5, claude-mythos-5-1, claude-sonnet-4-5, gpt-5.2, gpt-5.3-codex, gpt-5.4, gpt-5.4-mini, gpt-5.5, gpt-5.6, gpt-5.6-luna, gpt-5.6-sol, gpt-5.6-terra, gpt-6-astra, gpt-6-luna, gpt-6-sol, gpt-6.1-sol, gpt-6.1-terra, gpt-6.2-astra, gpt-6.2-sol, gpt-6.3-astra
  dated aliases covered by their base id: claude-haiku-4-5-20251001, claude-opus-4-5-20251101
  every catalog row agrees with the table
```

Exit `0` is agreement, `1` is differences found and not written, `2` is a
catalog or table that could not be read or an argument that was refused. The
commit must be a full 40-character SHA; branches, tags, and short SHAs are
refused, and `--write` always needs one to record. It reads both the catalog's
original flat `[cost]` layout and its schema-2 layout. Models the catalog does
not list, and the 1-hour cache-write rate, which the script never compares or
writes, stay hand-entered from the published pricing page — the script
reports them and leaves them alone. Fast variants the catalog lacks are kept
too, each reported as a `note`. A fast-mode or cache-write price that differs
exits `1`, even with `--write`, and is left for you to correct by hand. As of 2026-12-21, Claude Opus 5.6 has fast mode
only on Google Cloud. The table holds the
[rate Anthropic publishes](https://platform.claude.com/docs/en/about-claude/pricing#fast-mode-pricing)
for the Anthropic-managed service there; Google sets its own price for the
Google-managed one.

## Tests

```bash
python -m pytest -q fixtures/
```

The central claim is exact and hand-checkable: the synthetic transcript in
`fixtures/data/priced/` comes to exactly $1.2840 at the shipped rates, with the
arithmetic derived by hand in a comment above the assertion. A rate or parsing
change that moves the number fails a test instead of quietly reporting a
different total.

[SKILL.md](SKILL.md) holds the agent-facing instructions, including how results
should be reported back to a person.
