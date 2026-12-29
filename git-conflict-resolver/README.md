# Git conflict resolver for Manus

A line merge can combine `print(8)` with an output of `7` and still exit successfully.
This skill compares the original versions of a notebook by cell ID and produces a
reviewable, unexecuted copy. It also handles regular Git files, including binary
add/add conflicts, modify/delete conflicts and individual text hunks.

## Try it

Use Python 3.10 or later. Git is required for repository mode and the full tests.
No Python packages, API key, kernel or network service are required. Run from
`git-conflict-resolver/`. On Windows, substitute `python` for `python3` if needed.

```sh
python3 -I -B examples/try_it.py
python3 -I -B tests/test_resolve.py -v
```

The examples create disposable notebook files, exercise the same CLI as the skill
and check the actual candidates. Tests also construct temporary Git repositories.

| Example in [try_it.py](examples/try_it.py) | What to review | Expected candidate |
| --- | --- | --- |
| Change one side to `print(8)`, run the previous code on the other | The stale result must disappear | Cell a contains `print(8)`, no outputs and a null execution count |
| Delete a on one side, edit a on the other | `--pick cell.a=theirs` keeps the edit | One cell with `x=1` |
| Insert x and y into the same gap | `--order a,y,x,b` records the intended order | Both new cells survive, y before x |

To package for Manus, zip this directory with [SKILL.md](SKILL.md) at the archive
root or one level down. Include the scripts, examples, tests and this guide.
[Manus package format](https://open.manus.im/docs/v2/skill.upload)

## Resolve a live conflict

Use the root of a trusted, locally complete working tree. Pass a single exact
UTF-8 path relative to that root, using forward slashes. The commands below
assume a file with two text conflicts. Replace the paths and review value.

```sh
python3 -I -B scripts/resolve.py plan --repo /work/demo --path notes.txt --hunks --preview
python3 -I -B scripts/resolve.py plan --repo /work/demo --path notes.txt --hunks \
  --pick hunk.1=ours --pick hunk.2=theirs
python3 -I -B scripts/resolve.py render --repo /work/demo --path notes.txt --hunks \
  --pick hunk.1=ours --pick hunk.2=theirs --review REVIEW_VALUE --out /work/notes.review.txt
```

- `plan` prints JSON. Check `needed` even on exit 0. A plan with outstanding
  choices is provisional. Repeat the plan with the choices to see the final order,
  mode and `candidate_sha256`. Source excerpts are opt-in and limited to the
  first 240 characters of each conflicting cell or hunk per version.
- `review` binds the input identity, modes, content and strategy. It detects stale
  inputs. It does not encode your decisions. Pass the same picks and ordering to
  both commands and check that both candidate digests agree.
- `render` requires all conflicts resolved and a fresh review value. It creates
  one new file using exclusive creation. The parent must exist. It reports Git
  mode separately and leaves the candidate's executable bit to the reviewer.
  A deletion decision only returns a recommendation. Omit `--out` in that case.
- Exit 2 indicates invalid input, a failed check or an I/O error. Stop and check
  the reason. No command stages changes or replaces an existing file.

### Which choices apply?

The [Git index](https://git-scm.com/docs/git-ls-files) provides stages 1 (base),
2 (ours) and 3 (theirs). The script reads the blobs directly. Any edits in the
working tree, including manual conflict resolutions, are outside this comparison.
Keep those changes and compare the candidate with them before doing anything else.

| Case | Behavior |
| --- | --- |
| Three notebook versions | Merge by cell ID. Choose `cell.ID` for a competing edit or edit/delete. Notebook `metadata` is one separate choice. |
| Text with `--hunks` | Use Git's diff3 merge in a temporary directory. Retain clean changes, decide each `hunk.N` in file order. Requires UTF-8, consistent LF or CRLF, and terminated lines. Existing marker-like lines stop this mode. |
| Other regular files | Compare entire blobs. Use `content` when both sides changed, preserving the selected bytes exactly. One-sided mode changes merge independently. |
| Add/add or modify/delete | Use `file` to pick a complete side including its mode or absence. A selected notebook still has execution results cleared. |

## Check a notebook even when Git found no conflict

Pass three original, unmodified files in **base, ours, theirs** order. This mode
also works outside a repository. Use a separate output directory for the copy.

```sh
python3 -I -B scripts/resolve.py plan --snapshots base.ipynb left.ipynb right.ipynb
python3 -I -B scripts/resolve.py render --snapshots base.ipynb left.ipynb right.ipynb \
  --review REVIEW_VALUE --out proposed.ipynb
```

The resolver targets [nbformat 4.5](https://nbformat.readthedocs.io/en/latest/format_description.html#cell-ids).
It requires unique stable IDs, treats a cell as one unit and normalizes multiline
source to a string. A move can coexist with a content edit. For concurrent insertions
it combines ordering constraints only when there is a unique sequence. A cycle
or tie needs an explicit list of all surviving IDs. Check that list for dependency
order. A changed ID represents a deletion and an insertion.

Every candidate notebook clears all code outputs, execution counts, cell execution
timing and notebook widget state. Even an unchanged cell can depend on earlier edits.
Keep the originals when outputs are needed. Notebook JSON is reserialized. Review
attachments and metadata separately. The built-in checks cover structure and IDs,
not every extension or schema constraint. Validate with your project's notebook
validator. No notebook content is executed.

## Limits

Each input is limited to 16 MiB. Use an ordinary, single-path file conflict.
Renames spanning multiple paths, symlinks, submodules, missing local objects and
older notebooks without stable IDs require manual handling. Check the whole Git
conflict list first. Git does not retain all rename relationships in one path's
stages. Choose a private scratch directory outside the target working tree for
output. Keep previews and candidate files local when source is confidential.

[MIT license](LICENSE)
