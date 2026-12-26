"""A stand-in for the `gh` command: one GitHub repository whose state is a JSON file.

`run(state, argv, stdin)` answers one `gh` call in process, in the wire shapes the backend reads:
one array per page under `--slurp`, bodies with CRLF line endings, labels in alphabetical order, a
pull request listed beside the issues. A write is applied, so a run that made one leaves another
state, and every call is named in the state's `log`: `WRITES` are the ones that change something. `spoil` makes
an answer lose something with exit 0, as in `_fake_az`.

Not named `test*.py`, therefore never collected as a test.
"""
import json
import re

from _fake_az import dump, load, spoil_of, spoiled

REPO = "org/repo"
STAMP = "2026-12-01T00:00:00Z"
WRITES = {"create", "update", "comment", "comment-update", "comment-delete", "other-write"}


def new_state():
    return {"issues": {}, "comments": {}, "next": 101, "log": []}


def add_issue(state, number, title, body, *, closed=False, labels=(), assignee=None, comments=(),
              pull_request=False):
    """Put one issue in the state, as GitHub would give it back."""
    issue = {"number": number, "title": title, "body": body and body.replace("\n", "\r\n"),
             "state": "closed" if closed else "open", "updated_at": STAMP,
             "closed_at": STAMP if closed else None,
             "html_url": f"https://github.com/{REPO}/issues/{number}",
             "labels": [{"name": name} for name in sorted(labels)],
             "assignee": {"login": assignee} if assignee else None,
             "assignees": [{"login": assignee}] if assignee else []}
    if pull_request:
        issue["pull_request"] = {"url": f"https://api.github.com/repos/{REPO}/pulls/{number}"}
    state["issues"][str(number)] = issue
    state["comments"][str(number)] = [
        {"id": number * 1000 + at, "body": text.replace("\n", "\r\n")}
        for at, text in enumerate(comments)]


def _pages(rows):
    return [rows[at:at + 100] for at in range(0, len(rows), 100)] or [[]]


def _open_issues(state):
    return sum(i["state"] == "open" and "pull_request" not in i for i in state["issues"].values())


def _write(state, method, path, payload):
    """`(kind, answer)` of a call that changes the repository."""
    issue = re.fullmatch(rf"repos/{REPO}/issues/(\d+)", path)
    if method == "POST" and path == f"repos/{REPO}/issues":
        number = state["next"]
        state["next"] += 1
        add_issue(state, number, payload.get("title", ""), payload.get("body", ""),
                  labels=payload.get("labels", ()))
        return "create", state["issues"][str(number)]
    if method == "PATCH" and issue:
        held = state["issues"][issue.group(1)]
        held.update({k: v for k, v in payload.items() if k in ("title", "body", "state")})
        if "labels" in payload:
            held["labels"] = [{"name": name} for name in sorted(payload["labels"])]
        return "update", held
    state.setdefault("unknown", []).append([method, path])
    return "other-write", {}


def _api(state, argv, stdin):
    method = argv[argv.index("-X") + 1] if "-X" in argv else "GET"
    path = next(a for a in argv[1:] if a.startswith("repos/"))
    if method != "GET":
        return _write(state, method, path, json.loads(stdin or "{}"))
    path, _, _query = path.partition("?")
    if path == f"repos/{REPO}/issues":
        rows = sorted(state["issues"].values(), key=lambda i: -i["number"])
        return "list", _pages(rows)
    found = re.fullmatch(rf"repos/{REPO}/issues/(\d+)(/comments)?", path)
    if found and found.group(1) in state["issues"]:
        if found.group(2):
            return "comments", _pages(state["comments"][found.group(1)])
        return "read", state["issues"][found.group(1)]
    return "read", None


def run(path, argv, stdin=""):
    """`(exit code, stdout, stderr)` of one `gh` call over the state at `path`."""
    state = load(path)
    if argv[:2] == ["repo", "view"]:
        kind, answer = "view", {"nameWithOwner": REPO, "url": f"https://github.com/{REPO}",
                                "issues": {"totalCount": _open_issues(state)}}
    elif argv[:2] == ["issue", "list"]:
        if "--search" in argv or argv[argv.index("--state") + 1] != "all":
            raise AssertionError(f"unexpected gh issue list: {argv}")
        # GraphQL: no pull request, states in capitals, a text that is never null.
        names = argv[argv.index("--json") + 1].split(",")
        kind, answer = "index", [
            {k: v for k, v in {"number": i["number"], "state": i["state"].upper(),
                               "body": i["body"] or ""}.items() if k in names}
            for i in state["issues"].values() if "pull_request" not in i]
    elif argv[:1] == ["api"]:
        kind, answer = _api(state, argv, stdin)
    else:
        raise AssertionError(f"unexpected gh call: {argv}")
    fault = (state.get("faults") or {}).get(kind)
    state["log"].append(kind)
    dump(path, state)
    if fault:
        return 1, "", fault
    how = spoil_of(state, kind)
    if "raw" in how:
        return 0, how["raw"], ""
    if how and kind in ("list", "comments"):
        answer = [spoiled(page, how, "number" if kind == "list" else "id") for page in answer]
    elif how:
        answer = spoiled(answer, how, "number")
    if answer is None:
        return 1, json.dumps({"message": "Not Found"}), "gh: Not Found (HTTP 404)"
    return 0, json.dumps(answer), ""
