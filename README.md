# Kiloloop Skills

Agent-discipline skills for coding-agent runtimes (Claude Code, Codex):
self-contained, versioned, fixture-tested.

Each skill is an independent unit under `skills/<name>/`. It carries its own
instructions, deterministic scripts, and falsifiable fixtures. Self-contained
means independently installable: a skill either vendors its implementation or
wraps an exact version of a published package declared through `requires:`.
Neither form may depend on an unpublished repository or a floating dependency.

## Install

### Claude Code

In a Claude Code session, add this repository as a plugin marketplace once,
then install any skill by name:

```text
/plugin marketplace add kiloloop/kiloloop-skills
/plugin install verify-numbers@kiloloop
```

Replace `verify-numbers` with any skill [listed below](#available-skills), or
with `agent-estimate` for
[agent-estimate](https://github.com/kiloloop/agent-estimate), which estimates
how long a coding agent will take on a task. Run `/reload-plugins` to use the
plugin in the session you already have open.

Then ask for the work in plain words, or call the skill directly as
`/<plugin>:<skill>`. For the skills in this repository both names are the same.
agent-estimate's skill is called `estimate`:

```text
/verify-numbers:verify-numbers
/agent-estimate:estimate
```

Two plugins need a command-line tool that installing the plugin does not add.
For `memory-lint`, run the `python -m pip install` command in its
[SKILL.md](skills/memory-lint/SKILL.md). For `agent-estimate`, follow
[its install steps](https://github.com/kiloloop/agent-estimate#manual).

Claude Code does not update these plugins by itself unless you turn that on:
run `/plugin`, open **Marketplaces**, select `kiloloop` and turn on
auto-update. To update one plugin now, run this in your shell and restart
Claude Code:

```bash
claude plugin update verify-numbers@kiloloop
```

For the skills in this repository, the plugin version is the release that last
changed the skill, so you can look it up in the [changelog](CHANGELOG.md).
agent-estimate has its own versions and
[changelog](https://github.com/kiloloop/agent-estimate/blob/main/CHANGELOG.md).

### Codex, or without the marketplace

Copy one skill's directory into your agent's skills directory:

```bash
git clone https://github.com/kiloloop/kiloloop-skills.git
mkdir -p ~/.agents/skills && cp -R kiloloop-skills/skills/verify-numbers ~/.agents/skills/  # Codex
mkdir -p ~/.claude/skills && cp -R kiloloop-skills/skills/verify-numbers ~/.claude/skills/  # Claude Code
```

If you copied a skill into `~/.claude/skills` and later install its plugin,
delete the copy. Claude Code loads both, and the copy never updates.

## Development model

Skill behavior, packaging, and runtime-adapter changes originate here. When a
skill wraps a separately maintained tool, broadly applicable tool fixes belong
in that tool's owning repository before its pin or fixtures are refreshed. See
[CONTRIBUTING.md](CONTRIBUTING.md) for the repository contract.

## Validation

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
python scripts/run_skill_fixtures.py
```

The fixture runner intentionally passes when no skills exist. Once a
`skills/<name>/` directory is added, the same gate requires its `SKILL.md`, a
script, and at least one executable fixture test. Wrapper-form skills are also
installed in a clean environment: the gate proves the absent-dependency error,
resolves every exact pin from the public package index, asserts installed
versions, and runs the declared wrapper smoke command plus its fixtures.

## Available skills

- [`memory-lint`](skills/memory-lint/README.md) — lint Markdown memory and
  documentation corpora through the exact `memory-lint==0.1.0` release, with
  real fixture output and the skill's operating boundaries.
- [`usage-cost`](skills/usage-cost/) — report a coding agent's locally recorded
  token usage and what that usage would cost at published API list rates.
- [`verify-numbers`](skills/verify-numbers/README.md) — verify counts, deltas,
  estimates, recalled values, and time-window metrics with auditable scope,
  methods, and match evidence, or check the figures in a report.
- [`proof-before-done`](skills/proof-before-done/README.md) — execute declared
  completion claims and emit paste-ready evidence before reporting work done,
  verified, or tested.
- [`render-check`](skills/render-check/README.md) — review the surface a reader
  actually sees, with screenshots and measured layout across viewports,
  themes, and states, before reporting it done.
- [`dispatch-brief`](skills/dispatch-brief/README.md) — write a goal-only
  brief before handing work to another agent, and lint it for missing
  sections and side effects it asks for but never declares.
