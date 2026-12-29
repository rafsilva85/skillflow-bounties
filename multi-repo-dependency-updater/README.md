# Multi-repo dependency updater

One service can take the latest version, another depends on a library that excludes it, and a third has its own upper bound. This Manus skill shows the decision for each checkout before changing any file. You choose exactly which plans to apply.

| Workflow | Inputs | Changes on approval |
| --- | --- | --- |
| Compare one or more Python releases | Local wheels and an active exact pin in `requirements.txt` | The version in that one line |
| Plan a specific npm release | A direct npm dependency and a v3 package lock | The manifest entry and matching lockfile |

## Try it offline

For Python mode, use Python 3.11+ with pip 23.3+ and [packaging](https://packaging.pypa.io/en/stable/) 23.2+ available to that interpreter. If you need these tools, install them in an isolated environment from an approved source. With those prerequisites in place, both demos run from the skill folder without an account or network connection.

```sh
python3 -I -B tests/python_demo.py
python3 -I -B tests/git_replay.py   # also requires Git
```

The first demo creates three temporary project directories with synthetic inputs and builds tiny local wheels with real dependency metadata. It runs pip with the same interpreter that launched the demo. The two candidates have different outcomes.

| Project | 1.10.0 | 1.9.1 |
| --- | --- | --- |
| api | Eligible | Eligible |
| batch job | Blocked by `legacy-bridge` requiring `trail-map<1.10` | Eligible |
| cli | Excluded in `pyproject.toml` | Eligible |

The highest common candidate is **1.9.1**. The report also shows the indirect move from `leaf` 3.0 to 3.1. The demo applies the API plan only. The next preview shows `unchanged`, `planned`, `planned`. The second demo repeats the workflow in 24 temporary Git repositories, approves nine files, checks every index and working tree, then retries the stale batch.

If setting up from scratch, the following optional step uses your configured package index. Use an existing trusted environment or a local mirror for an offline setup.

~~~sh
python3 -m venv ../updater-venv
. ../updater-venv/bin/activate
python3 -m pip install "pip>=23.3" "packaging>=23.2"
~~~

## Python examples

### Compare releases across projects

Use a trusted, flat directory of wheel files containing the current versions, candidates and their dependencies for your platform. Only local wheels are considered. The examples use the demo's package names as placeholders for your own projects.

```sh
python3 scripts/python_update.py trail-map ../api "../batch job" ../cli \
  --wheelhouse ../wheels --candidate 1.9.1 --candidate 1.10.0
```

The JSON lists the active pin location and candidate outcomes for each project. A `planned` row includes a review ID and `resolved_changes` for the full dry-run resolution, including transitive additions and removals. An absent version is shown as null. Inspect the conflict reason for a `blocked` row. A missing wheel can also block a plan. This does not imply the package is unavailable on a public index.

`highest_common` is the highest of the **supplied** versions that worked for all participating roots. A project without an active target in its requirements is skipped. An invalid baseline or missing required file prevents a common result. The resolver checks the original requirements even before reporting `unchanged`. Compatible results elsewhere remain reviewable.

### Apply a subset and verify it

After approval, replace `api_review_id` with the ID for the API and **that release**. Repeat `--apply` for each selected checkout. Supply exactly one candidate when writing.

```sh
python3 scripts/python_update.py trail-map ../api "../batch job" ../cli \
  --wheelhouse ../wheels --candidate 1.9.1 --apply "$api_review_id"
git -C ../api diff -- requirements.txt
python3 scripts/python_update.py trail-map ../api "../batch job" ../cli \
  --wheelhouse ../wheels --candidate 1.9.1
```

- The program compares releases numerically, honors environment markers and normalizes Python distribution names. It requires one active exact numeric pin such as `Trail_Map[geo] == 1.8.0`. The spelling, extras, marker, comments, line endings and file mode stay intact.
- If present, `requirements.in` and static `[project].dependencies` in `pyproject.toml` are additional read-only inputs. All active requirements are resolved together. `requires-python` must include the running interpreter. Python mode does not infer optional groups or rewrite project metadata.
- A successful pip dry run can still warn about missing extras. For each direct request, the planner checks the [installation report](https://pip.pypa.io/en/stable/reference/installation-report/) against the wheel's [declared extras](https://packaging.python.org/en/latest/specifications/core-metadata/#provides-extra-multiple-use). If a release drops `gps`, a checkout requiring `trail-map[gps]` cannot approve it. A checkout requiring only `trail-map` can still review the release. A missing extra in the baseline also blocks that checkout.
- Run a separate preview for each deployment environment. The marker test in `tests/test_python_update.py` limits one checkout to `trail-map<1.10` on Python 3.11. It expects 1.9.1 there and 1.10.0 on 3.12 or later.
- Resolution uses a temporary snapshot of the wheelhouse and [pip dry runs](https://pip.pypa.io/en/stable/cli/pip_install/#cmdoption-dry-run) with installed packages and public indexes disabled. No source builds, project imports or dependency installs are needed. The graph is a forecast for those wheels. It does not create a portable lockfile or verify runtime behavior.
- Identical inputs can reuse a successful resolution within one command. On apply a fresh resolution must match the reviewed checkout path, input files, proposed pin, interpreter and selected distributions including wheel digests. One unmatched ID stops the Python batch before any write. A later failure triggers best-effort rollback of earlier files whose contents still match this operation. Review `apply_error` and any paths marked for manual recovery. Concurrent writers and process termination can still require recovery.
- The presence of a [standard Python lockfile](https://packaging.python.org/en/latest/specifications/pylock-toml/) such as `pylock.toml` or `pylock.production.toml` at the project root blocks this workflow. A new lock discovered when rechecking an approved project invalidates its plan. Use the project's native tool instead.
- Only plain UTF-8 requirement lines are supported. Use the project's native workflow for hashes, includes, direct references, editable installs, other lockfiles or dynamic metadata. Do not hand-edit generated files if your project requires regeneration. The script blocks downgrades. A change of major version needs `--allow-major`.
- Exit 0 means a common choice was found and any selected writes succeeded. Exit 1 means no common release or an apply error. A deliberately selected subset can still have been written when an unselected project is blocked. Inspect the individual statuses. Exit 2 indicates invalid arguments or an unusable wheelhouse.

## npm examples

Keep the directory named `multi-repo-dependency-updater`. Import the folder or its ZIP as a Manus skill, or call the Python script directly. The npm workflow uses the Python standard library and the `npm` executable on PATH. No access token, server, plugin installation or project dependency install is required.

Use Python 3.9 or later, Node.js with npm 10 or 11, and a Unix-like environment. Provide the root of each independent npm project. Each needs a UTF-8 `package.json` and a v3 `package-lock.json` with matching root dependencies. The script handles stable exact pins, caret and tilde ranges in `dependencies` or `devDependencies`. It preserves the existing prefix, dependency group and manifest formatting.

Run commands from the skill folder or use an absolute path to `scripts/update.py`. The default mode uses the npm cache in `~/.npm`. If needed, pass `--cache /path/to/npm-cache`, outside the project roots. When a package is missing from cache, use `--online` only with permission to send package metadata requests to the public npm registry. A network request can reveal package names. Avoid private projects with unpublished package names.

### 1. Preview a patch across two projects

```sh
python3 scripts/update.py ms@2.1.3 ../api "../web app" --online
```

With `ms` locked at 2.1.2 in both projects, the report contains two `planned` rows. A production range of `^2.1.2` becomes `^2.1.3`, while a development range of `~2.1.2` becomes `~2.1.3`. Neither checkout changes during planning. Projects without a direct dependency are skipped.

### 2. Catch a peer conflict

```sh
python3 scripts/update.py react@19.0.0 ../standalone ../legacy --allow-major --online
```

A project pinned to React DOM 18.2.0 can block the React 19 change with `ERESOLVE`. Review its peer requirements separately. The standalone project's plan remains usable. The command returns 1 when any repository is blocked, including after a partial success.

### 3. Apply the reviewed API change, then repeat

Set `api_review_id` to the full ID printed for the API in example 1 after reviewing it. Omit the web project's ID to leave its files untouched.

```sh
python3 scripts/update.py ms@2.1.3 ../api "../web app" --online --apply "$api_review_id"
git -C ../api diff -- package.json package-lock.json
python3 scripts/update.py ms@2.1.3 ../api "../web app" --online
```

Expect `applied` for the API followed by `unchanged` on the second plan. The web project remains `planned`. Approve multiple projects by repeating `--apply` with distinct IDs. Use a fresh plan if inputs or resolution have changed. For scoped packages, pass the complete target, for example `@types/ms@2.1.0`.

### npm checks

- The JSON report lists a status and project path for every distinct root. A plan shows the old and new manifest specifications (`from_spec`, `to_spec`) and lockfile entries added, removed or modified. A metadata-only change may show the same version in both columns. A null value indicates an absent version. No raw npm log is printed.
- The locked target must satisfy the declared range, even for an unchanged result. If a caret range already resolves to the requested release, the helper leaves the existing lower bound alone. A successful plan checks the proposed dependency tree. A skipped or unchanged result does not validate unrelated packages.
- The helper stages just the two npm files. It runs `npm install --package-lock-only` for the exact target, compares the resulting manifest with the intended edit, and checks the staged pair with `npm ci --dry-run`. Strict peer checks are enabled. Lifecycle scripts, funding notices and audits are disabled. The dry run does not build, test or verify runtime compatibility.
- A new `npm-shrinkwrap.json` [takes precedence over the package lock](https://docs.npmjs.com/cli/v11/configuring-npm/package-lock-json/). The helper checks for alternate lockfiles and `.npmrc` at the start and before each replacement. If either appears between writes, it attempts to restore the original manifest and leaves the new file alone.
- Each ID covers the resolved directory and original and proposed file bytes. On apply, the script resolves again, checks that the ID still matches and verifies the inputs again immediately before replacement. Keep other editors and package managers idle. Each file replacement is atomic on the same filesystem. The pair is not a transaction. A normal second-write failure attempts to restore the first file if the script still owns that change. A process crash or concurrent edit may require manual recovery. Work on a clean branch or back up local work first.
- Exit 0 means all projects were processed without blocks or unmatched approvals. Check the statuses to see which files changed. Exit 1 means at least one block or unmatched approval. Exit 2 indicates a command-line error.

### npm boundaries

Use trusted, standalone npm projects with public registry packages. The script skips missing direct dependencies and blocks unsupported targets, downgrades, workspace projects, overrides, linked or non-registry packages, alternate lockfiles and project-specific `.npmrc` settings. A major change needs `--allow-major`. Treat pre-1.0 minor releases as potentially breaking too. No Git operation or service credential is needed. Keep the report private if project names or paths are sensitive.

## Verification

For the full test suite, provide both toolchains above. The Python pin suite is skipped on Python 3.9–3.10 or without packaging. Verify the test summary for skips. Keep work on a clean branch, and keep project paths and review reports private.

```sh
python3 -I -B -m unittest discover -s tests -v
```

The npm integration test starts a temporary loopback registry with synthetic packages. It exercises real npm resolution, cached replay, strict peer failure and selective application without fetching public packages. It is skipped if npm is missing. The remaining tests inject failures and verify unchanged files, formatting, version policies, stale approvals and rollback. To check the skill description, run the [project's linter](https://github.com/rafsilva85/skillflow-linter) on `SKILL.md`. Its quality score is separate from marketplace trust verification.
