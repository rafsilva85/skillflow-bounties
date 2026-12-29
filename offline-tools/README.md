# Offline engineering tools

[Choose a tool and inspect its three worked examples](engineering/README.md). Each tool can be evaluated independently using synthetic data. The tools operate on exported records, local input or a read-only Git index. No vendor credentials or outbound requests are needed at runtime.

## Local evaluation

Use Python 3.11 and Git. Run all commands from the directory containing this README.

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q
```

## Try a three-way Git merge

For an unresolved INI file, run `python /absolute/path/to/git_preview.py relative/path.ini` from the Git repository root. Only regular files with all three stages are supported. If either side deletes a key that the other edits, the tool reports the conflict and returns no file. Use this small example without a repository.

```sh
python run.py resolve <<'JSON'
{"base":"[ui]\na=1\nb=1","ours":"[ui]\na=2\nb=1","theirs":"[ui]\na=1\nb=3"}
JSON
```

Expect a single section with a = 2 and b = 3. ConfigParser normalizes layout and drops comments. Review the preview locally before copying changes. The tool never stages or writes files.

## Interfaces

- **MCP** — Start `python server.py` over stdio. Request `tools/list` to discover the four argument schemas. The Jira/Linear tool plans migration using normalized destination records. Slack input covers one channel. The documentation generator accepts tool catalogs. Terraform review takes only address and lifecycle metadata.
- **GPT Actions** — Run `python -m uvicorn actions:app` and open http://127.0.0.1:8000/docs locally. Each action folder includes a separate OpenAPI document. The example hostname must be replaced with an authenticated HTTPS deployment for live GPT use. Path-based PR review assigns reviewers, schema analysis inspects plain index metadata, and meeting extraction requires explicit checkbox tasks.
- **Manus** — Use `python run.py update`, `resolve` or `analyze` with JSON on standard input. Each SKILL.md contains complete requests. The updater handles exact Python requirements. CI analysis models dependencies and ideal parallel capacity.

## Verification and boundaries

The tests exercise real MCP initialization and tool calls over stdio, the HTTP handlers in process, CLI subprocesses and a temporary multi-stage Git index. To regenerate the guides and action schemas, run `python guides.py`. To check instructions, run the upstream SkillFlow linter in its standard text mode with `--dir engineering`.

Only use authorized exports. Remove credentials, private chat and state values before passing data to an agent. The examples do not deploy services, connect to live accounts or change external projects. Platform marketplace approval and hosted trust scores are separate checks.

MIT, consistent with the bounty board. Implementation, examples and tests generated with OpenAI Codex.
