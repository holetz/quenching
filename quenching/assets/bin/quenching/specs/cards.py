"""The card layer — the thin tracker item (a GitHub issue or an Azure Boards work item) that
sits next to a spec stored on the `git` branch.

The spec document on branch `quenching` is the source of truth; the card is a projection a
human can read, label, rank on a board and discuss under. Three rules keep it cheap and honest:

- the card's NUMBER is the spec's ID, so the card is created first and the ID comes from the
  tracker (`plan/<id>-<handle>` and `Closes #<id>` keep working);
- it is written ONLY on a lifecycle transition — a record, a stage, a title, a tag, the
  archive hop — and never on a plain section edit or a task tick, which is why `lifecycle_key`
  is the whole decision and nothing else is diffed;
- one transition is one request, and a failed card write never undoes the spec write.

GitHub goes through `gh api`; Azure Boards through `az boards work-item create|update`, which
accept a PAT, never `az rest`, which only accepts an Entra token.
"""
from __future__ import annotations

import json
import re

from quenching.common.output import say as print, shell_line, stderr
from quenching.specs.backends import azure as az_mod
from quenching.specs.backends import github as gh_mod
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.parse import board_state_of, derive_labels, reconcile_label_set
from quenching.specs.parse.epics import derive_composition, is_remote, parse_items, presentation_level
from quenching.specs.parse.records import spec_item, spec_tags  # noqa: F401  (the card tests and callers read it here)
from quenching.specs.parse.tasks import spec_progress
from quenching.specs.parse.text import strip_comments


CARD_MARKER = "<!-- quenching-card -->"
#: How the body of a card begins: the comment of a markdown one, or the hidden `div` of an HTML one.
_MARKED = re.compile(r"\A\s*(?:<!--|<div[^>]*>)\s*quenching-card(?![\w-])")
CARD_PROVIDERS = ("github", "azure-boards", "none")
CARD_AT = ("capture",)
STORE_BRANCH = "quenching"
SUMMARY_MAX = 400


def card_refusal(spec_id, verb: str, cause: dict, where: str | None = None) -> BackendRefusal:
    """A card write that failed AFTER the spec was written: loud, and never a rollback."""
    held = f"in {where}" if where and where != "the store" else f"on branch '{STORE_BRANCH}'"
    way = cause.get("way")      # an item that has to be marked by hand: no later change does that
    first = "" if cause.get("code") == "sp-card-not-a-card" else "fix the tracker access, "
    then = f"{first}{way}, and then " if way else "fix the tracker access and "
    return BackendRefusal({
        "code": "sp-card-failed", "exit": 2, "id": spec_id, "cause": cause.get("code"),
        "message": f"spec {spec_id} is written, but its card could not be {verb}: "
                   f"{cause.get('message', 'the tracker refused')} — the spec {held} is the "
                   f"source of truth and was not rolled back; {then}"
                   "make any lifecycle change again to refresh the card"})


#: The failures of the cards written after a transaction, until the command that wrote says them.
_FAILED: list[dict] = []


def report(failures: list[dict]) -> None:
    """A warning for each card that did not follow a write that landed, said at once: the verb
    that wrote may keep no payload for it."""
    for failure in failures:
        print(f"warning: {failure.get('message', '')}", file=stderr())
    _FAILED.extend(failures)


def take_failures() -> list[dict]:
    taken, _FAILED[:] = list(_FAILED), []
    return taken


def member_rows(infos: list[dict], index, docs: dict) -> dict[str, list[dict]]:
    """`{composite id: member rows}` of those of `infos` that list specs, each member as `docs`
    (`{id: info}`) holds it; `index` names every spec of that state."""
    out: dict[str, list[dict]] = {}
    ids = {str(sid): sid for sid in index}
    for info in infos:
        keys = [str(i["spec"]) for i in parse_items(info) if i["spec"]]
        if not keys:
            continue
        derived = derive_composition(info, {k: docs.get(ids.get(k)) for k in keys},
                                     unreadable={k for k in keys if is_remote(k) or k not in ids})
        out[str(info["id"])] = [{"id": i["spec"], "label": i["label"], "title": i["title"],
                                 "status": i["status"]} for i in derived["items"]]
    return out


def database_place(spec_id) -> str:
    """Where a spec held in a database is: there is no branch to link to."""
    ref = str(spec_id or "<this number>")
    return f"spec {ref} — `{shell_line(['cq', 'specs', 'show', ref])}`"


# -- what a card says ----------------------------------------------------------------- #
def summary_of(info: dict) -> str:
    """The `summary:` field, else the first paragraph of `## Problem`, cut to a card's size."""
    fm = info.get("frontmatter") or {}
    text = str(fm.get("summary") or "").strip()
    if not text:
        body = strip_comments(((info.get("sections") or {}).get("Problem") or {}).get("body", ""))
        paras = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
        text = " ".join(paras[0].split()) if paras else ""
    if len(text) > SUMMARY_MAX:
        text = text[:SUMMARY_MAX - 1].rstrip() + "…"
    return text


def lifecycle_key(info: dict, members: list[dict] | None = None) -> tuple:
    """The only facts that make a card write necessary. Task progress, the summary and every
    section body are deliberately absent: they ride along when a transition writes the card
    and never cause a write of their own.

    A composite adds its member states: when a member starts, merges or finishes, the
    composite's card moves with it. `members` is the card layer's derived list; None is the
    plain document answer, which is what every non-composite caller passes."""
    fm = info.get("frontmatter") or {}
    return (str(fm.get("title") or ""), board_state_of(info, members), info["phase"],
            tuple(sorted(derive_labels(info))), tuple(sorted(spec_tags(info))),
            presentation_level(info),
            tuple((str(m.get("id")), str(m.get("status"))) for m in (members or [])))


def card_state(info: dict, members: list[dict] | None = None) -> dict:
    checked, _, total = spec_progress(info)
    fm = info.get("frontmatter") or {}
    rows = list(members or [])
    return {"id": info.get("id"), "title": str(fm.get("title") or ""),
            "summary": summary_of(info), "checked": checked, "total": total,
            "malformed": len(info.get("malformed") or []),
            "phase": info["phase"], "stage": info.get("stage") or "",
            "board": board_state_of(info, rows), "closed": info["phase"] == "archive",
            "labels": reconcile_label_set(spec_tags(info), derive_labels(info)),
            "typeKey": fm.get("workItemType"),
            "level": presentation_level(info), "members": rows,
            "specs": {"done": sum(1 for m in rows if m.get("status") == "done"),
                      "total": len(rows)}}


def card_number(info: dict) -> int:
    """The tracker number of a spec's card: its `card.number` record when the store gave the spec
    another id (the card's number was already a spec), the spec id otherwise."""
    rec = (info.get("frontmatter") or {}).get("card")
    number = str(rec.get("number") or "").strip() if isinstance(rec, dict) else ""
    return int(number) if number.isdigit() else int(info["id"])


def spec_path(phase: str, spec_id) -> str:
    return f"specs/{'archive/' if phase == 'archive' else ''}{spec_id}.md" \
        if spec_id else f"specs/{'archive/' if phase == 'archive' else ''}<id>.md"


def render_card_body(state: dict, link: str | None, link_text: str, fmt: str = "markdown",
                     in_database: bool = False) -> str:
    """The thin body: marker, title, summary, progress, phase/stage and where the spec lives.

    A composite adds its presentation level and one line per member: the board reads the
    level through the label, and the human reads the membership here."""
    progress = f"Tasks {state['checked']}/{state['total']}" if state["total"] else "Tasks 0/0"
    if state.get("malformed"):
        progress += f" ({state['malformed']} malformed, sp-task-malformed)"
    members = state.get("members") or []
    level = str(state.get("level") or "story")
    if members:
        specs = state.get("specs") or {"done": 0, "total": len(members)}
        progress += f" · Specs {specs['done']}/{specs['total']}"
    lines = [f"Spec: {state['title']}"]
    if state["summary"]:
        lines += ["", state["summary"]]
    lines += ["", f"{progress} · phase {state['phase']} · stage {state['stage']}"]
    if level in ("feature", "release", "epic"):
        lines += ["", f"Level: {level.title()}"]
        lines += [f"- {m.get('label') or ''} spec {m.get('id')} — {m.get('status')}: "
                  f"{m.get('title') or ''}".rstrip() for m in members]
    if fmt == "html":
        import html                                # deferred: only a card body needs it
        paras = [html.escape(p) for p in "\n".join(lines).split("\n\n")]
        where = html.escape(link_text)
        paras.append(f"File: {where}")
        held = "in the Postgres store" if in_database else "on the git branch"
        paras.append("This card is a thin projection written at lifecycle transitions; the "
                     f"spec {held} is the source of truth.")
        return f"<div style=\"display:none;\">quenching-card </div>\n" + \
            "".join(f"<p>{p.replace(chr(10), '<br>')}</p>" for p in paras)
    where = f"[{link_text}]({link})" if link else link_text
    held = "in the Postgres store" if in_database else f"on branch `{STORE_BRANCH}`"
    return (CARD_MARKER + "\n" + "\n".join(lines) + f"\n\nFile: {where}\n\n"
            f"_A thin card written by quenching at lifecycle transitions. The spec {held} "
            "is the source of truth; discuss here, edit the spec there._\n")


# -- clients ----------------------------------------------------------------------------- #
class CardClient:
    provider = "none"
    in_database = False     # the specs are in a database, so a card has no file to link to

    def create(self, state: dict) -> int:                    # pragma: no cover - interface
        raise NotImplementedError

    def update(self, number: int, state: dict) -> None:      # pragma: no cover - interface
        raise NotImplementedError

    def read(self, number: int) -> dict:                     # pragma: no cover - interface
        """`{title, body}` of an existing card, refusing anything that is not a plain item."""
        raise NotImplementedError

    def marked(self, number: int) -> bool:                  # pragma: no cover - interface
        """Whether the item carries the mark of a card."""
        raise NotImplementedError

    def mark_way(self, number: int) -> str:                  # pragma: no cover - interface
        """How a person gives the item that mark, in the form its provider shows."""
        raise NotImplementedError

    def close_orphan(self, number: int) -> bool:
        """Best effort: close a card whose spec was never written. True when it was closed."""
        return False


class GitHubCard(CardClient):
    provider = "github"

    def __init__(self, repo: str, cwd: str) -> None:
        self.repo = repo
        self.cwd = cwd

    def _link(self, state: dict, number: int | None) -> tuple[str, str]:
        if self.in_database:
            return None, database_place(state.get("id"))
        base = f"https://github.com/{self.repo}"
        if number:
            path = spec_path(state["phase"], state.get("id") or number)
            return f"{base}/blob/{STORE_BRANCH}/{path}", path
        return f"{base}/tree/{STORE_BRANCH}/specs", "specs/<this card's number>.md"

    def _api(self, action: str, *argv: str, stdin: str | None = None):
        code, out, err, attempts = gh_mod._gh_result(gh_mod._gh_run(self.cwd, "api", *argv,
                                                                    stdin=stdin))
        if code != 0:
            raise BackendRefusal(gh_mod.gh_refusal(action, code, out, err, attempts))
        try:
            return json.loads(out or "null")
        except json.JSONDecodeError as exc:
            raise BackendRefusal({"code": "sp-gh-bad-response", "exit": 2, "action": action,
                                  "message": f"`gh api` exited 0 while {action} but its "
                                             f"output is not JSON: {exc}"}) from exc

    def create(self, state: dict) -> int:
        link, text = self._link(state, None)
        payload = {"title": state["title"],
                   "body": render_card_body(state, link, text, in_database=self.in_database)}
        if state["labels"]:
            payload["labels"] = state["labels"]
        issue = self._api("creating the card", "-X", "POST", f"repos/{self.repo}/issues",
                          "--input", "-", stdin=json.dumps(payload))
        number = int((issue or {}).get("number") or 0)
        if not number:
            raise BackendRefusal({"code": "sp-gh-bad-response", "exit": 2,
                                  "message": "GitHub created the card but returned no number"})
        return number

    def close_orphan(self, number: int) -> bool:
        try:
            self._api(f"closing orphan card #{number}", "-X", "PATCH",
                      f"repos/{self.repo}/issues/{number}", "--input", "-",
                      stdin=json.dumps({"state": "closed", "state_reason": "not_planned"}))
        except BackendRefusal:
            return False
        return True

    def update(self, number: int, state: dict) -> None:
        link, text = self._link(state, number)
        payload = {"title": state["title"],
                   "body": render_card_body(state, link, text, in_database=self.in_database),
                   "labels": state["labels"], "state": "closed" if state["closed"] else "open"}
        self._api(f"updating card #{number}", "-X", "PATCH",
                  f"repos/{self.repo}/issues/{number}", "--input", "-", stdin=json.dumps(payload))

    def read(self, number: int) -> dict:
        issue = self._api(f"reading issue #{number}", f"repos/{self.repo}/issues/{number}")
        if not isinstance(issue, dict) or "pull_request" in issue:
            raise BackendRefusal({"code": "sp-card-not-an-issue", "exit": 2,
                                  "message": f"#{number} is a pull request, not an issue — a "
                                             "spec can only adopt an issue"})
        return {"title": str(issue.get("title") or ""), "body": str(issue.get("body") or ""),
                "closed": issue.get("state") == "closed"}

    def marked(self, number: int) -> bool:
        return bool(_MARKED.match(self.read(number)["body"]))

    def mark_way(self, number: int) -> str:
        return f"write `{CARD_MARKER}` as the very first thing of the body of issue #{number}"


class AzureCard(CardClient):
    """Work items through `az boards work-item create|update` — PAT-compatible, one process
    per transition. Placement rides the create and the transitions, never anything else."""
    provider = "azure-boards"

    def __init__(self, org: str, project: str, cwd: str, placement: dict | None = None,
                 states: dict | None = None, columns: dict | None = None,
                 types: dict | None = None) -> None:
        self.org = org
        self.project = project
        self.cwd = cwd
        self.placement = placement or {}
        self.states = states or {}
        self.columns = columns or {}
        self.types = types or {}
        self._board_fields: dict[str, str] = {}

    def _az(self, action: str, *argv: str):
        code, out, err = az_mod._az_run(self.cwd, "boards", *argv, "--org", self.org,
                                        "--output", "json")
        if code != 0:
            raise BackendRefusal(az_mod.az_refusal(action, code, out, err))
        try:
            return json.loads(out or "null")
        except json.JSONDecodeError as exc:
            raise BackendRefusal({"code": "sp-az-bad-response", "exit": 2, "action": action,
                                  "message": f"`az` exited 0 while {action} but its output is "
                                             f"not JSON: {exc}"}) from exc

    def _type_name(self, state: dict) -> str:
        from quenching.specs.config import resolve_work_item_type
        return resolve_work_item_type({"workItemTypes": self.types}, state.get("typeKey")) \
            if self.types else (self.placement.get("workItemType") or az_mod.AZ_SPEC_TYPE)

    def _column_field(self, state: dict) -> tuple[str, str] | None:
        column = self.columns.get(state["board"], self.placement.get("boardColumn"))
        if not column:
            return None
        name = self._type_name(state)
        if name not in self._board_fields:
            self._board_fields[name] = az_mod.azure_board_field(
                self.cwd, self.org, self.project, self.placement.get("team"), name)
        return self._board_fields[name], column

    def _fields(self, state: dict) -> list[str]:
        fields = []
        if state["labels"]:
            fields.append("System.Tags=" + "; ".join(sorted(state["labels"])))
        col = self._column_field(state)
        if col:
            fields.append(f"{col[0]}={col[1]}")
        return fields

    def _placement(self) -> list[str]:
        argv = []
        if self.placement.get("areaPath"):
            argv += ["--area", self.placement["areaPath"]]
        if self.placement.get("iterationPath"):
            argv += ["--iteration", self.placement["iterationPath"]]
        return argv

    def _body(self, state: dict, number: int | None) -> str:
        if self.in_database:
            where = database_place(state.get("id"))
        else:
            path = (spec_path(state["phase"], state.get("id") or number) if number
                    else "specs/<this item's id>.md")
            where = f"branch {STORE_BRANCH}, {path}"
        return render_card_body(state, None, where, fmt="html", in_database=self.in_database)

    def _relations(self, number: int) -> list[dict]:
        """The work item's relations, read only when the state carries members."""
        item = self._az(f"reading the relations of work item {number}", "work-item", "show",
                        "--id", str(number), "--expand", "relations")
        return list((item or {}).get("relations") or [])

    def _sync_member_links(self, number: int, members: list[dict]) -> None:
        """Add one predecessor link per member that has none.

        `System.LinkTypes.Dependency-Reverse` is the relation `dependsOn` already uses and the
        one Azure accepts between any two work-item types. A link is added once and never
        removed: a member taken out of the document leaves a harmless stale link, and the
        alternative — treating every predecessor as composition — would delete a dependency
        the store wrote. No parent-child relation is ever emitted."""
        wanted = [int(m["id"]) for m in members if str(m.get("id", "")).isdigit()]
        if not wanted:
            return
        linked = az_mod.azure_predecessor_links(self._relations(number))
        for mid in wanted:
            if mid in linked:
                continue
            self._az(f"linking work item {number} to {mid}", "work-item", "relation", "add",
                     "--id", str(number),
                     "--relation-type", az_mod.AZ_PREDECESSOR_NAME,
                     "--target-id", str(mid))

    def create(self, state: dict) -> int:
        argv = ["work-item", "create", "--project", self.project,
                "--type", self._type_name(state), "--title", state["title"],
                "--description", self._body(state, None), *self._placement()]
        fields = self._fields(state)
        if fields:
            argv += ["--fields", *fields]
        item = self._az("creating the card", *argv)
        number = int((item or {}).get("id") or 0)
        if not number:
            raise BackendRefusal({"code": "sp-az-bad-response", "exit": 2,
                                  "message": "Azure created the work item but returned no id"})
        if state.get("members"):
            self._sync_member_links(number, state["members"])
        return number

    def update(self, number: int, state: dict) -> None:
        argv = ["work-item", "update", "--id", str(number), "--title", state["title"],
                "--description", self._body(state, number), *self._placement()]
        if not self._column_field(state) and self.states.get(state["phase"]):
            argv += ["--state", self.states[state["phase"]]]
        fields = self._fields(state)
        if fields:
            argv += ["--fields", *fields]
        self._az(f"updating work item {number}", *argv)
        if state.get("members"):
            self._sync_member_links(number, state["members"])

    def marked(self, number: int) -> bool:
        item = self._az(f"reading work item {number}", "work-item", "show", "--id", str(number))
        return bool(_MARKED.match(str(((item or {}).get("fields") or {}).get("System.Description") or "")))

    def mark_way(self, number: int) -> str:
        return (f"make `quenching-card` the first line of the Description of work item #{number} "
                "(as HTML, `<div>quenching-card</div>`)")

    def read(self, number: int) -> dict:
        item = self._az(f"reading work item {number}", "work-item", "show", "--id", str(number))
        fields = (item or {}).get("fields") or {}
        if not fields:
            raise BackendRefusal({"code": "sp-card-not-found", "exit": 2,
                                  "message": f"work item {number} was not found"})
        import html                                    # deferred, as in `render_card_body`
        body = re.sub(r"<br\s*/?>|</p>|</div>", "\n", str(fields.get("System.Description") or ""))
        return {"title": str(fields.get("System.Title") or ""),
                "body": html.unescape(re.sub(r"<[^>]+>", "", body)).strip(), "closed": False}


# -- resolution --------------------------------------------------------------------------- #
def card_settings(cfg: dict) -> dict:
    """`{"provider", "at"}` of the declared card; `none`, no card, unless a provider is declared."""
    card = cfg.get("card")
    card = card if isinstance(card, dict) else {"provider": card}
    provider = card.get("provider")
    return {"provider": provider if provider in CARD_PROVIDERS else "none", "at": card.get("at") or "capture"}


def declared_card(values: dict) -> str | None:
    """The card provider `values`, a `specs` namespace, declares, or None."""
    card = values.get("card")
    provider = card.get("provider") if isinstance(card, dict) else card
    return provider if provider in CARD_PROVIDERS else None


def carded(backend) -> int:
    """How many specs of the store have a card."""
    specs = backend.read_specs([row["id"] for row in backend.list_specs(requests=True)])
    return sum(1 for info in specs.values() if info and (info.get("frontmatter") or {}).get("card"))


def card_choice(root: str) -> dict:
    """`{owed, provider, reason, count}`: whether a person still has to say if the specs of this
    repository keep their cards. Only the repository's file and the store branch declare it: a
    personal layer decides for one machine. Raises `BackendRefusal` when the store cannot be read."""
    from quenching.common.config import load_config as load_envelope
    from quenching.specs.backends import open_backend
    from quenching.specs.config import repository_values
    backend, err = open_backend(root)
    if err:
        raise BackendRefusal(err)
    envelope = load_envelope(root)
    held = getattr(backend, "read_config", dict)()
    provider = declared_card({**repository_values(envelope["document"] or {}), **held})
    if provider:
        return {"owed": False, "provider": provider, "reason": "declared", "count": None}
    if envelope["provider"] != "github":
        return {"owed": False, "provider": None, "reason": "no-github", "count": None}
    count = carded(backend)
    return {"owed": count > 0, "provider": None, "reason": "undeclared" if count else "no-card", "count": count}


def resolve_card_client(root: str) -> CardClient | None:
    """The client for this repository's configured card provider, or None for `none`."""
    from quenching.common.config import find_repo_root
    from quenching.specs.config import load_config
    cfg = load_config(root)
    provider = card_settings(cfg)["provider"]
    cwd = find_repo_root(root)
    if provider == "github":
        repo, _, err = gh_mod.resolve_github_repo(cwd)
        if err:
            raise BackendRefusal(err)
        return GitHubCard(repo, cwd)
    if provider == "azure-boards":
        (org, project), err = az_mod.resolve_azure_project(cwd)
        if err:
            raise BackendRefusal(err)
        return AzureCard(org, project, cwd, placement=cfg.get("azurePlacement"),
                         states=cfg.get("azureStates"), columns=cfg.get("azureColumns"),
                         types=cfg.get("workItemTypes"))
    return None
