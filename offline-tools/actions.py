"""Read-only GPT Actions for structured exports. No storage or external calls."""

import re
from datetime import date

from fastapi import FastAPI
from pydantic import BaseModel, Field

app = FastAPI(title="Engineering review actions", version="1.0.0")


class Change(BaseModel):
    filename: str
    previous_filename: str | None = None
    additions: int = Field(ge=0, default=0)
    deletions: int = Field(ge=0, default=0)


class Review(BaseModel):
    files: list[Change]
    approved_teams: list[str] = Field(default_factory=list)


@app.post("/review", operation_id="reviewChanges")
def review(data: Review):
    """Route PR changes to reviewers by path, including the source of renames."""
    routes = {
        "release": r"(^|/)(\.github/workflows/|Dockerfile(?:\.|$))",
        "identity": r"(^|/)(auth|permissions|identity)(/|\.|$)",
        "dependencies": r"(^|/)(package-lock\.json|poetry\.lock|Cargo\.lock|go\.sum)$",
    }
    decisions = []
    for f in data.files:
        paths = [f.filename, f.previous_filename or ""]
        teams = sorted(
            k for k, r in routes.items() if any(re.search(r, p) for p in paths)
        )
        if teams:
            decisions.append(
                {
                    "path": f.filename,
                    "teams": teams,
                    "lines_changed": f.additions + f.deletions,
                }
            )
    needed = {k for x in decisions for k in x["teams"]}
    return {
        "routes": decisions,
        "missing_review": sorted(needed - set(data.approved_teams)),
    }


class Table(BaseModel):
    name: str
    # A composite index can serve filters on a leading prefix.
    indexes: list[list[str]]
    foreign_keys: list[list[str]]


@app.post("/schema", operation_id="reviewSchema")
def schema(tables: list[Table]):
    """Review foreign key index coverage and possible redundant index prefixes."""
    findings = []
    for t in tables:
        if any(
            not cols or len(set(cols)) != len(cols)
            for cols in t.foreign_keys + t.indexes
        ):
            return {"invalid": t.name, "findings": []}
        for fk in t.foreign_keys:
            if not any(set(idx[: len(fk)]) == set(fk) for idx in t.indexes):
                findings.append(
                    {"table": t.name, "kind": "uncovered_fk", "columns": fk}
                )
        for i, idx in enumerate(t.indexes):
            if any(
                other[: len(idx)] == idx and (len(other) > len(idx) or j < i)
                for j, other in enumerate(t.indexes)
            ):
                findings.append(
                    {"table": t.name, "kind": "review_prefix", "columns": idx}
                )
    return {"findings": findings}


class Meeting(BaseModel):
    notes: str = Field(max_length=50000)
    as_of: date


@app.post("/meeting", operation_id="extractTasks")
def meeting(data: Meeting):
    """Extract explicit Markdown tasks with dates, ownership and line evidence."""
    items = []
    for n, line in enumerate(data.notes.splitlines(), 1):
        m = re.match(r"^\s*[-*]\s+\[([ xX])\]\s+(.+)", line)
        if not m:
            continue
        closed = m[1].lower() == "x"
        owners = list(dict.fromkeys(re.findall(r"(?<!\S)@([\w.-]+)", m[2])))
        dates = re.findall(r"\b(?:due|期限)\s*[:：]?\s*(\d{4}-\d\d-\d\d)\b", m[2], re.I)
        try:
            due = date.fromisoformat(dates[0]) if len(dates) == 1 else None
        except ValueError:
            due = None
        items.append(
            dict(
                line=n,
                text=m[2],
                owners=owners,
                due=due,
                closed=closed,
                overdue=bool(not closed and due and due < data.as_of),
                clarify=not closed and (len(owners) != 1 or not due),
            )
        )
    return {"tasks": items}
