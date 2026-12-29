# Contributing

## Repository contract

Each `skills/<name>/` directory is one independent installation and
distribution unit. "Self-contained" means independently installable from its
own directory using only public, versioned dependencies. A skill must use one
of the two validated forms below.

### Vendored implementation

The original form carries its implementation bytes with the skill:

```text
skills/<name>/
  SKILL.md
  scripts/
    <embedded implementation>
  fixtures/
    test_<claim>.py
```

### Version-pinned wrapper

A thin wrapper may delegate to a published package when `SKILL.md` declares an
exact pin and the wrapper probe:

```yaml
---
name: example-wrapper
description: Run a published CLI through a skill adapter.
requires:
  - example-cli==1.2.3
wrapper:
  entrypoint: scripts/example_wrapper.py
  smoke_args: ["--help"]
---
```

The same `SKILL.md` must include a directly runnable install instruction for
every pin:

```bash
python -m pip install example-cli==1.2.3
```

Wrapper-form skills must satisfy all of these obligations:

- Every `requires:` entry uses exact `package==version` syntax. Ranges,
  wildcards, URLs, VCS references, local paths, and floating aliases are not
  accepted.
- The package and version resolve from the public package index in a clean
  virtual environment, and the resolved distribution version equals the pin.
- `wrapper.entrypoint` is a Python adapter under the skill's `scripts/`
  directory, and `wrapper.smoke_args` exercises a successful, side-effect-free
  command such as `--help` or `--version`.
- The wrapper does not install dependencies at runtime. When a dependency is
  absent it exits `2` and prints the exact pin plus an actionable
  `python -m pip install ...` command.
- Fixture tests run against the clean environment exposed through
  `SKILL_CLEAN_PYTHON` and `SKILL_ROOT`; they must invoke the real wrapper and
  prove a meaningful behavior claim.

Both forms must keep fixtures deterministic. Do not depend on an unpublished
repository or a package available only from a private index.

A `SKILL.md` must never put `$` directly before a digit. Claude Code
substitutes skill arguments into `$0`, `$1`, and so on before the model reads
the file, so an amount such as `$1.00` arrives rewritten. Write `USD 1.00`, or
a placeholder such as `$X.XX`. The fixture runner rejects the pattern.

### Plugin catalog

`.claude-plugin/marketplace.json` lists every skill as a Claude Code plugin.
Two changes need an edit there in the same pull request:

- **Adding a skill:** add its entry, with `./skills/<name>` as the source.
- **Changing any file under `skills/<name>/`:** set that entry's `version` to
  the release that will ship the change. Claude Code gives existing users a
  new copy only when the version changes. One new version covers every change
  to that skill until the release.

`tests/test_plugin_catalog.py` checks both, comparing each skill with its copy
on the public repository's `main` branch. The marketplace name and the plugin
names are part of users' install commands, so do not rename them.

### Text-only plugins for Anthropic's directory

Anthropic's plugin directory refuses scripts from publishers it has not
verified, so a skill listed there needs a second plugin without them.
`scripts/build_plugin_branch.py <skill> <empty-folder>` builds it from the
skill's own `SKILL.md`, leaving out the sections about its script, and adds the
listing files in `integrations/claude-plugin/<skill>/`. Never edit the built
files. To cover another skill, add its listing files and an entry in
`LISTINGS`.

Each plugin is published alone, in `plugins/<skill>/` on the branch
`claude-plugin-<skill>`. The directory accepts one submission for each
repository and folder, and the folder cannot change afterwards. The plugin has
its own `version` in the listing's `plugin.json`: raise it whenever the built
files change, whether the change came from the skill or from the listing.

The directory also refuses text that looks like a command, an option, a
settings file or an install step, even in a README, and it does not say which
words it matched. `tests/test_plugin_branch.py` looks for that kind of wording
in every built plugin. It is a local approximation of the directory's check, so
a pass here does not settle it. Web addresses may appear only in `plugin.json`
and as named links in the README, where the link's label is checked like any
other text.

## Where changes originate

Skill behavior, packaging, and runtime-adapter changes originate in this
repository. When a skill wraps a separately maintained tool, fix broadly
applicable tool behavior in that tool's owning repository before refreshing the
pin or fixtures here. Keep adapter-specific behavior and skill instructions in
this repository so the development source and distributed skill do not drift.

## Public-content checklist

Everything that survives `git archive` must be ready for public distribution:

- Use portable paths and neutral example identities.
- Exclude personal data, credentials, private repository names, and internal
  governance or review history.
- Keep provenance in private pull-request metadata, not distributed files.
- Keep generated artifacts and environment-specific state out of commits.
  One exception covers this rule and the one above: an illustrative example
  may keep the shape of a real run when every count in it is perturbed so no
  actual figure is published, the example says so where it appears, and the
  repository owner approves it.
- Do not cite issues or pull requests by number. A short `#<number>` reference
  resolves against whichever repository renders it, so it points somewhere
  unintended once the file is distributed. Link to a full URL when a reference
  is genuinely needed.

## Changelog

Record every user-visible change in [CHANGELOG.md](CHANGELOG.md) under
`Unreleased`, in the same pull request that makes the change. Entries are read
by people installing the skills, so describe the distributed artifact and the
behavior they can observe rather than the development history that produced it.

A change to a wrapper-form skill's `requires:` pin is always user-visible.
Record it as an entry and add the new pin to the pinned-tool-versions table
when the release is cut.

## Validation

Run the same gates as CI before opening a pull request:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
python scripts/run_skill_fixtures.py
```
