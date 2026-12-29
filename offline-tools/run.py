"""Manus and local command line entrypoint. Read a single JSON object."""

import json
import sys

from toolkit.conflicts import resolve
from toolkit.dependencies import update
from toolkit.pipeline import analyze

if __name__ == "__main__":
    functions = {"resolve": resolve, "update": update, "analyze": analyze}
    if len(sys.argv) != 2 or sys.argv[1] not in functions:
        raise SystemExit("Usage: python run.py resolve|update|analyze < input.json")
    try:
        print(
            json.dumps(
                functions[sys.argv[1]](**json.load(sys.stdin)),
                ensure_ascii=False,
                allow_nan=False,
            )
        )
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise SystemExit("Invalid input: " + type(exc).__name__) from None
