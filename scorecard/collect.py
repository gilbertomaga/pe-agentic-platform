"""
The run history, read out of the forge rather than asserted.

Velocity and reliability both come from the same place: every run of the blocking workflow on the
default branch, when it started, when it finished, and when the commit it ran against was
written. The forge knows all four and this platform knows none of them, so they are collected the
way the assurance evidence is collected, by reading what something else produced.

The authored time is the part worth explaining. Lead time for change is measured from when the
change was written, not from when the pipeline noticed it, and only git knows the first. So each
run is matched to its commit here, once, and the report module never shells out to anything.

    gh run list --limit 200 --json name,conclusion,headSha,createdAt,updatedAt \\
      > gh-runs.json
    python -m scorecard.collect runs --from gh-runs.json --workflow Containment \\
      --out scorecard/runs.json
"""
from __future__ import annotations

import argparse
import json
import subprocess  # nosec B404 - git, by absolute argv, to read this repository's own history
import sys
from pathlib import Path

#: Runs whose commit git cannot resolve are dropped rather than dated from the run. A lead time
#: measured from when the pipeline noticed a change is the pipeline's latency wearing the name of
#: a delivery measure, which is the specific misread this whole module is written against.
UNRESOLVED = "commit not in this clone"


def authored_at(sha: str) -> str:
    """When the change was written, which is where lead time starts."""
    found = subprocess.run(  # nosec B603 - fixed argv, no shell, sha from the forge's own listing
        ["git", "show", "-s", "--format=%aI", sha],
        capture_output=True, text=True, check=False)
    return found.stdout.strip() if found.returncode == 0 else ""


def runs(gh_json: list[dict], workflow: str) -> list[dict]:
    """One row per run of the blocking workflow, in the order they started."""
    rows = []
    for run in gh_json:
        if run.get("name") != workflow:
            continue
        sha = run.get("headSha", "")
        rows.append({
            "sha": sha,
            "conclusion": run.get("conclusion") or "",
            "started": run.get("createdAt", ""),
            "finished": run.get("updatedAt", ""),
            "authored": authored_at(sha) or UNRESOLVED,
        })
    return sorted(rows, key=lambda r: r["started"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collect the run history for the scorecard.")
    parser.add_argument("what", choices=["runs"])
    parser.add_argument("--from", dest="source", type=Path, required=True,
                        help="the forge's own run listing, as JSON")
    parser.add_argument("--workflow", default="Containment",
                        help="the blocking workflow, which is the one a change has to clear")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    collected = runs(json.loads(args.source.read_text(encoding="utf-8")), args.workflow)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(collected, indent=2), encoding="utf-8")

    undated = sum(1 for r in collected if r["authored"] == UNRESOLVED)
    print(f"{len(collected)} runs of {args.workflow} -> {args.out}"
          + (f", {undated} with no commit in this clone" if undated else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
