"""Review operator-selected Terraform snapshots locally over MCP stdio."""
import argparse
import json
import logging
import os
from pathlib import Path
import stat
import sys

from review import review_plan

MAX_BYTES = 8 * 1024 * 1024
TOOL = "review_saved_plan"


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("Duplicate JSON member.")
        obj[key] = value
    return obj


def _invalid_constant(_value):
    raise ValueError("Expected finite JSON numbers.")


def load_summary(path):
    # Never wait for stdin, a pipe or a device. Bound the read even if the
    # original file grew after the stat. Do not include the path in errors.
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError
        flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) |
                 getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
        with os.fdopen(os.open(path, flags), "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
                raise ValueError
            raw = source.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError
        plan = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                          parse_constant=_invalid_constant)
    except (OSError, ValueError, RecursionError, OverflowError):
        raise ValueError("Expected a readable, unique-key UTF-8 JSON file up to 8 MiB.") from None
    return review_plan(plan)


def report_for(plan, baseline=None):
    current = load_summary(plan)
    report = {"current": current}
    if baseline is not None:
        old = load_summary(baseline)
        deltas = {}
        for key in ("resource_changes", "resource_drift", "deferred_changes", "output_changes"):
            diff = {label: count - old[key][label] for label, count in current[key].items()
                    if count != old[key][label]}
            if diff:
                deltas[key] = diff
        for key in ("action_invocations", "deferred_action_invocations"):
            if current[key] != old[key]:
                deltas[key] = current[key] - old[key]
        report["comparison"] = {
            "baseline_flags": old["flags"],
            "baseline_warnings": old["warnings"],
            "current_minus_baseline": deltas,
        }
    return report


async def serve(report):
    from mcp import types
    from mcp.server import Server
    from mcp.server.stdio import stdio_server

    server = Server("terraform-plan-reviewer")

    @server.list_tools()
    async def list_tools():
        return [types.Tool(
            name=TOOL,
            description="Show local startup snapshot counts, warnings, zero-based resource "
                        "indices and optional count deltas. Restart after changing a plan. "
                        "Equal counts do not imply equal objects. Never grants approval.",
            inputSchema={"type": "object", "properties": {}, "additionalProperties": False},
            annotations=types.ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                              idempotentHint=True, openWorldHint=False),
        )]

    # Reject all arguments ourselves so schema errors cannot echo caller data.
    @server.call_tool(validate_input=False)
    async def call_tool(name, arguments):
        if name != TOOL or arguments:
            raise ValueError("Only review_saved_plan with no arguments is supported.")
        return report

    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, help="Compare counts with this earlier plan")
    parser.add_argument("--print", action="store_true", help="Print one summary instead of serving MCP")
    args = parser.parse_args()
    try:
        report = report_for(args.plan, args.baseline)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if args.print:
        print(json.dumps(report, indent=2))
    else:
        import anyio
        # In this stdio process, both the SDK logger and the root logger may
        # include tool names or invalid request arguments in warning messages.
        # Return protocol errors to the client and keep error logging enabled.
        logging.basicConfig(level=logging.ERROR)
        anyio.run(serve, report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
