"""Did the CI's full gate already judge the exact content of a commit, and what did it skip?

The release asks this about the commit under its bump instead of running the same suite again. The
answer is read from git and from the run itself, through `gh`:

- the run is one of `.github/workflows/ci.yml` (the light gate is another file), of this repository,
  completed, and every job its latest attempt owes ended well;
- what it checked out has the commit's tree. A `pull_request` run checks out a merge with the base,
  which is its head's tree only when the base was already in the head;
- its log is a whole, measured gate that passed, and every step and test it skipped is named.

No red may stand: a failed check on the commit, a failed run of the same tree, or a failed job of a
cancelled or unfinished one. There each job is judged by the last attempt that ended it, because a
repeat cancelled before the job, or still running, answered nothing about an earlier red. A list the
API cuts short of its `total_count` proves nothing. The runs of a tree are asked by each commit of
the clone that has it, however old; a run on a commit the clone lacks is not seen.

In a cancelled run, a red job that started after a cancelled job of the same attempt ended only told
of the cancellation, as a summary job that always runs does. A job stopped by its own timeout also
ends `cancelled`, so a later job that depends on it, runs anyway and really fails may be excused:
accepted, because a green run of every required check is still needed to prove.

    python3 -m scripts.toolchain.ci_proof [--commit REV] [--write DIR]

Exit 0 proved, 1 not proved, 2 could not tell; on 1 and 2 the whole local gate runs. `--write` leaves
`skipped-steps` and `skipped-tests` (pytest node ids), one per line, for `verify_repo.sh
--ci-proved`. Stdlib only.
"""

from __future__ import annotations

import argparse
import datetime
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ElementTree

PROVED, NOT_PROVED, UNKNOWN = 0, 1, 2
WORKFLOW = ".github/workflows/ci.yml"
MEASURED_SUITE = "unit tests (randomized order, parallel, measured)"
RED = ("failure", "timed_out", "startup_failure")
GREEN = ("success", "skipped", "neutral")
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_STAMP = re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ?")


class Refused(Exception):
    """A reason one run (or the whole read) cannot prove, with the exit it stands for."""

    def __init__(self, code: int, reason: str):
        super().__init__(reason)
        self.code = code


def run(argv: list[str], cwd: pathlib.Path, stdin: str | None = None) -> tuple[int, str, str]:
    try:
        done = subprocess.run(argv, cwd=cwd, input=stdin, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", check=False, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, "", str(exc)
    return done.returncode, done.stdout, done.stderr


class Reader:
    def __init__(self, root: pathlib.Path, gh=None):
        self.root = root
        self._gh = gh or (lambda args: run(["gh", *args], root))

    def git(self, *args: str) -> str | None:
        code, out, _ = run(["git", *args], self.root)
        return out.strip() if code == 0 else None

    def commits_of(self, tree: str) -> list[str]:
        """Every commit of the clone with this tree, reached by a ref or not."""
        code, out, _ = run(["git", "cat-file", "--batch-all-objects",
                            "--batch-check=%(objecttype) %(objectname)"], self.root)
        commits = [line.split()[1] for line in out.splitlines() if line.startswith("commit ")]
        if code == 0 and commits:
            code, out, _ = run(["git", "log", "--no-walk=unsorted", "--stdin", "--format=%H %T"],
                               self.root, "".join(f"{sha}\n" for sha in commits))
        if code != 0 or not commits:
            raise Refused(UNKNOWN, "git cannot list the commits of the tree")
        return [sha for sha, of in (line.split() for line in out.splitlines()) if of == tree]

    def is_ancestor(self, older: str, newer: str) -> bool:
        return run(["git", "merge-base", "--is-ancestor", older, newer], self.root)[0] == 0

    def gh(self, *args: str) -> str:
        code, out, err = self._gh(list(args))
        if code != 0:
            lines = (err or out).strip().splitlines()
            raise Refused(UNKNOWN, f"`gh {' '.join(args[:2])}` failed: {lines[-1] if lines else code}")
        return out

    def api(self, path: str, key: str | None = None):
        try:
            document = json.loads(self.gh("api", f"repos/{{owner}}/{{repo}}{path}"))
            return document if key is None else document[key]
        except (ValueError, KeyError, TypeError):
            raise Refused(UNKNOWN, f"unreadable answer for {path or 'the repository'}") from None

    def log(self, job: int) -> str:
        path = f"repos/{{owner}}/{{repo}}/actions/jobs/{job}/logs"
        # A newer `gh` withholds a log with colour codes without this flag; an older one lacks it.
        code, out, err = self._gh(["api", "--allow-escape-sequences", path])
        if code != 0 and "unknown flag" in err:
            code, out, err = self._gh(["api", path])
        if code != 0 or not out:
            raise Refused(UNKNOWN, f"the log of job {job} cannot be read")
        return out


def refuse_red(reader: Reader, path: str, key: str, reds, where: str) -> None:
    """No row of the list may be red, and every row it counts must be on the page read."""
    document = reader.api(path)
    rows = document[key]
    names = sorted(reds(rows))
    if names:
        raise Refused(NOT_PROVED, f"red {where}: {', '.join(names)}")
    if len(rows) < document["total_count"]:
        raise Refused(UNKNOWN, f"{len(rows)} of {document['total_count']} {key} read {where}")


def runs_of(reader: Reader, tree: str) -> list[dict]:
    """Every run of the full gate on a head with this tree, asked head by head: the newest runs of
    the workflow would leave an older red one of the same content unread."""
    found: list[dict] = []
    for head in reader.commits_of(tree):
        document = reader.api(f"/actions/workflows/{pathlib.PurePosixPath(WORKFLOW).name}"
                              f"/runs?head_sha={head}&per_page=100")
        rows = document["workflow_runs"]
        if len(rows) < document["total_count"]:
            raise Refused(UNKNOWN, f"{len(rows)} of {document['total_count']} runs read "
                                   f"of {head[:10]}")
        found.extend(r for r in rows if r["head_sha"] == head)
    return found


def told_of_the_cancellation(job: dict, jobs: list[dict]) -> bool:
    """Whether the job started after a cancelled job of its attempt ended. Without both times, no."""
    ends = [_when(other["completed_at"]) for other in jobs
            if other["conclusion"] == "cancelled" and other.get("completed_at")
            and other.get("run_attempt") == job.get("run_attempt")]
    return bool(ends and job.get("started_at")) and _when(job["started_at"]) > min(ends)


def red_jobs(jobs: list[dict], cancelled: bool) -> list[str]:
    """The jobs of a cancelled or unfinished run whose last attempt that ended them ended them red."""
    last: dict[str, tuple[int, bool]] = {}
    for job in jobs:
        red = job["conclusion"] in RED
        if not (red or job["conclusion"] == "success"):
            continue
        if red and cancelled and told_of_the_cancellation(job, jobs):
            continue
        ended = (job.get("run_attempt") or 0, red)
        last[job["name"]] = max(last.get(job["name"], ended), ended)
    return [name for name, (_attempt, red) in last.items() if red]


def expected_jobs(workflow: str) -> list[tuple[str, bool, str | None]]:
    """`(name, may be skipped, matrix value)` of every job the workflow declares, one per leg."""
    body = workflow.split("\njobs:\n", 1)
    if len(body) != 2:
        raise Refused(UNKNOWN, f"no `jobs:` in {WORKFLOW}")
    found: list[tuple[str, bool, str | None]] = []
    for block in re.split(r"(?m)^(?=  [\w-]+:\s*$)", body[1]):
        name = re.search(r"(?m)^    name:\s*(.+?)\s*$", block)
        if not re.match(r"  [\w-]+:", block):
            continue
        if not name:
            raise Refused(UNKNOWN, f"a job of {WORKFLOW} has no name")
        title, conditional = name.group(1), bool(re.search(r"(?m)^    if:", block))
        slot = re.search(r"\$\{\{\s*matrix\.([\w-]+)\s*\}\}", title)
        if not slot:
            found.append((title, conditional, None))
            continue
        values = re.search(rf"(?m)^        {re.escape(slot.group(1))}:\s*\[(.+)\]\s*$", block)
        if not values:
            raise Refused(UNKNOWN, f"the matrix of {title!r} cannot be read")
        for value in (v.strip().strip("'\"") for v in values.group(1).split(",")):
            found.append((title.replace(slot.group(0), value), conditional, value))
    return found


def shown(name: str) -> str:
    """A job name as the API answers it: GitHub cuts it at 100 characters."""
    return name if len(name) <= 100 else name[:97] + "..."


def parse_log(text: str) -> dict:
    """What one gate job checked out, ran and skipped, from its log."""
    lines = [_STAMP.sub("", _ANSI.sub("", line)) for line in text.splitlines()]
    checkout = merge = None
    for index, line in enumerate(lines):
        if checkout is None and line.endswith("git log -1 --format=%H") and index + 1 < len(lines):
            checkout = lines[index + 1].strip()
        found = re.match(r"HEAD is now at \w+ Merge ([0-9a-f]{40}) into ([0-9a-f]{40})$", line)
        if found and merge is None:
            merge = (found.group(1), found.group(2))
    step, skipped, count = None, [], None
    for line in lines:
        if line.startswith("==> "):
            step = line[4:].strip()
        elif line.startswith("SKIPPED:") and step:
            skipped.append(step)
        elif step == MEASURED_SUITE and re.match(r"\d+ passed\b.* in [\d.]+s", line):
            found = re.search(r"(\d+) skipped", line)
            count = int(found.group(1)) if found else 0
    return {
        "checkout": checkout,
        "merge": merge,
        "skippedSteps": skipped,
        "skippedCount": count,
        "whole": count is not None and "Repository verification passed." in lines
        and not any(line.startswith("scope: affected") for line in lines),
    }


def node_id(root: pathlib.Path, classname: str, name: str) -> str:
    """pytest's id of a JUnit test case: the longest dotted prefix that is a file, then classes."""
    parts = classname.split(".") if classname else name.split(".")
    for end in range(len(parts), 0, -1):
        path = pathlib.PurePosixPath(*parts[:end]).with_suffix(".py")
        if (root / path).is_file():
            tail = parts[end:] + ([name] if classname else [])
            return "::".join([str(path), *tail])
    raise Refused(UNKNOWN, f"skipped test {classname}.{name} names no file of this checkout")


def skipped_tests(reader: Reader, run_id: int, leg: str, since: str, count: int) -> list[tuple[str, str]]:
    """`(node id, reason)` of the tests the gate job skipped, from the JUnit report it kept."""
    if count == 0:
        return []
    wanted = f"junit-{leg}"
    kept = [a for a in reader.api(f"/actions/runs/{run_id}/artifacts?per_page=100", "artifacts")
            if a["name"] == wanted and not a["expired"] and _when(a["created_at"]) >= _when(since)]
    if not kept:
        raise Refused(UNKNOWN, f"{count} skipped test(s), unnamed: the run kept no {wanted} report")
    with tempfile.TemporaryDirectory() as folder:
        reader.gh("run", "download", str(run_id), "-n", wanted, "-D", folder)
        try:
            report = ElementTree.parse(pathlib.Path(folder, "junit.xml")).getroot()
        except (OSError, ElementTree.ParseError):
            raise Refused(UNKNOWN, f"the {wanted} report cannot be read") from None
    found = []
    for case in report.iter("testcase"):
        for mark in case.findall("skipped"):
            if mark.get("type") != "pytest.xfail":
                test = node_id(reader.root, case.get("classname", ""), case.get("name", ""))
                found.append((test, mark.get("message", "")))
    if len(found) != count:
        raise Refused(UNKNOWN, f"the log counts {count} skipped test(s), the report {len(found)}")
    return sorted(set(found))


def _when(stamp: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def judge(reader: Reader, candidate: dict, sha: str, proof: dict) -> None:
    """Fill `proof` from one green run, or raise why it does not prove the commit."""
    run_id, head = candidate["id"], candidate["head_sha"]
    jobs = reader.api(f"/actions/runs/{run_id}/jobs?per_page=100", "jobs")
    by_name = {job["name"]: job for job in jobs}
    workflow = reader.git("show", f"{sha}:{WORKFLOW}")
    if workflow is None:
        raise Refused(UNKNOWN, f"the commit holds no {WORKFLOW}")
    expected = expected_jobs(workflow)
    for name, conditional, _ in expected:
        job = by_name.get(shown(name))
        if job is None:
            raise Refused(NOT_PROVED, f"partial run: no job {name!r}")
        if not (job["conclusion"] == "success" or conditional and job["conclusion"] == "skipped"):
            raise Refused(NOT_PROVED, f"job {name!r} ended {job['conclusion']}")
    # The full gate is one leg of the matrix, the newest first; the others run the suite alone.
    legs = sorted((leg for leg in expected if leg[2]), reverse=True,
                  key=lambda leg: [int(n) for n in re.findall(r"\d+", leg[2])])
    for name, _, value in legs:
        read = parse_log(reader.log(by_name[shown(name)]["id"]))
        if read["whole"]:
            break
    else:
        raise Refused(NOT_PROVED, "no job of the run is a whole, measured gate that passed")
    note = "the head itself"
    if read["checkout"] != head:
        if not read["merge"] or read["merge"][0] != head:
            raise Refused(UNKNOWN, "the log does not say which commit the run checked out")
        base = read["merge"][1]
        if reader.git("cat-file", "-e", f"{base}^{{commit}}") is None:
            raise Refused(UNKNOWN, f"the base {base[:10]} of the merge is not in this clone")
        if not reader.is_ancestor(base, head):
            raise Refused(NOT_PROVED, f"the run judged a merge with {base[:10]}, which the head lacked")
        note = f"its merge with {base[:10]}, already in it"
    proof["judged"] = (
        f"the full gate of run {run_id} ({candidate['event']}, attempt {candidate['run_attempt']}, "
        f"{name}) on {head[:10]}, {note}")
    proof["skippedSteps"] = read["skippedSteps"]
    proof["skippedCount"] = read["skippedCount"]
    proof["skippedTests"] = skipped_tests(
        reader, run_id, value, by_name[shown(name)]["started_at"], read["skippedCount"])


def prove(reader: Reader, revision: str) -> dict:
    proof: dict = {"code": UNKNOWN, "commit": revision, "tree": None, "judged": None,
                   "skippedSteps": None, "skippedCount": None, "skippedTests": None, "reasons": []}
    try:
        sha = reader.git("rev-parse", "--verify", "--quiet", f"{revision}^{{commit}}")
        if not sha:
            raise Refused(UNKNOWN, f"git cannot resolve {revision!r}")
        proof["commit"], proof["tree"] = sha, reader.git("rev-parse", f"{sha}^{{tree}}")
        refuse_red(reader, f"/commits/{sha}/check-runs?per_page=100", "check_runs",
                   lambda checks: [c["name"] for c in checks
                                   if c["status"] == "completed" and c["conclusion"] not in GREEN],
                   "on the commit")
        repository = reader.api("")["full_name"]
        same = [r for r in runs_of(reader, proof["tree"])
                if r["path"].split("@")[0] == WORKFLOW
                and (r.get("head_repository") or {}).get("full_name") == repository]
        for r in same:
            if r["conclusion"] in RED:
                raise Refused(NOT_PROVED, f"run {r['id']} of the same tree ended {r['conclusion']}")
            cancelled = r["conclusion"] == "cancelled"
            if cancelled or r["status"] != "completed":
                how = "cancelled" if cancelled else "unfinished"
                # `filter=all`: a repeat must not hide the red attempt before it.
                refuse_red(reader, f"/actions/runs/{r['id']}/jobs?filter=all&per_page=100", "jobs",
                           lambda jobs: red_jobs(jobs, cancelled),
                           f"in {how} run {r['id']} of the same tree")
        green = sorted((r for r in same if r["conclusion"] == "success"),
                       key=lambda r: r["run_started_at"])
        if not green:
            raise Refused(NOT_PROVED, "no completed green run of the full gate on this tree")
        refusals: list[Refused] = []
        for candidate in green:
            attempt = dict(proof)
            try:
                judge(reader, candidate, sha, attempt)
            except Refused as refused:
                refusals.append(refused)
                # Keep the first run that judged the content, even when its skips cannot be read.
                if attempt["judged"] and not proof["judged"]:
                    proof.update(attempt)
                proof["reasons"].append(f"run {candidate['id']}: {refused}")
                continue
            proof.update(attempt, code=PROVED, reasons=[])
            return proof
        proof["code"] = max(r.code for r in refusals)
    except Refused as refused:
        proof["code"] = refused.code
        proof["reasons"].append(str(refused))
    except (KeyError, TypeError, ValueError) as exc:
        proof["code"] = UNKNOWN
        proof["reasons"].append(f"unexpected answer from the CI: {exc!r}")
    return proof


def render(proof: dict) -> str:
    lines = [f"commit: {proof['commit']} (tree {proof['tree'] or 'unknown'})",
             f"content: judged by {proof['judged']}" if proof["judged"] else "content: not judged"]
    if proof["skippedSteps"] is not None:
        lines.append(f"skipped steps: {', '.join(proof['skippedSteps']) or 'none'}")
    if proof["skippedTests"] is not None:
        lines.append(f"skipped tests: {len(proof['skippedTests'])}")
        lines.extend(f"  {test} — {reason}" for test, reason in proof["skippedTests"])
    elif proof["skippedCount"] is not None:
        lines.append(f"skipped tests: {proof['skippedCount']}, unnamed")
    lines.extend(f"reason: {reason}" for reason in proof["reasons"])
    verdict = {PROVED: "proved — run the surface-load checks and what the run skipped",
               NOT_PROVED: "not proved — run the whole local gate",
               UNKNOWN: "could not tell — run the whole local gate"}[proof["code"]]
    lines.append(f"verdict: {verdict}")
    return "\n".join(lines)


def main(argv: list[str] | None = None, gh=None) -> int:
    parser = argparse.ArgumentParser(prog="ci_proof", description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", default=".", type=pathlib.Path)
    parser.add_argument("--commit", default="HEAD")
    parser.add_argument("--write", type=pathlib.Path)
    args = parser.parse_args(argv)
    proof = prove(Reader(args.root.resolve(), gh), args.commit)
    print(render(proof))
    if args.write and proof["code"] == PROVED:
        for name, rows in (("skipped-steps", proof["skippedSteps"]),
                           ("skipped-tests", [test for test, _ in proof["skippedTests"]])):
            (args.write / name).write_text("".join(f"{row}\n" for row in rows), encoding="utf-8")
    return proof["code"]


if __name__ == "__main__":
    sys.exit(main())
