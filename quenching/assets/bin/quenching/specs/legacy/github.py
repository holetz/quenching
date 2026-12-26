"""The old GitHub Issues store, read only: what `cq specs migrate --to git` reads and
`cq specs tracker-store` looks at. Nothing here writes: `GitHubReader` has no write method.

The transport (`_gh_run`, its refusals and the repository cache) stays in `backends/github.py`,
which the card uses too, and is reached through that module."""
from __future__ import annotations

import datetime
import json
import time

from quenching.common.output import say as print, shell_line, stderr
from quenching.specs.backends import github as gh_mod
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.legacy.hybrid import (MARKER_REMEDY, SPEC_LABEL, filled, hybrid_join, hybrid_part_total,
                                           hybrid_title_join, hybrid_unwrap, hybrid_unwrap_part,
                                           marker_displaced, unreadable_fields)
from quenching.specs.parse import PHASES, declared_tags, derive_info


GH_LEAN_LIMIT = 1000


# The version the shapes below were measured against. It travels INSIDE the refusal message
# because the discriminant is a property of `gh`'s own `--paginate --slurp`, not of the API:
# a human reading the refusal on a future `gh` needs to know which version was asserted.
GH_MEASURED_VERSION = "gh 2.97.0 (2026-07-31)"


GH_EMPTY_LISTING_REMEDY = (
    "re-run the command — this is a transport fault, not a state; if it repeats, run "
    "`gh api --paginate --slurp \"repos/<owner>/<name>/issues?state=all&per_page=100\"` by "
    "hand and compare what it prints against the shapes above"
)


def empty_listing_refusal(action: str, pages, open_issues: int | None = None) -> dict | None:
    """The exit-2 refusal for a paginated listing that did not come back, or `None` when the
    payload has the shape a listing legitimately has or the available issue count cannot prove
    that the empty result is truncated.

    A BLANK RESULT IS A REFUSAL ONLY WHEN THE COUNT PROVES IT IS SUSPICIOUS. Measured on this
    repository:

    - `None` — `gh` exited 0 and printed nothing, which `_api`'s `json.loads(out or "null")`
      turns into a valid `null`. It is a response that never arrived, but without a positive
      issue count it cannot be distinguished from a repository with no specs yet.
    - `[]` — zero pages. A front that genuinely holds nothing answers `[[]]`, ONE page that
      is empty; zero pages is suspicious only when the repository has open issues.
    - `[[]]` — one empty page: a genuinely empty front, which passes. Suspicion about THAT
      state is a refusal only when the count is positive; a missing or zero count leaves the
      result as an honest empty front.

    THE CALLER ASKS, AND NEVER `_api`. `_api` is shared with the writes, and one of those is
    a DELETE whose legitimate GitHub answer is 204 No Content — `gh` prints nothing there and
    `null` is the RIGHT answer. Only the caller knows which shape it asked for. It is the
    same line `az_refusal` already draws for its own transport, and this is the sibling the
    `gh` side was missing. The caller supplies the count because only the resolved repository
    knows whether an empty result is contradicted by open issues."""
    if isinstance(pages, list) and any(page for page in pages):
        return None
    if open_issues is None or open_issues <= 0:
        return None
    observed = "no output at all (`gh` exited 0 and printed nothing)" if pages is None \
        else f"`{json.dumps(pages)}`"
    return {
        "code": "sp-gh-empty-listing", "exit": 2, "action": action, "observed": observed,
        "openIssues": open_issues,
        "message": f"`gh api` exited 0 while {action} but returned {observed} — a front that "
                   f"legitimately holds nothing answers with ONE empty page (`[[]]`), never "
                   f"with zero pages, so this response was cut short and is not an empty "
                   f"front (measured on {GH_MEASURED_VERSION}); nothing was read",
        "remedy": GH_EMPTY_LISTING_REMEDY,
    }


def _closed_recently(issue: dict, now: float) -> bool:
    """A closed non-PR issue whose `closed_at` lies within `GH_CACHE_TTL_S` of `now`."""
    if issue.get("state") != "closed":
        return False
    stamp = issue.get("closed_at")
    if not isinstance(stamp, str):
        return False
    try:
        closed = datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return False
    return 0 <= now - closed <= gh_mod.GH_CACHE_TTL_S


def short_listing_refusal(action: str, pages, open_issues: int | None,
                          now: float | None = None) -> dict | None:
    """The exit-2 refusal for a full listing that holds FEWER open issues than the repository
    reports open — proof of truncation, where zero specs is only suspicion.

    The REST listing returns every issue, PRs included; `open_issues` (`issues.totalCount`)
    counts open issues only and excludes PRs. Open non-PR issues seen below that count means
    pages went missing. The count is cached up to `GH_CACHE_TTL_S`, so a concurrent close can
    make the listing legitimately shorter; the caller drops the cached count on refusal and
    the remedy is one re-run."""
    if open_issues is None or open_issues <= 0 or not isinstance(pages, list):
        return None
    seen = sum(1 for page in pages for issue in (page or [])
               if isinstance(issue, dict) and "pull_request" not in issue
               and issue.get("state") == "open")
    if seen >= open_issues:
        return None
    # The counter lags a close by minutes while the REST listing already shows the issue
    # closed: issues closed within the cache window explain that much of the shortfall.
    now = time.time() if now is None else now
    recent = sum(1 for page in pages for issue in (page or [])
                 if isinstance(issue, dict) and "pull_request" not in issue
                 and _closed_recently(issue, now))
    if seen + recent >= open_issues:
        return None
    return {
        "code": "sp-gh-short-listing", "exit": 2, "action": action, "observed": seen,
        "openIssues": open_issues,
        "message": f"`gh api` exited 0 while {action} but listed {seen} open issue(s) where "
                   f"the repository reports {open_issues}; the listing was cut short, so "
                   f"nothing was derived from it",
        "remedy": GH_EMPTY_LISTING_REMEDY,
    }


def lean_limit_refusal(action: str, observed: int, attempts: int = 1) -> dict:
    """Refuse a lean result that reached `gh issue list`'s hard return ceiling."""
    return {
        "code": "sp-gh-lean-truncated", "exit": 2, "action": action,
        "limit": GH_LEAN_LIMIT, "observed": observed, "attempts": attempts,
        "message": f"`gh issue list` returned the limit of {GH_LEAN_LIMIT} rows while "
                   f"{action}; the lean index may be truncated, so no complete listing "
                   "can be derived — paginate below the limit or use the full listing",
    }


GH_LISTING_SUSPECT_REMEDY = (
    "re-run the command — a listing that comes back the same way twice is the front's real "
    "state, and one that does not was a transport fault"
)


def listing_is_suspect(rows: int, open_issues: int | None) -> bool:
    """Zero specs read out of a repository that does have issues open — SUSPICION, never
    proof, which is why nothing built on this predicate ever refuses.

    A repository that adopted this backend over an existing issue tracker and has not
    created its first spec yet IS this state, exactly, and is legitimate. Narrowing the
    trigger cannot separate the two, because they are the same observation; what separates
    them is the wording saying the number out loud and letting a human recognise which one
    they are in. `None` — the count could not be learned, because the name came from the git
    remote — corroborates nothing and is never read as zero."""
    return rows == 0 and open_issues is not None and open_issues > 0


def listing_suspect_message(repo: str, open_issues: int) -> str:
    """The ONE wording of that suspicion, written here beside the predicate: the `stderr`
    line at the moment of the read cites it, and so does `doctor`'s own finding. A second
    call site that composed its own sentence would drift from this one the day either was
    edited alone."""
    return (f"{repo} has {open_issues} open issue(s) and not one of them carries a spec "
            f"marker, so the specs front reads as empty — if no spec has been created here "
            f"yet, this is exactly that state and it is expected; if specs do exist, this "
            f"listing did not come back whole and nothing derived from it can be trusted")


# Keyed by repository and not by a bare flag: one process can legitimately open this backend
# more than once (`doctor` opens its own), and the second one may be a different repository
# with its own answer to give.
_LISTING_SUSPECT_ANNOUNCED: set[str] = set()


def announce_listing_suspect(repo: str, open_issues: int | None) -> None:
    """One line on stderr, once per process, at the read that could have lost something.

    THE READ AND NOT THE WRITE, which is where `announce_unproved`'s own gloss puts the
    line — and the exception is stated rather than assumed. That gloss reasons that "a read
    of an unproven backend loses nothing — it returns wrong data or a refusal, and both are
    visible immediately". Here the wrong data is PRECISELY what is not visible: an empty
    front reads as a fact. The rule underneath is unchanged — the line lands where the loss
    would happen — and here that is the read.

    stderr and never stdout: every caller branches on the `--json` payload, and a warning
    printed into it would break the parse it exists to inform."""
    if repo in _LISTING_SUSPECT_ANNOUNCED:
        return
    _LISTING_SUSPECT_ANNOUNCED.add(repo)
    if open_issues is None:
        # The lean index is a SEARCH, which is eventually consistent, and the open-issue count
        # could not be learned (the name came from the git remote): nothing corroborates the
        # emptiness either way, so the line says exactly that and never claims a fault.
        message = (f"{repo}: the lean listing came back with no specs, and it reads GitHub's "
                   f"search index, which is eventually consistent; the open-issue count is "
                   f"unknown, so this empty front is unproven")
    else:
        message = listing_suspect_message(repo, open_issues)
    print(f"warning: {message}; {GH_LISTING_SUSPECT_REMEDY}", file=stderr())


#: Above any repository's issues: `gh` pages by itself and stops at the last one.
GH_EVERY_ISSUE = 1_000_000


def _person(value) -> bool:
    return isinstance(value, dict) and filled(value.get("login"))


#: The fields of an issue as GitHub's REST description gives them (schema `issue`): `body` and
#: `assignees` are not in its `required` list, `body` and `assignee` may be null, a label is an
#: object or its bare name. `assignee` is the older form of `assignees`, and one of the two is enough.
GH_FORMS = {
    "title": (False, filled),
    "state": (False, lambda value: isinstance(value, str) and value in ("open", "closed")),
    "body": (True, lambda value: value is None or isinstance(value, str)),
    "labels": (False, lambda value: isinstance(value, list) and all(
        filled(label.get("name") if isinstance(label, dict) else label) for label in value)),
    "assignees": (True, lambda value: isinstance(value, list) and all(map(_person, value))),
    "assignee": (True, lambda value: value is None or _person(value)),
}


def _unreadable(issue: dict) -> list[str]:
    """The fields of one issue that cannot be read. The two forms of the assignee also have to be
    there in one form at least, and must not contradict each other."""
    wrong = unreadable_fields(issue, GH_FORMS)
    if not wrong and not issue.get("assignees") and (
            issue.get("assignee") or not {"assignee", "assignees"} & set(issue)):
        wrong.append("assignees")
    return wrong


def _unread(message: str, **extra) -> BackendRefusal:
    return BackendRefusal({"code": "sp-gh-item-unreadable", "exit": 2, **extra,
                           "message": message + "; nothing was read and nothing was written"})


def _nothing_listed(action: str, said: str) -> BackendRefusal:
    return BackendRefusal({
        "code": "sp-gh-empty-listing", "exit": 2, "action": action,
        "message": f"`gh` exited 0 while {action} but returned {said}, which no complete answer "
                   "is; nothing was read and nothing was written",
        "remedy": GH_EMPTY_LISTING_REMEDY})


def _numbers(found) -> str:
    return ", ".join(f"#{n}" for n in sorted(found))


def _entry_number(issue, where: str) -> int:
    number = issue.get("number") if isinstance(issue, dict) else None
    if not isinstance(number, int) or isinstance(number, bool) or number <= 0:
        raise _unread(f"an entry of {where} is not an issue with a number")
    return number


class GitHubReader:
    """Specs held as GitHub issues, read through `gh`: one issue is one spec, its body the whole
    document, open is `plans` and closed is `archive`.

    The listing is fetched once and kept for the life of the object; it carries every body, so
    `read_spec` costs nothing beyond it for a spec that fits in one.

    It reads the whole store or refuses (`_proved`): what calls it moves the specs elsewhere or says
    there are none, and a spec that was not read would be left behind in silence."""

    name = "github"
    #: What GitHub's answers cannot prove, for whoever moves the specs to say.
    unchecked = (
        "a closed spec that both listings of GitHub leave out, because the open count covers open "
        "issues only",
        "a spec whose text a person emptied, or put whole in a code block, and that has no `spec:` "
        "label, which reads as an ordinary issue")
    #: Off in the write class, whose verbs keep the reading they always had.
    _whole = True

    def __init__(self, repo: str, cwd: str, open_issues: int | None = None) -> None:
        self.repo = repo
        self.cwd = cwd
        # How many issues the repository has open, learned for free by the same
        # `gh repo view --json` that resolved the name — `None` when the name came from the
        # git remote instead, which answers no such thing. It is never a second call: a
        # corroboration that cost a round trip would be paid on every command to say
        # something only the empty listing ever needs.
        self.open_issues = open_issues
        # descriptor, issue number, first chunk, how many parts the marker declares,
        # issue title, and the issue's own labels as of this listing — what the label
        # reconciliation of a write diffs against, so it costs no call of its own
        self._rows: list[tuple[dict, int, str, int, str, dict, list[str], str | None]] | None = None
        # Set when a short listing was refused: a long-lived process reopens the backend.
        self._forget_on_reset = False

    # -- transport ---------------------------------------------------------- #
    def _api(self, action: str, *argv: str, stdin: str | None = None):
        """One `gh api` call, parsed. Raises `BackendRefusal` for every way it can fail."""
        code, out, err, attempts = gh_mod._gh_result(
            gh_mod._gh_run(self.cwd, "api", *argv, stdin=stdin))
        if code != 0:
            raise BackendRefusal(gh_mod.gh_refusal(action, code, out, err, attempts))
        try:
            return json.loads(out or "null")
        except json.JSONDecodeError as e:
            # Not an API error — gh exited 0 and handed back something unparseable. Named
            # separately so it can never be read as "GitHub said no".
            raise BackendRefusal({
                "code": "sp-gh-bad-response", "exit": 2, "action": action,
                "attempts": attempts,
                "message": f"`gh api` exited 0 while {action} but its output is not JSON: {e}",
            }) from e

    # -- the listing, fetched once ------------------------------------------- #
    def _load(self) -> list[tuple[dict, int, str, int, str, dict, list[str], str | None]]:
        if self._rows is not None:
            return self._rows
        # `--slurp` because `--paginate` alone concatenates one JSON array per page, which
        # is not a JSON document. state=all: `archive` is the closed half of the tracker,
        # so a default (open-only) listing would report every archived spec as missing.
        action = "listing the repository's issues"
        # Read now and before the listing: an issue opened later only makes the listing longer.
        counted = self._counted_open() if self._whole else 0
        pages = self._api(action, "--paginate", "--slurp",
                          f"repos/{self.repo}/issues?state=all&per_page=100")
        # THE SHAPE IS ASSERTED HERE and nowhere else: this is the one caller that knows it
        # asked for a list of pages, and the whole front is derived from what it returns —
        # a listing that silently comes back empty reports every spec in the repository as
        # missing, with `ok: true` and exit 0.
        if self._whole:
            self._proved(action, pages, counted)
        refusal = None if self._whole else empty_listing_refusal(action, pages, self.open_issues)
        if refusal:
            raise BackendRefusal(refusal)
        short = None if self._whole else short_listing_refusal(action, pages, self.open_issues)
        if short:
            # The count may be the stale half (an issue closed since it was read): read it
            # again ONCE and refuse only if the listing is still below the new number.
            fresh = self._reread_open_issues()
            if fresh is not None and fresh != self.open_issues:
                self.open_issues = fresh
                gh_mod.github_cache_write(
                    gh_mod.normalize_github_remote(gh_mod._git(self.cwd, "remote", "get-url", "origin").strip()),
                    self.repo, fresh)
                short = short_listing_refusal(action, pages, fresh)
        if short:
            # Still short: drop the cached count on disk and mark this backend so a long-lived
            # server reopens it (fresh count) on the retry the remedy recommends.
            gh_mod.github_cache_forget(gh_mod._git(self.cwd, "remote", "get-url", "origin").strip())
            self._forget_on_reset = True
            raise BackendRefusal(short)
        rows: list[tuple[dict, int, str, int, str, dict, list[str], str | None]] = []
        for page in pages:
            for issue in (page or []):
                if not isinstance(issue, dict) or "pull_request" in issue:
                    # GitHub models a pull request AS an issue, so `/issues` answers with
                    # both. A PR can never be a spec, and one that happened to carry the
                    # marker would otherwise be listed and then written over.
                    continue
                head, parts = hybrid_unwrap(issue.get("body") or "")
                if not parts:
                    # The marker, not its optional legacy payload, distinguishes specs from
                    # ordinary issues.
                    continue
                phase = "archive" if issue.get("state") == "closed" else "plans"
                number = int(issue.get("number") or 0)
                rows.append(({
                    "id": number, "phase": phase, "folder": phase, "legacy": False,
                    "path": issue.get("html_url")
                            or f"https://github.com/{self.repo}/issues/{number}",
                }, number, head, parts, str(issue.get("title") or ""), self._native_fields(issue),
                    self._issue_labels(issue), issue.get("updated_at")))
        if not self._whole and listing_is_suspect(len(rows), self.open_issues):
            announce_listing_suspect(self.repo, self.open_issues)
        self._rows = rows
        return rows

    def _proved(self, action: str, pages, counted: int) -> None:
        """Refuse a listing that is not the whole repository, or a row whose text cannot be told.

        The second answer is `gh issue list`, another API (GraphQL), which names every issue with
        its state, closed ones included. A null or blank text is an ordinary issue's only when that
        answer says it is blank too and no `spec:` label says a spec was there. An open one that
        both leave out makes them shorter than `counted`, the repository's own open count."""
        if pages is None or pages == []:
            raise _nothing_listed(action, "nothing" if pages is None else "zero pages")
        if not isinstance(pages, list) or not all(isinstance(page, list) for page in pages):
            raise _unread(f"`gh` answered something that is not a list of pages while {action}")
        issues = [(_entry_number(issue, "a page of the issue listing"), issue)
                  for page in pages for issue in page
                  if not (isinstance(issue, dict) and "pull_request" in issue)]
        blank = {}
        for number, issue in issues:
            wrong, body = _unreadable(issue), issue.get("body")
            if "body" not in wrong and not filled(body):
                blank[number] = issue
            # An ordinary issue is not read any further than its text and state, and never moves.
            if {"body", "state"} & set(wrong) or wrong and (number in blank or hybrid_unwrap(body)[1]):
                raise _unread(f"the listing brought issue #{number} with no readable "
                              f"{', '.join(wrong)}", issue=number)
        seen = [(number, issue.get("state")) for number, issue in issues]
        said = self._every_issue(bool(blank))
        differ = {n for n, _ in set(seen) ^ {(n, state) for n, (state, _) in said.items()}}
        if len(seen) != len(said):          # one listed twice has the right set and not the count
            numbers = [n for n, _ in seen]
            differ |= {n for n in numbers if numbers.count(n) > 1}
        if differ:
            raise BackendRefusal({
                "code": "sp-gh-listing-mismatch", "exit": 2, "issues": sorted(differ),
                "message": f"two listings of {self.repo} disagree about {_numbers(differ)}: one was "
                           "cut short, or an issue changed meanwhile; nothing was read and nothing "
                           "was written",
                "remedy": "run it again; if it disagrees again, look at the issues named"})
        listed = sum(state == "open" for _, state in seen)
        if listed < counted:
            raise BackendRefusal({
                "code": "sp-gh-short-listing", "exit": 2, "action": action, "observed": listed,
                "openIssues": counted,
                "message": f"{self.repo} says it has {counted} open issue(s) and both listings "
                           f"brought {listed}: they were cut short, or an issue was closed just now "
                           "and the count does not have it yet, so run it again in a few minutes; "
                           "nothing was read and nothing was written"})
        displaced = {number for number, issue in issues
                     if marker_displaced(issue.get("body"), self._by_tool(issue))}
        if displaced:
            raise _unread(f"{_numbers(displaced)}: the text holds the hidden marker of a spec, and "
                          f"not at its start; {MARKER_REMEDY}", issues=sorted(displaced))
        for number, issue in blank.items():
            if said[number][1].strip() or self._by_tool(issue):
                raise _unread(f"issue #{number} holds a spec, and its text came back empty",
                              issue=number)

    def _by_tool(self, issue: dict) -> bool:
        """Whether the issue has a label only the tool writes, on a spec or a card."""
        return any(name.startswith(SPEC_LABEL) for name in self._issue_labels(issue))

    def _counted_open(self) -> int:
        """How many issues the repository says it has open, or the refusal when it does not say.
        GitHub counts issues there and no pull request, as the listing does once those are out."""
        count = self._reread_open_issues()
        if count is None or count < 0:
            raise BackendRefusal({
                "code": "sp-gh-count-unread", "exit": 2,
                "message": f"`gh repo view` did not say how many issues {self.repo} has open, so "
                           "nobody can say that a listing of them is whole; nothing was read and "
                           "nothing was written",
                "remedy": "run `" + shell_line(["gh", "repo", "view", self.repo, "--json", "issues"])
                          + "` by hand, repair what it says and run this again"})
        return count

    def _every_issue(self, with_text: bool) -> dict[int, tuple[str, str]]:
        """`{number: (state, text)}` of every issue, open and closed, from the second API; the text
        is asked for only when some row needs it."""
        action = "listing every issue a second time"
        code, out, err, attempts = gh_mod._gh_result(gh_mod._gh_run(
            self.cwd, "issue", "list", "--repo", self.repo, "--state", "all", "--json",
            "number,state" + (",body" if with_text else ""), "--limit", str(GH_EVERY_ISSUE)))
        if code != 0:
            raise BackendRefusal(gh_mod.gh_refusal(action, code, out, err, attempts))
        try:
            rows = json.loads(out or "null")
        except json.JSONDecodeError as e:
            raise _unread(f"`gh` exited 0 while {action} but its output is not JSON: {e}") from e
        if rows is None:
            raise _nothing_listed(action, "nothing")
        if not isinstance(rows, list):
            raise _unread(f"`gh` answered something that is not a list while {action}")
        found = {}
        for row in rows:
            number = _entry_number(row, "the second issue listing")
            text = row.get("body") if with_text else ""
            if not isinstance(row.get("state"), str) or not isinstance(text, str):
                raise _unread(f"the second listing brought issue #{number} with no readable state "
                              "or text", issue=number)
            found[number] = row["state"].lower(), text
        return found

    def _invalidate(self) -> None:
        self._rows = None

    def _reread_open_issues(self) -> int | None:
        """The repository's open-issue count read afresh, or `None` when `gh` cannot say."""
        code, out, _err, _attempts = gh_mod._gh_result(
            gh_mod._gh_run(self.cwd, "repo", "view", self.repo, "--json", "issues"))
        if code != 0 or not out.strip():
            return None
        try:
            parsed = json.loads(out)
        except json.JSONDecodeError:
            return None
        issues = parsed.get("issues") if isinstance(parsed, dict) else None
        count = issues.get("totalCount") if isinstance(issues, dict) else None
        return count if isinstance(count, int) and not isinstance(count, bool) else None

    def _issue_labels(self, issue: dict) -> list[str]:
        """Every label name on `issue`, RAW — the `spec:` rendering included. Only the write
        path wants them this way; readers want `declared_tags` over the result."""
        names = [lbl.get("name") if isinstance(lbl, dict) else lbl
                 for lbl in (issue.get("labels") or [])]
        return [str(name) for name in names if name]

    def _lean_rows(self) -> list[dict]:
        """The provider's cheap spec index: title, state and the visible `spec:` labels.

        `gh issue list` searches the body marker server-side, so the document body never
        crosses the wire. It is intentionally separate from `_load`: a caller asking for the
        complete front still needs the canonical document and its native fields."""
        action = "listing specs through GitHub's lean index"
        code, out, err, attempts = gh_mod._gh_result(gh_mod._gh_run(
            self.cwd, "issue", "list", "--repo", self.repo, "--state", "all", "--search",
            '"quenching-spec" in:body', "--json", "number,title,state,labels", "--limit",
            str(GH_LEAN_LIMIT)))
        if code != 0:
            raise BackendRefusal(gh_mod.gh_refusal(action, code, out, err, attempts))
        try:
            issues = json.loads(out or "null")
        except json.JSONDecodeError as e:
            raise BackendRefusal({
                "code": "sp-gh-bad-response", "exit": 2, "action": action,
                "attempts": attempts,
                "message": f"`gh` exited 0 while {action} but its output is not JSON: {e}",
            }) from e
        if not isinstance(issues, list):
            raise BackendRefusal({
                "code": "sp-gh-bad-response", "exit": 2, "action": action,
                "attempts": attempts,
                "message": f"`gh` returned {type(issues).__name__}, not a list, for {action}",
            })
        refusal = empty_listing_refusal(action, issues, self.open_issues)
        if refusal:
            raise BackendRefusal(refusal)
        if len(issues) >= GH_LEAN_LIMIT:
            raise BackendRefusal(lean_limit_refusal(action, len(issues), attempts))
        rows: list[dict] = []
        for issue in issues:
            if not isinstance(issue, dict):
                continue
            number = int(issue.get("number") or 0)
            if not number:
                continue
            state = str(issue.get("state") or "open").strip().lower()
            phase = "archive" if state == "closed" else "plans"
            rows.append({
                "id": number, "title": str(issue.get("title") or ""), "state": state,
                "records": [label for label in self._issue_labels(issue)
                            if label.startswith("spec:")],
                "phase": phase, "folder": phase, "legacy": False,
                "path": f"https://github.com/{self.repo}/issues/{number}",
                # The rows come from a search index, not the issues REST resource: a write
                # made moments ago may not be visible yet.
                "consistency": "eventual",
            })
        if not rows and self.open_issues != 0:
            # NEVER an empty front as a quiet success. With a positive count it is the known
            # suspect state; with an unknown count it is merely unproven; both say so.
            announce_listing_suspect(self.repo, self.open_issues)
        return rows

    def _native_fields(self, issue: dict) -> dict:
        """`tags`/`assignee`, reassembled from `labels`/`assignees` — the READ half of
        `## Design` §Stored is not projected. GitHub allows several assignees; the
        canonical field is singular, so only the first is reflected — the same restriction
        the schema already puts on every backend. `start`/`target` have no honest native
        counterpart here (no scheduling fields on an issue) and stay in the document,
        exactly as `date:` already does.

        EVERY `spec:` LABEL IS EXCLUDED. That surface carries two mechanisms — this storage
        and the rendering of derived state `derive_labels` computes — and the reserved prefix
        is what keeps them from reading each other's writes as the spec's own declared
        content. Reassembling one would make the very next write reaffirm a rendered label as
        a tag the document claims."""
        out: dict = {}
        labels = declared_tags(self._issue_labels(issue))
        if labels:
            out["tags"] = labels
        assignees = [a.get("login") for a in (issue.get("assignees") or [issue.get("assignee")])
                    if isinstance(a, dict) and a.get("login")]
        if assignees:
            out["assignee"] = assignees[0]
        return out

    # -- the five primitives -------------------------------------------------- #
    def list_specs(self, phase: str | None = None, lean: bool = False) -> list[dict]:
        if lean:
            rows = [row for row in self._lean_rows()
                    if phase is None or row["phase"] == phase]
            return sorted(rows, key=lambda r: (PHASES.index(r["phase"]), r["id"]))
        rows = [dict(d) for d, _, _, _, _, _, _, _ in self._load()
                if phase is None or d["phase"] == phase]
        return sorted(rows, key=lambda r: (PHASES.index(r["phase"]), r["id"]))

    def read_spec(self, spec_id: str | int) -> tuple[dict | None, dict]:
        """One spec, by the number GitHub allocated.

        TWO PATHS TO THE SAME `info`, and which one runs is decided by what the process
        already paid for, never by the caller:

        - **The cache is cold** — the normal case, and what the native ID is FOR. One
          `GET /issues/<n>` fetches the single item: measured 0.4 s / 7.7 KB against a
          repository of 157 specs, where finding the same document by a slug buried in every
          body cost 3.8 s and 5.25 MB.
        - **The cache is warm** — `list_specs` already paginated the tracker, so every
          document is in hand. Going back to the wire for one of them is a request that
          buys nothing: `cq specs list --json` reads all 157 and, measured before this
          branch, that turned 4.8 s into 78 s of single-item GETs.

        Neither path derives anything of its own — both hand the same canonical document to
        `derive_info`, which is what `spec-backend.md` §The interface is the document
        requires. A row from a listing this process just made and a row fetched now are the
        same fact; nothing here re-reads the wire to confirm it."""
        try:
            number = int(spec_id)
        except (TypeError, ValueError):
            return None, {"code": "sp-unknown-id", "exit": 1, "id": spec_id,
                          "message": f"no spec with id '{spec_id}'"}
        if self._rows is not None:
            row = next((r for r in self._rows if r[1] == number), None)
            if row is None:
                return None, {"code": "sp-unknown-id", "exit": 1, "id": spec_id,
                              "message": f"no spec with id '{spec_id}'"}
            descriptor, _, head, parts, title, native_fields, labels, updated_at = row
            return self._assemble(dict(descriptor), number, head, parts, title,
                                  native_fields, labels, updated_at), {}
        issue = self._api(f"reading issue #{number}", f"repos/{self.repo}/issues/{number}")
        head, parts = hybrid_unwrap((issue or {}).get("body") or "")
        if not parts:
            return None, {"code": "sp-unknown-id", "exit": 1, "id": spec_id,
                          "message": f"no spec with id '{spec_id}'"}
        phase = "archive" if issue.get("state") == "closed" else "plans"
        spec = {
            "id": number, "phase": phase, "folder": phase, "legacy": False,
            "path": issue.get("html_url")
                    or f"https://github.com/{self.repo}/issues/{number}",
        }
        return self._assemble(spec, number, head, parts, str(issue.get("title") or ""),
                              self._native_fields(issue), self._issue_labels(issue),
                              issue.get("updated_at")), {}

    def _assemble(self, spec: dict, number: int, head: str, parts: int, native_title: str,
                  native_fields: dict, labels: list[str], updated_at: str | None = None) -> dict:
        """The one derivation both read paths go through, so neither can drift from the
        other about what a spec's `info` holds."""
        full_text = head if parts <= 1 else self._joined(number, head, parts)
        info = derive_info(spec, hybrid_title_join(full_text, native_title))
        info["frontmatter"].update(native_fields)
        info["_github_parts"] = parts
        info["_github_labels"] = labels
        if updated_at:
            info["_github_updated_at"] = updated_at
        return info

    # -- the continuation comments a spilled document uses --------------------- #
    def _comments(self, number: int) -> list[dict]:
        action = f"listing comments on #{number}"
        pages = self._api(action, "--paginate", "--slurp",
                          f"repos/{self.repo}/issues/{number}/comments?per_page=100")
        if self._whole:
            if pages is None or pages == []:
                raise _nothing_listed(action, "nothing" if pages is None else "zero pages")
            if not isinstance(pages, list) or not all(
                    isinstance(page, list) and all(isinstance(c, dict) and isinstance(
                        c.get("body"), str) for c in page) for page in pages):
                raise _unread(f"a comment of spec #{number} came back with no readable text",
                              issue=number)
        return pages or []

    def _part_comments(self, number: int) -> list[tuple[int, dict]]:
        """`(index, comment)` for this issue's continuation comments, in part order.

        Ordinary discussion on a spec issue stays possible and is skipped here, the same way
        `_load` skips an issue without the spec marker: a store that assumed every comment was
        its own would eat a human's note the first time somebody left one."""
        found: list[tuple[int, dict]] = []
        for page in self._comments(number):
            for comment in (page if isinstance(page, list) else [page]):
                index, _, _ = hybrid_unwrap_part((comment or {}).get("body") or "")
                if index:
                    found.append((index, comment))
        found.sort(key=lambda row: row[0])
        return found

    def _joined(self, number: int, head: str, parts: int) -> str:
        """The whole document for a spilled spec — one extra call, made only when the marker
        on the body says there is more.

        A part the marker promised and the comments do not hold is a REFUSAL, not a shorter
        document: silently returning the head would hand every downstream command a spec whose
        `## Tasks` simply stops, and the next write would then persist that truncation as the
        new truth. Parts are matched by their own index and total, each exactly once: a part held
        twice beside a missing one has the right count and is another document."""
        chunks = [(head, False)]      # nothing precedes the head, so its flag is unused
        held = []
        for index, comment in self._part_comments(number):
            body = comment.get("body") or ""
            _, chunk, eol = hybrid_unwrap_part(body)
            chunks.append((chunk, eol))
            held.append((index, hybrid_part_total(body)))
        if held != [(index, parts) for index in range(2, parts + 1)]:
            said = ", ".join(f"{index}/{total}" for index, total in held) or "none"
            raise BackendRefusal({
                "code": "sp-gh-parts-missing", "exit": 2, "issue": number,
                "found": len(chunks), "declared": parts,
                "message": f"issue #{number} declares {parts} document parts and "
                           f"{len(chunks)} are present (in its comments: {said}) — a continuation "
                           f"comment was deleted or repeated, or a "
                           f"multi-part write was interrupted before it finished; "
                           f"nothing was read and nothing was written",
            })
        return hybrid_join(chunks)


def open_github_reader(cwd: str) -> tuple[GitHubReader | None, dict]:
    """The reader of the repository `cwd` belongs to, or the refusal that says why not."""
    repo, open_issues, err = gh_mod.resolve_github_repo(cwd)
    return (None, err) if err else (GitHubReader(repo, cwd, open_issues), {})
