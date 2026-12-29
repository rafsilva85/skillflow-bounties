import asyncio
import json
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from actions import app
from cases import migration, samples
from toolkit.dependencies import update
from toolkit.migration import reconcile
from toolkit.pipeline import analyze
from toolkit.standup import standup
from toolkit.terraform import review_plan

client = TestClient(app)


def check(result, path, expected):
    for k in path:
        result = result[k]
    assert result == expected


@pytest.mark.parametrize(
    "name", ["resolve", "analyze", "update", "meeting", "schema", "review"]
)
@pytest.mark.parametrize("i", range(3))
def test_example(name, i):
    payload, path, expected = samples[name][i]
    if name in ("resolve", "analyze", "update"):
        raw = subprocess.run(
            [sys.executable, "run.py", name],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            check=True,
            timeout=10,
        )
        result = json.loads(raw.stdout)
    else:
        response = client.post("/" + name, json=payload)
        assert response.status_code == 200
        result = response.json()
    check(result, path, expected)


async def exercise_mcp():
    proc = StdioServerParameters(command=sys.executable, args=["server.py"])
    async with stdio_client(proc) as (reader, writer):
        async with ClientSession(reader, writer) as conn:
            await conn.initialize()
            tools = (await conn.list_tools()).tools
            assert {t.name for t in tools} == {
                "standup",
                "reconcile",
                "document_tools",
                "review_plan",
            }
            for tool in tools:
                for payload, path, expected in samples[tool.name]:
                    reply = await conn.call_tool(tool.name, payload)
                    assert not reply.isError, reply.content
                    check(json.loads(reply.content[0].text), path, expected)


def test_stdio():
    asyncio.run(asyncio.wait_for(exercise_mcp(), 30))


def test_reconcile_round_trip():
    made = reconcile(**migration())["create"]
    assert reconcile(**migration(existing=made))["unchanged"] == ["jira:OPS-7"]
    with pytest.raises(ValueError):
        reconcile(**migration(existing=made + made))


def test_reverse():
    issue = {"identifier": "OPS-1", "state": {"name": "Done"}, "title": "count"}
    assert (
        reconcile("linear", [issue], [], {"Done": "Closed"})["create"][0]["state"]
        == "Closed"
    )


def test_revisions_and_timezone():
    events = [
        dict(ts="60000", user="A", text="Today: initial"),
        dict(
            ts="60100",
            subtype="message_changed",
            message=dict(ts="60000", user="A", text="Today: revised"),
        ),
        dict(ts="60010", user="B", text="Today: gone"),
        dict(ts="60200", subtype="message_deleted", deleted_ts="60010"),
    ]
    assert standup(events[::-1], "1970-01-02", "Asia/Tokyo") == {
        "A": {"next": [{"text": "revised", "ts": "60000"}]}
    }


def test_no_attribute_echo():
    result = review_plan(
        [
            dict(
                address="b",
                previous_address="a",
                change={"actions": ["delete"], "before": {"note": "private"}},
            )
        ],
        ["a"],
    )
    assert result["review"] and "private" not in str(result)


def test_preserve_line_endings():
    assert (
        update({"a": "demo==1.0\r\n"}, "demo", "1.0", "1.1")["files"]["a"]
        == "demo==1.1\r\n"
    )


def test_conflicting_pins():
    for line in ['demo==1.0 ; python_version>"3"', "demo==1.0 --hash=sha256:abc"]:
        assert update({"a": line}, "demo", "1.0", "1.1")["blocked"]


def test_cycle_and_missing():
    with pytest.raises(ValueError):
        analyze({"a": {"needs": ["a"], "seconds": 2}})
    with pytest.raises(ValueError):
        analyze({"a": {"needs": ["b"], "seconds": 2}})


def test_invalid_date():
    assert client.post(
        "/meeting", json={"notes": "- [ ] @a due 2026-02-30", "as_of": "2026-02-10"}
    ).json()["tasks"][0]["clarify"]


def test_read_index(tmp_path, monkeypatch):
    from git_preview import preview

    monkeypatch.chdir(tmp_path)

    def git(*args):
        return subprocess.check_output(["git", *args])

    git("init", "-q")
    path = tmp_path / "user settings.ini"
    rows = []
    for i, body in enumerate(("[a]\nx=1\ny=1", "[a]\nx=2\ny=1", "[a]\nx=1\ny=3"), 1):
        path.write_text(body)
        oid = git("hash-object", "-w", path.name).decode().strip()
        rows.append(f"100644 {oid} {i}\t{path.name}\n")
    subprocess.run(
        ["git", "update-index", "--index-info"],
        input="".join(rows),
        text=True,
        check=True,
    )
    before = git("ls-files", "-u")
    untouched = path.read_bytes()
    data = preview(path.name)
    assert data["merged"] == "[a]\nx = 2\ny = 3\n\n"
    assert "+y = 3" in data["diff"]
    assert before == git("ls-files", "-u") and untouched == path.read_bytes()
    with pytest.raises(ValueError):
        preview("other.ini")
