"""Small, executable examples shared by the guides and protocol tests."""


def migration(state="Ready", existing=None):
    return dict(
        source="jira",
        issues=[
            dict(key="OPS-7", fields=dict(summary="Recount", status=dict(name=state)))
        ],
        target=existing or [],
        state_map={"Ready": "Todo"},
    )


def plan(actions, protected):
    return dict(
        resource_changes=[dict(address="db", change=dict(actions=actions))],
        protected=protected,
    )


def pins(second):
    return dict(
        package="demo_pkg",
        current="1.0",
        target="1.1",
        files={"api": "demo-pkg==1.0", "jobs": second},
    )


def stand(text):
    return dict(messages=[dict(user="U1", text=text, ts="0")], day="1970-01-01")


def catalog(name):
    return dict(name=name, inputSchema={"type": "object"})


def settings(left, right):
    return dict(base="[ui]\na=1\nb=1", ours="[ui]\n" + left, theirs="[ui]\n" + right)


def dag(n):
    return dict(
        jobs={
            "build": {"seconds": 4},
            "test": {"seconds": n, "needs": ["build"]},
            "lint": {"seconds": 8},
        }
    )


def notes(line):
    return dict(notes=line, as_of="2026-02-02")


def table(fk, indexes):
    return [dict(name="orders", foreign_keys=[fk], indexes=indexes)]


# Input, JSON path and expected value at that path.
samples = {
    "reconcile": [
        (migration(), ["create", 0, "title"], "Recount"),
        (migration("Blocked"), ["blocked", 0, "ref"], "jira:OPS-7"),
        (
            migration(
                existing=[
                    dict(external_ref="jira:OPS-7", id="L1", title="Old", state="Todo")
                ]
            ),
            ["update", 0, "set"],
            {"title": "Recount"},
        ),
    ],
    "review": [
        ({"files": [{"filename": "auth/login.py"}]}, ["missing_review"], ["identity"]),
        (
            {
                "files": [
                    {
                        "filename": "archive/a",
                        "previous_filename": ".github/workflows/run.yml",
                    }
                ]
            },
            ["missing_review"],
            ["release"],
        ),
        (
            {"files": [{"filename": "go.sum"}], "approved_teams": ["dependencies"]},
            ["missing_review"],
            [],
        ),
    ],
    "update": [
        (pins("demo_pkg==1.0 # nightly"), ["files", "jobs"], "demo_pkg==1.1 # nightly"),
        (pins("demo-pkg==1.2"), ["files"], {}),
        (pins("demo-pkg>=1.0"), ["blocked", 0, "repo"], "jobs"),
    ],
    "standup": [
        (stand("Done: counts"), ["U1", "done", 0, "text"], "counts"),
        (stand("今日：再検査"), ["U1", "next", 0, "text"], "再検査"),
        (stand("Blocker: waiting on PO"), ["U1", "blockers", 0, "ts"], "0"),
    ],
    "schema": [
        (table(["customer"], [["customer", "date"]]), ["findings"], []),
        (
            table(["customer"], [["date", "customer"]]),
            ["findings", 0, "kind"],
            "uncovered_fk",
        ),
        (
            table(["id"], [["id"], ["id", "date"]]),
            ["findings", 0, "kind"],
            "review_prefix",
        ),
    ],
    "document_tools": [
        ({"tools": [catalog("get")]}, ["review"], []),
        (
            {"tools": [], "previous": [catalog("old")]},
            ["review"],
            ["old: removed tool"],
        ),
        (
            {
                "tools": [
                    dict(
                        name="get",
                        inputSchema={
                            "type": "object",
                            "properties": {"id": {"type": "string"}},
                            "required": ["id"],
                        },
                    )
                ],
                "previous": [catalog("get")],
            },
            ["review"],
            ["get: now requires id"],
        ),
    ],
    "resolve": [
        (settings("a=2\nb=1", "a=1\nb=3"), ["merged"], "[ui]\na = 2\nb = 3\n\n"),
        (settings("a=2\nb=1", "a=3\nb=1"), ["merged"], None),
        (settings("b=1", "a=3\nb=1"), ["conflicts", 0, "key"], "a"),
    ],
    "review_plan": [
        (plan(["delete", "create"], []), ["replacements", 0, "destroy_first"], True),
        (
            plan(["create", "delete"], ["db"]),
            ["review", 0, "reason"],
            "protected resource deletion",
        ),
        (plan(["update"], ["db"]), ["review"], []),
    ],
    "meeting": [
        (notes("- [ ] @Kai ship due 2026-02-01"), ["tasks", 0, "overdue"], True),
        (notes("- [x] @Lin ship due 2026-01-01"), ["tasks", 0, "overdue"], False),
        (notes("- [ ] assign reviewer"), ["tasks", 0, "clarify"], True),
    ],
    "analyze": [
        (dag(8), ["wall_seconds"], 12),
        (dag(4), ["prioritize"], []),
        (dag(12), ["saving_if_halved", "test"], 6),
    ],
}
