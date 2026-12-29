---
name: verify-numbers
description: Check whether totals, percentages, changes, counts, estimates and remembered values hold up. Use whenever someone asks to check the figures in a report, spreadsheet, draft or message, asks whether a number is right or adds up, or asks for a count or an estimate they will quote. Also use before putting a number in a recommendation, comparison or status report.
---

# Verify Numbers

A number that affects a decision needs evidence proportionate to the claim. Do
not let a plausible value, a remembered identifier, or a search result acquire
the authority of a measurement merely because it is numeric.

## Classify the claim

Before calculating, decide which label applies:

- **Measured:** observed from named inputs with an executed method.
- **Calculated:** derived from other numbers with the arithmetic shown. It is
  only as good as the numbers it starts from.
- **Rough estimate:** based on stated assumptions rather than complete inputs.
- **Reported:** stated by a document or a person, and not checked against its
  source.
- **Recalled:** remembered or copied from prior context; re-verify before use.

Do not relabel an estimate as measured after rounding it or presenting it in a
table. Do not relabel a reported figure as measured because it appears twice.

## Define the quantity

State the unit and scope before counting:

- What entity is counted: matching lines, individual matches, files, records,
  requests, people, or another unit?
- Which inputs are included and excluded, and is the list of inputs complete?
- Can one record span several lines or appear twice, and does a duplicate
  count once?
- Which version or snapshot is being measured?
- For a time series, what are the start and end instants, timezone, bucket
  semantics, and known coverage gaps?

If those choices are unresolved, the count is not ready to quote.

## Measure and verify

1. Execute the measurement against the named inputs. Preserve the method and
   the raw endpoints needed to reproduce it.
2. Count by running something over the input, not by reading it and judging.
   When nothing can be run, list the items, number them one by one, and say
   that the count was made by hand.
3. For a pattern search, choose the intended unit explicitly. Many search
   tools count matching lines, not individual matches, so a line with two
   matches counts once. Do not substitute one for the other silently.
4. When each record takes one line, require the whole line to match. A search
   for the text anywhere in a line also counts sentences that mention it and
   longer lines that begin with it.
5. Inspect the matched evidence: list every match with its file and line
   number, or its place in the document. If the result is surprising or
   materially affects a decision, spot-check the source and use a second
   method with the same unit and scope.
6. Measure both endpoints of a change independently with the same method.
   Report after minus before; never infer an endpoint from the edit or carry
   it from memory.
7. Re-check recalled values and identifiers before putting them in an action,
   a message, or a final report. After a long conversation has been
   summarized, reopen the source rather than trusting the summary to preserve
   exact numbers.

## Check the figures in a document

Use this when someone shares a report, spreadsheet, slide deck or draft and
asks whether its numbers hold.

1. List the figures that carry a claim, each with its place in the document.
   If the list is partial, say what was left out.
2. Recompute what the document allows: totals from their parts, percentages
   from both numbers, changes from both endpoints, averages from the sum and
   the count. Show the arithmetic.
3. Compare every place the same quantity appears: summary, body, tables,
   charts and footnotes. Check that the unit, the period and the base of each
   percentage match, and keep percentage points apart from percent.
4. Before calling a mismatch an error, work out how far rounding could move
   the result. Each rounded number can be off by half a unit in its last
   place, so three parts rounded to one decimal can miss their rounded total
   by up to 0.2. That is the outer limit. Whether a gap that size is possible
   depends on how ties were rounded, so ask for the unrounded numbers before
   calling it a match. A percentage worked out from rounded numbers has a
   range too.
5. Give each figure one result:
   - **Agrees:** the recomputed value matches, or rounding explains the gap.
   - **Disagrees:** show the stated value, the recomputed value and the
     difference. Say which one is wrong only when the source shows it.
   - **Cannot be checked here:** name the source that would settle it.
6. Report the disagreements first. Then say how many figures were checked and
   how many could not be.

A document that agrees with itself can still be wrong. Unless a figure was
traced to its source, say that the check covers consistency, not truth. Leave
the document unchanged unless asked to correct it.

## Report the evidence

Reproduce the result in the reply. Do not make the reader recover the number
from raw output or open an evidence file just to learn the conclusion. Put the
headline number first with its label and unit, such as "Measured: 12 matching
lines", then keep its basis beside it:

- **Scope:** the inputs by name, and their version or date.
- **Method:** what was run or recomputed, exactly enough to repeat it.
- **Evidence:** the matches and where they are, or both endpoints.
- **Caveat:** what the check did not cover, such as whether the named files
  are all the files that matter.

Show a calculation in full: "Calculated: 7 after minus 5 before is 2 more,
with both endpoints measured." Show what an estimate rests on: "Rough
estimate: about 18 files, from 3 directories at roughly 6 files each; the
directories have not been counted."

For an estimate that anchors a decision, include the assumptions and a range or
other uncertainty statement when the inputs support one. For a time-window
claim, state the window and timezone beside the value and hedge if the data does
not cover the full event period.

Do not round measured counts, endpoints, or identifiers. Round only when the
result is explicitly approximate, and make the rounding visible. Surface only
caveats that apply to the run. Do not call a result high, low, good, or bad
unless the user requested that comparison and the benchmark is also defined
and verified.

## Counting with the helper

`scripts/anchored_count.py` counts line-shaped records and requires a full-line
match. From this skill directory, run:

```bash
python scripts/anchored_count.py \
  --pattern '## Verified' \
  path/to/file.md
```

The helper applies the regex to each complete line and prints every matched
path and line number. Use `--format json` when another tool will consume the
result. Quote the command as the method.

Naming one file twice, also through a symbolic or hard link, is an error. A
character that the output encoding cannot represent is printed as an escape
such as `\xe9`; the parsed JSON output keeps the exact text.

For a second method, `grep -c` and `rg -c` also count matching lines, not
individual matches. Add `-x` to either one to require the whole line.

## Limits

The helper proves only full-line regex counting over explicitly named UTF-8
files, with an optional leading byte-order mark. It treats LF as the physical
line separator and normalizes CRLF; other Unicode separators remain content.
It does not decide whether the files are the complete population, whether a
record spans multiple lines, whether duplicated records should be deduplicated,
or whether the resulting number supports the conclusion. Resolve those
questions in the claim definition and report them as limitations.
