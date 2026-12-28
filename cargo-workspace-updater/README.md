# Cargo workspace updater for Manus

Roll out one exact crates.io dependency update across independent Rust repositories.
Each checkout gets its own decision and review file. Cargo handles workspace
membership, version requirements and transitive dependencies. Only a selected
`Cargo.lock` changes during application.

## Installation

Copy this directory into the Manus workspace with [SKILL.md](SKILL.md) and
`scripts/` together. Run the commands below from this directory. Use Python
3.11 or later (standard library), Git and a Rust toolchain on PATH. Tested with
Python 3.12 and Cargo 1.90.0. The helper uses no hosted service or API keys.

Use trusted, self-contained Git checkouts with a tracked `Cargo.toml` and
`Cargo.lock` at the root. Make sure both the old and new dependency graphs
are available in Cargo's local cache or a configured directory source. Cargo
must be able to resolve the entire workspace offline, including target-specific
dependencies. Use a toolchain compatible with the checkout.

## Examples

### 1. A transitive dependency with one pinned consumer

Suppose the app in each workspace imports a local bridge crate. The bridge
uses `pocket` 1.0.0. Two deployments allow any 1.x release while the third
requires exactly 1.0.0. The test suite constructs this fixture locally.

```sh
python3 scripts/update.py pocket 1.1.0 ../east ../pinned ../west --out ../review-1
```

The JSON results are in input order. Expect `001.patch` and `003.patch`
for the compatible checkouts. The pinned workspace gets a `blocked` row
with Cargo's reason. Exit 1 flags partial failure. Both patches remain
available. No checkout changes during planning.

### 2. Keep a parallel major version

If one lockfile contains 1.0.0 and 2.0.0, choose the version to replace.
Omitting the selector reports the locked alternatives. Review indirect
changes in the added and removed package triples (name, version, source)
and the complete diff before deciding.

```sh
python3 scripts/update.py pocket 1.1.0 ../mixed --from 1.0.0 --out ../review-2
cat ../review-2/001.patch
```

The independent 2.0.0 requirement remains intact. A missing starting
version gives `version-absent`. A missing package gives `absent`.

### 3. Apply to one checkout and verify

After approving the first patch from example 1, apply only that change.
Keep the original `--from` selector when applying a plan that used it.

```sh
python3 scripts/update.py pocket 1.1.0 ../east --apply-reviewed ../review-1/001.patch
git -C ../east diff -- Cargo.lock
cargo test --frozen --manifest-path ../east/Cargo.toml
```

The helper repeats the resolution and checks for byte-identical patch
content. A modified review file or tracked edit blocks application. Git
applies the regenerated diff to the working tree, leaving the index alone.
The test command is a separate step that runs project code.

After committing the reviewed change in your usual workflow, a fresh
plan returns `current` with no patch for this checkout.

```sh
python3 scripts/update.py pocket 1.1.0 ../east --out ../review-3
```

## Behavior and limits

- Give each plan a new output directory outside all inputs. Exit 0 means
  no blocked results, 1 means one or more blocked checkouts and 2 indicates
  a command-line or output directory error. Check row states before applying.
- The helper copies tracked regular files to a temporary directory for each
  resolution. It rejects dirty tracked files, symlinks and submodules.
  Ignored and untracked files are excluded. Keep untracked local Cargo
  configuration, external path dependencies and ancestor workspaces out of
  the test setup. Only one workspace per Git root is supported.
- The helper runs `cargo metadata --frozen` before reporting even
  `current`, `absent` or `version-absent`. A stale lockfile or incomplete
  offline cache can block that checkout. Other checkouts still proceed.
  For an upgrade it runs `cargo update --offline -p NAME@OLD --precise TARGET`,
  validates again and checks patch applicability. It supports stable three-part
  upgrades for crates.io packages and leaves manifest requirements intact.
  Use separate changes for pin edits, downgrades or private registry work.
- Offline mode limits Cargo's network access. Git filters, Cargo configuration
  and compiler wrappers can still invoke local programs. Run in a trusted
  environment and avoid concurrent changes. Keep reports local because they
  may contain repository paths and resolver messages.

## Reproduce the tests

```sh
python3 -m unittest discover -s tests -v
```

Tests use temporary Git repositories, real Cargo and a generated local
directory source containing a tiny synthetic crate. The mixed-result test
applies one patch, verifies the other lockfiles and index stay unchanged,
compiles the selected app offline and checks its output. The suite also
covers stale reviews, multiple versions, missing sources and invalid inputs.

MIT license, following the repository README.
