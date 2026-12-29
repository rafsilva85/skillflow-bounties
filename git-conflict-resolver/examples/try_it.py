"""Run the three README examples in a temporary folder. No repository required."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "resolve.py"


def notebook(ids, source="print(7)", saved=False):
    cells = []
    for key in ids:
        outputs = [{"output_type": "stream", "name": "stdout", "text": "7\n"}] if saved else []
        cells.append({"id": key, "source": source, "metadata": {}, "cell_type": "code",
                      "outputs": outputs, "execution_count": 1 if saved else None})
    return {"cells": cells, "nbformat": 4, "nbformat_minor": 5, "metadata": {}}


def demo(label, versions, *choices):
    with TemporaryDirectory() as tmp:
        files = [Path(tmp) / f"{side}.ipynb" for side in ["base", "ours", "theirs"]]
        for path, data in zip(files, versions):
            path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        out = Path(tmp) / "candidate.ipynb"

        def run(action, *extra):
            cmd = [sys.executable, "-I", "-B", SCRIPT, action, "--snapshots", *files, *extra]
            return json.loads(subprocess.check_output(cmd, cwd=tmp))

        first = run("plan")
        plan = run("plan", *choices) if choices else first
        print(label, "needs", first["needed"], "=>", list(choices))
        result = run("render", *choices, "--review", plan["review"], "--out", out)
        assert result["candidate_sha256"] == plan["candidate_sha256"]
        cells = json.loads(out.read_bytes())["cells"]
        print([(c["id"], c["source"], c["outputs"]) for c in cells])
        return cells


if __name__ == "__main__":
    edit = demo("Stale output", [notebook("a"), notebook("a", "print(8)"),
                                  notebook("a", saved=True)])
    assert edit == notebook("a", "print(8)")["cells"]
    deletion = demo("Edit vs delete", [notebook("a"), notebook(""), notebook("a", "x=1")],
                    "--pick", "cell.a=theirs")
    assert deletion == notebook("a", "x=1")["cells"]
    order = demo("Two insertions", [notebook("ab"), notebook("axb"), notebook("ayb")],
                 "--order", "a,y,x,b")
    assert order == notebook("ayxb")["cells"]
