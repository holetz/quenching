"""`cq git builds` — the build folders the project declares in `shared.buildDirs`, which live
outside the repository, and the entries of the shared work area (`shared.workArea`). By default a listing: each folder's immediate children, their size, what
keeps them and what this user does not own. `--delete` removes only the listed paths named one by
one, each inspected again right before its removal and its size printed before the first one goes.

The work area is listed subject by subject, only in the store `cq git worktree link` made beside
the repository, never in `.quenching/`. An entry is free once nothing changed in it for the days of
`RETENTION`, and one of `specs/` only when its spec is archived too. A subject outside `RETENTION`
belongs to the target that named it: its name is reported and nothing in it is offered.

Nothing here follows a symlink or raises a privilege. No remote is contacted, except that the phase
of the specs in the work area comes from the spec store, which may fetch its own branch. No git call writes in
a repository it finds or runs a command its config names. A child holding uncommitted or unpushed git
work stays, in any of its git directories (submodules and linked worktrees included), and so does
one whose processes or mounts cannot be read. What another user (root) owns is only reported.
Removal walks by directory descriptors, so a platform without them (Windows) only lists.

Exit 0 listed or removed · 1 something named was kept or could not be removed · 2 refusal."""
from __future__ import annotations

import os
import stat
import time

from quenching.common.config import load_config, namespace
from quenching.common.git import _git_run, real_git_path
from quenching.common.links import _is_link, _store_names
from quenching.common.output import FINDINGS, OK, emit, printable, refuse
from quenching.common.workarea import LEGACY, SPEC_RE, declared as declared_area, primary_checkout
from quenching.common.worktree_list import worktree_list
from quenching.git.audit import NO_FETCH, SAFE, _inert_env
from quenching.git.ignored import _unquoted, classify, declared_regenerable
from quenching.git.slots import processes_in, spec_phases

SHOWN = 5
# Days with no change before an entry of each work-area subject can go.
RETENTION = {"specs": 7, "etc": 30, "handoffs": 30, "improve": 30, "autopilot": 30, "slots": 30}


def _euid() -> int | None:
    return os.geteuid() if hasattr(os, "geteuid") else None


def _within(path: str, other: str) -> bool:
    """Whether `path` is `other` or sits inside it, judged by inode so that a case-insensitive
    or bind-mounted spelling of the same directory is still the same directory."""
    while True:
        try:
            if os.path.samefile(path, other):
                return True
        except OSError:
            pass
        parent = os.path.dirname(path)
        if parent == path:
            return False
        path = parent


def _git_cwd(cwd: str) -> tuple[list[str], str | None]:
    """The checkouts a declared folder must stay clear of (the primary and this one) and the
    repository's common git directory."""
    checkouts = [cwd]
    listed = worktree_list(cwd)
    if listed:
        checkouts.append(listed[0]["path"])
    code, out, _err = _git_run(cwd, *SAFE, "rev-parse", "--show-toplevel")
    if code == 0:
        checkouts.append(out.strip())
    code, out, _err = _git_run(cwd, *SAFE, "rev-parse", "--git-common-dir")
    return checkouts, real_git_path(cwd, out.strip()) if code == 0 else None


def _declared_folder(value: str, primary: str, checkouts: list[str]) -> tuple[str, str | None]:
    """`(real path, refusal)` for one declared entry."""
    path = os.path.expanduser(value)
    path = os.path.normpath(os.path.join(primary, path))
    if os.path.islink(path):
        return path, "symlink"
    real = os.path.realpath(path)
    if os.path.dirname(real) == real:
        return real, "filesystem-root"
    if not os.path.isdir(real):
        return real, "not-a-directory"
    if _within(os.path.expanduser("~"), real):
        return real, "home-or-a-parent-of-it"
    for checkout in checkouts:
        if _within(checkout, real):
            return real, "repository-or-a-parent-of-it"
        if _within(real, checkout):
            return real, "inside-the-repository"
    return real, None


def _work_area(cwd: str, relative: str, checkouts: list[str]) -> dict:
    """The declared work area: its store, why it is refused, and the subjects no rule covers."""
    area = {"declared": relative.replace(os.sep, "/"), "path": None, "refused": None,
            "otherSubjects": []}
    if relative.split(os.sep)[0] == LEGACY:
        return {**area, "refused": "legacy-area"}
    primary = primary_checkout(cwd)
    names = _store_names(primary, relative)
    if names is None:
        return {**area, "refused": "git-unreadable"}
    store, link = names[0], os.path.join(primary, relative)
    if os.path.lexists(link) and os.path.realpath(link) != os.path.realpath(store):
        return {**area, "path": link, "refused": "not-the-shared-store"}
    if not os.path.lexists(store):
        return {**area, "path": store, "refused": "not-created"}
    area["path"], area["refused"] = _declared_folder(store, primary, checkouts)
    if not area["refused"]:
        try:
            area["otherSubjects"] = sorted(set(os.listdir(area["path"])) - set(RETENTION))
        except OSError:
            area["refused"] = "unreadable"
    return area


def _subject_folders(area: dict) -> list[dict]:
    """One folder per subject of the area that `RETENTION` covers and that exists."""
    folders = []
    for subject in RETENTION:
        path = os.path.join(area["path"], subject)
        if os.path.lexists(path):
            why = "symlink" if _is_link(path) else \
                None if os.path.isdir(path) else "not-a-directory"
            folders.append({"declared": f"{area['declared']}/{subject}", "path": path,
                            "refused": why, "entries": [], "subject": subject})
    return folders


def _retained(folder: dict, phases: dict[str, str | None], changed: float | None,
              name: str) -> set[str]:
    """Why the retention rule keeps one work-area entry."""
    found = set()
    if folder["subject"] == "specs" and phases.get(name) != "archive":
        found.add("spec-open" if phases.get(name) else "spec-unknown")
    if changed is None or time.time() - changed < RETENTION[folder["subject"]] * 86400:
        found.add("changed-recently")
    return found


def _enclosing_repo(path: str) -> bool:
    while True:
        if os.path.lexists(os.path.join(path, ".git")):
            return True
        parent = os.path.dirname(path)
        if parent == path:
            return False
        path = parent


def _mount_points() -> list[str] | None:
    """Every mount point, or None where the table cannot be read."""
    try:
        with open("/proc/self/mountinfo", encoding="utf-8", errors="surrogateescape") as handle:
            fields = [line.split(" ")[4] for line in handle]
    except (OSError, IndexError):
        return None
    for escape, char in (("\\040", " "), ("\\011", "\t"), ("\\012", "\n"), ("\\134", "\\")):
        fields = [f.replace(escape, char) for f in fields]
    return fields


def _is_gitdir(names: set[str]) -> bool:
    """A git directory: a repository's own, a submodule's, or a linked worktree's."""
    return "HEAD" in names and ({"objects", "refs"} <= names or {"commondir", "gitdir"} <= names)


def _reader(cwd: str, *where: str):
    """`git` reads under `cwd`, inert: no hook, fsmonitor, filter or transport of that repository
    runs, nothing is written, and no variable of the caller's shell points them elsewhere. None
    where the filters cannot be listed, so cannot be blanked. A git directory read by itself
    (`where`) reads no working tree, so no filter has anything to run over."""
    errors: list[dict] = []
    env = {**os.environ, **NO_FETCH} if where else _inert_env(cwd, errors)
    if errors:
        return None
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
        env.pop(key, None)
    env["GIT_NO_REPLACE_OBJECTS"] = "1"

    def read(*argv):
        code, out, _err = _git_run(cwd, *SAFE, *where, *argv, env=env)
        return code, out

    return read


def _gitdir_blockers(gitdir: str) -> list[str]:
    """What a git directory holds by itself, read with no checkout of its own: a deinitialised
    or removed submodule lives only here."""
    read = _reader(gitdir, f"--git-dir={gitdir}", f"--work-tree={gitdir}")
    found = ["index-lock"] if os.path.lexists(os.path.join(gitdir, "index.lock")) else []
    # `--all` covers HEAD, the stash and every worktree's HEAD.
    code, count = read("rev-list", "--count", "--all", "--not", "--remotes")
    if code != 0:
        return found + ["git-unreadable"]
    if count.strip() != "0":
        found.append("unpushed-commits")
    if os.path.exists(os.path.join(gitdir, "index")):
        if read("rev-parse", "--verify", "-q", "HEAD")[0] == 0:
            code = read("diff-index", "--cached", "--quiet", "HEAD")[0]
        else:
            code, staged = read("ls-files", "--cached")
            code = code or int(bool(staged))
        if code:
            found.append("uncommitted-changes" if code == 1 else "git-unreadable")
    return found


def _raise(error: OSError) -> None:
    raise error


def _repo_blockers(checkout: str, child: str, common_here: str | None,
                   rules: list[str]) -> list[str]:
    """What the git checkout at `checkout`, inside `child`, holds that removing `child` would
    lose."""
    read = _reader(checkout)
    if read is None:
        return ["git-unreadable"]

    code, top = read("rev-parse", "--show-toplevel")
    if code != 0 or os.path.realpath(top.strip()) != os.path.realpath(checkout):
        return ["git-unreadable"]
    code_common, common = read("rev-parse", "--git-common-dir")
    code_dir, gitdir = read("rev-parse", "--git-dir")
    if code_common != 0 or code_dir != 0:
        return ["git-unreadable"]
    common = real_git_path(checkout, common.strip())
    gitdir = real_git_path(checkout, gitdir.strip())
    if common_here and os.path.realpath(common) == os.path.realpath(common_here):
        return ["worktree-of-this-repository"]
    found = ["index-lock"] if os.path.lexists(os.path.join(gitdir, "index.lock")) else []
    own = _within(common, child)
    if not own:
        # Its submodules are stored beside its own git directory, outside what the walk reads.
        modules = os.path.join(gitdir, "modules")
        if os.path.isdir(modules):
            for root, dirs, files in os.walk(modules, onerror=_raise):
                if _is_gitdir({*dirs, *files}):
                    found += _gitdir_blockers(root)
    if own:
        listed = worktree_list(checkout)
        # A lock says the worktree exists even while its path does not (an unplugged disk).
        if any((w["locked"] is not None or os.path.exists(w["path"]))
               and not _within(w["path"], child) for w in listed):
            found.append("worktrees-outside-it")
    elif os.path.exists(os.path.join(gitdir, "locked")):
        found.append("locked-worktree")
    # `dirty`: git never runs inside a submodule here; the walk checks each one by itself.
    code, status = read("status", "--porcelain", "--untracked-files=normal",
                        "--ignore-submodules=dirty", "--ignored=matching")
    if code != 0:
        return found + ["git-unreadable"]
    lines = [line for line in status.split("\n") if line]
    if any(not line.startswith("!! ") for line in lines):
        found.append("uncommitted-changes")
    ignored = [_unquoted(line[3:]) for line in lines if line.startswith("!! ")]
    # A link is not content: removing it loses nothing of what it points at.
    ignored = [e for e in ignored if not _is_link(os.path.join(checkout, e.rstrip("/")))]
    if classify(checkout, ignored, rules)[1]:
        found.append("ignored-content")
    code, index = read("ls-files", "-v")
    if code != 0 or any(line[:1].islower() or line[:1] == "S" for line in index.split("\n")):
        found.append("changes-hidden-from-status")
    # A linked worktree leaves its branches behind; only what HEAD alone holds would be lost.
    revs = ["--all"] if own else []
    if read("rev-parse", "--verify", "-q", "HEAD")[0] == 0:
        revs.append("HEAD")
    if revs:
        code, count = read("rev-list", "--count", *revs, "--not", "--remotes")
        if code != 0:
            found.append("git-unreadable")
        elif count.strip() != "0":
            found.append("unpushed-commits")
    return found


def _inspect(path: str, common_here: str | None, rules: list[str]) -> dict:
    """One child of a declared folder: size, age and every reason it must stay."""
    euid = _euid()
    top = os.lstat(path)
    entry = {"path": path, "kind": "directory" if stat.S_ISDIR(top.st_mode) else
             "symlink" if stat.S_ISLNK(top.st_mode) else "file",
             "bytes": 0, "modified": None, "blockers": [],
             "notOwned": {"count": 0, "paths": []}}
    blockers: set[str] = set()
    newest, seen, repos, stored = top.st_mtime, set(), [], []
    changed = newest

    def foreign(where, info) -> bool:
        if euid is None or info.st_uid == euid:
            return False
        entry["notOwned"]["count"] += 1
        if len(entry["notOwned"]["paths"]) < SHOWN:
            entry["notOwned"]["paths"].append(where)
        return True

    def count(info):
        nonlocal newest, changed
        newest = max(newest, info.st_mtime)
        # A copy or an unpacked archive keeps old modification times, and the inode's own time tells.
        # Not for a file with other links: a cache linking it elsewhere touches that time too.
        shared = stat.S_ISREG(info.st_mode) and info.st_nlink > 1
        changed = max(changed, info.st_mtime, 0 if shared else info.st_ctime)
        if (info.st_dev, info.st_ino) not in seen:
            seen.add((info.st_dev, info.st_ino))
            entry["bytes"] += getattr(info, "st_blocks", 0) * 512 or info.st_size

    count(top)
    if stat.S_ISLNK(top.st_mode):
        blockers.add("symlink")
    if foreign(path, top):
        blockers.add("not-owned")
    pending = [(path, False)] if stat.S_ISDIR(top.st_mode) else []
    while pending:
        where, in_git = pending.pop()
        try:
            with os.scandir(where) as scan:
                items = [(item.name, item.path, item.stat(follow_symlinks=False))
                         for item in scan]
        except OSError:
            if euid is None or os.lstat(where).st_uid == euid:
                blockers.add("inspection-failed")
            continue
        names = {name for name, _path, _info in items}
        if ".git" in names:
            repos.append(where)
        elif not in_git and {"HEAD", "objects", "refs"} <= names:
            blockers.add("bare-repository")
        if in_git and os.path.basename(where) != ".git" and _is_gitdir(names):
            stored.append(where)
        for name, item, info in items:
            count(info)
            if foreign(item, info):
                continue
            if info.st_dev != top.st_dev:
                blockers.add("mount-point")
            elif stat.S_ISDIR(info.st_mode):
                pending.append((item, in_git or name == ".git"))
    mounts = _mount_points()
    if mounts is None:
        blockers.add("mount-lookup-unavailable")
    elif any(m == path or m.startswith(path + os.sep) for m in mounts):
        blockers.add("mount-point")
    if entry["kind"] == "directory":
        processes = processes_in(path)
        if processes is None:
            blockers.add("process-lookup-unavailable")
        elif processes:
            blockers.add("process-inside")
        for checkout in repos:
            blockers.update(_repo_blockers(checkout, path, common_here, rules))
        for gitdir in stored:
            blockers.update(_gitdir_blockers(gitdir))
    entry["modified"] = time.strftime("%Y-%m-%d", time.localtime(newest))
    entry["changed"] = changed
    entry["blockers"] = sorted(blockers)
    return entry


def survey(cwd: str, only: set[str] | None = None) -> dict:
    """Every declared folder and every covered subject of the work area, refused or listed. Reads
    only. `only` limits the inspection to those children, so a removal does not walk every other
    tree again."""
    config = load_config(cwd)
    shared = namespace(config, "shared")
    values = shared.get("buildDirs")
    values = [v for v in values if isinstance(v, str) and v.strip()] \
        if isinstance(values, list) else []
    relative = declared_area(shared)
    folders, area = [], None
    if values or relative:
        checkouts, common = _git_cwd(cwd)
        primary = checkouts[1] if len(checkouts) > 1 else cwd
        rules = declared_regenerable(config)
        if relative:
            area = _work_area(cwd, relative, checkouts)
        for value in values:
            real, why = _declared_folder(value.strip(), primary, checkouts)
            if not why and area and area["path"] and \
                    (_within(real, area["path"]) or _within(area["path"], real)):
                why = "work-area"   # its entries go by the retention rule alone
            folders.append({"declared": value, "path": real, "refused": why, "entries": []})
        if area and not area["refused"]:
            folders += _subject_folders(area)
        for folder in folders:
            if not folder["refused"]:
                _list_children(cwd, folder, common, rules, only)
    return {"declared": values, "workArea": area, "folders": folders}


def _list_children(cwd: str, folder: dict, common: str | None, rules: list[str],
                   only: set[str] | None) -> None:
    """Fill `folder["entries"]` with its inspected children."""
    real = folder["path"]
    enclosed = _enclosing_repo(real)
    try:
        names = sorted(os.listdir(real))
    except OSError:
        folder["refused"] = "unreadable"
        return
    if only is not None:
        names = [name for name in names if os.path.join(real, name) in only]
    subject = folder.get("subject")
    phases = spec_phases(cwd, [n for n in names if SPEC_RE.match(n)]) if subject == "specs" else {}
    for name in names:
        try:
            entry = _inspect(os.path.join(real, name), common, rules)
        except Exception:   # noqa: BLE001 — what cannot be inspected is kept
            entry = {"path": os.path.join(real, name), "kind": "unknown", "bytes": 0,
                     "modified": "-", "blockers": ["inspection-failed"],
                     "notOwned": {"count": 0, "paths": []}}
        changed = entry.pop("changed", None)
        extra = {"inside-a-repository"} if enclosed else set()
        if subject:
            extra |= _retained(folder, phases, changed, name)
        entry["blockers"] = sorted({*entry["blockers"], *extra})
        folder["entries"].append(entry)


def _open_nofollow(path: str) -> int:
    """A descriptor on the absolute directory `path`, refusing a symlink at every component."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(os.sep, flags)
    try:
        for part in [p for p in path.split(os.sep) if p]:
            step = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = step
    except OSError:
        os.close(fd)
        raise
    return fd


def _remove(parent: int, name: str, device: int, path: str, result: dict) -> None:
    """Remove `name` under the descriptor `parent`: a symlink as the link itself, a directory
    after its contents, and nothing another user owns or another device holds. No recursion and
    one open descriptor whatever the depth: the way back up is `..`, checked by inode."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW

    def identity(fd):
        info = os.fstat(fd)
        return info.st_dev, info.st_ino

    def held() -> int:
        return len(result["kept"]) + len(result["failed"])

    fd = os.dup(parent)
    stack: list[tuple] = []
    todo = [name]
    try:
        while todo or stack:
            if todo:
                child = todo.pop()
                where = os.path.join(stack[-1][1], child) if stack else path
                try:
                    info = os.stat(child, dir_fd=fd, follow_symlinks=False)
                    if info.st_uid != _euid() or info.st_dev != device:
                        result["kept"].append(where)
                        continue
                    if not stat.S_ISDIR(info.st_mode):
                        os.unlink(child, dir_fd=fd)
                        result["unlinked"] += 1
                        if info.st_nlink == 1:
                            result["freedBytes"] += info.st_blocks * 512
                        continue
                    down = os.open(child, flags, dir_fd=fd)
                    try:
                        os.stat(".", dir_fd=down)   # searchable, so `..` will open
                        names = os.listdir(down)
                    except OSError:
                        os.close(down)
                        raise
                except OSError as error:
                    result["failed"].append({"path": where, "error": error.strerror or str(error)})
                    continue
                stack.append((child, where, info, todo, held(), identity(fd)))
                os.close(fd)
                fd, todo = down, names
                continue
            child, where, info, todo, before, above = stack.pop()
            up = os.open("..", flags, dir_fd=fd)
            os.close(fd)
            fd = up
            if identity(fd) != above:
                raise OSError(f"{where} moved while being removed")
            if before == held():
                try:
                    os.rmdir(child, dir_fd=fd)
                    result["unlinked"] += 1
                    result["freedBytes"] += info.st_blocks * 512
                except OSError as error:
                    result["failed"].append({"path": where, "error": error.strerror or str(error)})
    finally:
        os.close(fd)


def _supported() -> bool:
    return hasattr(os, "O_NOFOLLOW") and hasattr(os, "geteuid") and \
        {os.open, os.stat, os.unlink, os.rmdir} <= os.supports_dir_fd


def delete(cwd: str, paths: list[str], announce=None) -> tuple[dict | None, dict]:
    """`(refusal, result)`. Nothing is removed unless every path is one the listing shows.
    `announce` gets every named path with its size before the first removal."""
    if not _supported():
        return {"code": "git-builds-delete-unsupported",
                "message": "this platform cannot remove without following symlinks; "
                           "remove by hand"}, {}
    listed = {e["path"]: e for f in survey(cwd, set(paths))["folders"] for e in f["entries"]}
    unknown = [p for p in paths if p not in listed]
    if unknown:
        return {"code": "git-builds-not-listed", "paths": unknown,
                "message": "not a path `cq git builds` lists: " + ", ".join(unknown)}, {}
    named = [{key: listed[p][key] for key in ("path", "bytes", "modified")}
             for p in dict.fromkeys(paths)]
    if announce:
        announce(named)
    result = {"named": named, "removed": [], "partial": [], "refused": [], "kept": [], "failed": [],
              "freedBytes": 0, "unlinked": 0}
    for path in dict.fromkeys(paths):
        before = result["unlinked"]
        try:
            _delete_one(cwd, path, result)
        except Exception as error:   # noqa: BLE001 — what was already removed must be reported
            result["failed"].append({"path": path, "error": f"{type(error).__name__}: {error}"})
        if result["unlinked"] > before:
            result["removed" if not os.path.lexists(path) else "partial"].append(path)
    del result["unlinked"]
    return None, result


def _delete_one(cwd: str, path: str, result: dict) -> None:
    # Read again, now: the declaration, the folder and the child as they are at this moment.
    entry = next((e for f in survey(cwd, {path})["folders"] for e in f["entries"]), None)
    if entry is None or entry["blockers"]:
        result["refused"].append({"path": path, "blockers": entry["blockers"] if entry
                                  else ["no-longer-listed"]})
        return
    parent = _open_nofollow(os.path.dirname(path))
    try:
        _remove(parent, os.path.basename(path), os.fstat(parent).st_dev, path, result)
    finally:
        os.close(parent)


def _clean(value):
    """A payload that always prints: a name that is not UTF-8 is shown escaped."""
    if isinstance(value, str):
        return value.encode("utf-8", "backslashreplace").decode("utf-8")
    if isinstance(value, dict):
        return {key: _clean(item) for key, item in value.items()}
    return [_clean(item) for item in value] if isinstance(value, list) else value


def _size(number: int) -> str:
    value = float(number)
    for unit in ("B", "KB", "MB"):
        if value < 1024:
            return f"{value:.0f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def _listing_text(report: dict) -> str:
    area = report["workArea"]
    if not report["declared"] and not area:
        return "no build folders (`shared.buildDirs`) nor work area (`shared.workArea`) declared"
    lines = []
    for folder in report["folders"]:
        refused = f" — refused: {folder['refused']}" if folder["refused"] else ""
        lines.append(f"{printable(folder['path'])}{refused}")
        for e in folder["entries"]:
            notes = list(e["blockers"])
            if e["notOwned"]["count"]:
                notes.append(f"{e['notOwned']['count']} not owned by you")
            lines.append(f"  {_size(e['bytes']):>10}  {e['modified']}  {printable(e['path'])}"
                         + (f"  [{', '.join(notes)}]" if notes else ""))
    if area and area["refused"]:
        lines.append(f"work area {printable(area['path'] or area['declared'])}"
                     f" — refused: {area['refused']}")
    elif area:
        lines.append(f"work area {printable(area['path'])}")
        if area["otherSubjects"]:
            lines.append("  no rule covers, so not listed: "
                         + ", ".join(printable(name) for name in area["otherSubjects"]))
    return "\n".join(lines)


def _announce(named: list[dict]) -> None:
    for entry in _clean(named):
        print(f"named {_size(entry['bytes']):>10}  {entry['modified']}  {printable(entry['path'])}",
              flush=True)


def cmd_builds(args) -> int:
    cwd = os.getcwd()
    if not args.delete:
        report = _clean(survey(cwd))
        emit(args.json, {"ok": True, **report}, _listing_text(report))
        return OK
    refusal, result = delete(cwd, args.delete, None if args.json else _announce)
    if refusal:
        return refuse(_clean(refusal), args.json)
    result = _clean(result)
    ok = not (result["refused"] or result["kept"] or result["failed"])
    lines = [f"removed {printable(p)}" for p in result["removed"]]
    lines += [f"partly removed {printable(p)}: other files in it may already be gone"
              for p in result["partial"]]
    lines += [f"kept {printable(r['path'])}: {', '.join(r['blockers'])}" for r in result["refused"]]
    lines += [f"kept (not owned by you) {printable(p)}" for p in result["kept"]]
    lines += [f"failed {printable(f['path'])}: {f['error']}" for f in result["failed"]]
    lines.append(f"freed {_size(result['freedBytes'])}")
    emit(args.json, {"ok": ok, **result}, "\n".join(lines))
    return OK if ok else FINDINGS
