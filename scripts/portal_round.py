#!/usr/bin/env python3
"""A browser round over the portal, on a throwaway store: `serve` only, or `round` over some routes.

    python3 scripts/portal_round.py serve
    uv run --no-project --with playwright python scripts/portal_round.py round '#/' '#/tarefas/board'

`--step click:<data-test>` and `--step fill:<data-test>=<value>`, repeated, act on each route before its shot;
`fill` on a select picks an option.

The store is a git project with a local bare `origin` in a temporary directory, removed on exit. With `--hosted` it is a
Postgres of this run, on the loopback, and the portal is the one a host serves (`embed`) to a person of the project,
over a folder with no `.git`: `--writes` names what the host opens (every action when omitted, '' for none). The
binaries of Postgres come from `QUENCHING_TEST_PG_BIN` or the `PATH`.
Playwright is no dependency of the repository: `round` imports it and says what is missing.
Exit 0 clean, 1 with findings, 2 refusal.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CQ = ROOT / "quenching" / "assets" / "bin" / "cq"
SHAPE = ROOT / "quenching" / "assets" / "specs" / "postgres"
THEMES = ("light", "dark")
LANGUAGES = ("pt-BR", "en")
# How long a step waits for its element, and what the last one fetched for before the shot.
STEP_MS, SETTLE_MS = 5000, 500
# The signals that end a run. Once the cleanup starts, none of them interrupts it.
STOPS = tuple(getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name))
SPECS = ("a story to look at on the board", "a second story with a longer title that has to wrap on a narrow screen")
MILESTONE, STEP, EPIC = "round-release", "round-access", "an epic of the two stories"
# The specs archived as delivered: how many days ago each was approved and then delivered.
DELIVERED = (("a delivery of last week", 12, 8), ("a delivery of a few days ago", 7, 4), ("a delivery of yesterday", 3, 1))
# The requests of the Solicitações screen, oldest first: each title and the triage it got, none for one that waits.
REQUESTS = (("a request the team accepted", ("accept", "--type", "story", "--team", "core")),
            ("a request that was abandoned", ("abandon", "--why", "the daily report already says it")),
            ("a request with a question", ("ask", "--question", "which month did you see it in?")),
            ("a request that waits for a triage", ()))
# `cq` with its event clock that many days back: a forecast reads the day of each past delivery.
SHIFTED = ("import datetime, runpy, sys; sys.path.insert(0, sys.argv[1]); from quenching.specs import activity; "
           "now, back = activity.now_utc, datetime.timedelta(days=int(sys.argv[3])); "
           "activity.now_utc = lambda: now() - back; "
           "sys.exit(runpy.run_path(sys.argv[2])['main'](sys.argv[4:]))")


# A hosted round: who the host says is asking, the store's name in the database, and where the seed reads its password.
PERSON = {"id": "ana", "name": "Ana Lima", "roles": ["po", "dev"]}
ACTIONS = "capture,prioritize,approve,plan,scope,assign,triage"
REPOSITORY, SECRET = "round/portal", "PORTAL_ROUND_DATABASE"


class Refusal(Exception):
    """What stops the round, said to the person."""


@contextlib.contextmanager
def _deferred():
    """A stop signal inside the block is taken when it ends. Raised inside `Popen` it would leave a child nobody owns,
    still writing into the store."""
    pending: list[int] = []
    handlers = {signum: signal.signal(signum, lambda taken, frame: pending.append(taken))
                for signum in STOPS if signal.getsignal(signum) not in (None, signal.SIG_IGN)}
    try:
        yield
    finally:
        for signum, handler in handlers.items():
            signal.signal(signum, handler)
        if pending:
            signal.raise_signal(pending[0])


def _run(cwd: Path, env: dict, *argv: str, stdin: str | None = None) -> str:
    # Never the caller's stdin: a child that reads it hangs while a harness keeps it open.
    source = {"stdin": subprocess.DEVNULL} if stdin is None else {"input": stdin}
    with _deferred():  # the whole command: a kill would leave its own children running
        done = subprocess.run(argv, cwd=cwd, env=env, **source, capture_output=True, text=True, encoding="utf-8")
    if done.returncode != 0:
        raise Refusal(f"`{' '.join(argv)}` failed:\n{done.stdout}{done.stderr}")
    return done.stdout


def _configure(project: Path, language: str, more: dict | None = None) -> None:
    """Write the configuration of the project in `language`, keeping the `specs` keys it has and adding `more`."""
    path = project / ".agents" / "quenching.json"
    held = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {
        "backend": "git", "specs": {"flow": {"minSamples": len(DELIVERED)}}}
    specs = {**held["specs"], **(more or {})}
    config = {"backend": "postgres" if "store" in specs else "git", "shared": {"portal": {"language": language}},
              "specs": specs}
    path.write_text(json.dumps(config), encoding="utf-8")


def _database(base: Path) -> tuple[subprocess.Popen, dict]:
    """A Postgres of this run with the shape of the store: `(process, {host, port, database, user, password})`."""
    folder = os.environ.get("QUENCHING_TEST_PG_BIN") or os.path.dirname(shutil.which("initdb") or "")
    if not folder:
        raise Refusal("a hosted round needs a Postgres: name the folder of its `initdb` in QUENCHING_TEST_PG_BIN")
    login = {"host": "127.0.0.1", "database": "postgres", "user": "postgres", "password": secrets.token_urlsafe(18)}
    env = {name: value for name, value in os.environ.items() if not name.startswith("PG")} | {"LC_ALL": "C"}
    word = base / "word"
    word.write_text(login["password"], encoding="utf-8")
    _run(base, env, os.path.join(folder, "initdb"), "-D", str(base / "data"), "-U", login["user"], "-A",
         "scram-sha-256", f"--pwfile={word}", "-E", "UTF8", "--locale=C", "-N")
    word.unlink()
    with socket.socket() as probe:
        probe.bind((login["host"], 0))
        login["port"] = probe.getsockname()[1]
    with open(base / "postgres.log", "wb") as log, _deferred():
        server = subprocess.Popen([os.path.join(folder, "postgres"), "-D", str(base / "data"), "-F", "-p",
                                   str(login["port"]), "-c", f"listen_addresses={login['host']}", "-c",
                                   "unix_socket_directories="], stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    try:
        psql = [os.path.join(folder, "psql"), "-X", "-q", "-v", "ON_ERROR_STOP=1", "-h", login["host"], "-p",
                str(login["port"]), "-U", login["user"], "-d", login["database"]]
        env |= {"PGPASSWORD": login["password"], "PGCLIENTENCODING": "UTF8"}
        for left in range(100, -1, -1):
            try:
                _run(base, env, *psql, "-c", "select 1")
                break
            except Refusal:
                if not left or server.poll() is not None:
                    raise
                time.sleep(0.1)
        for step in sorted(SHAPE.glob("*.sql")):
            _run(base, env, *psql, "-f", str(step))
        _run(base, env, *psql, "-c", f"insert into quenching.repository (name) values ('{REPOSITORY}')")
    except BaseException:
        server.terminate()
        server.wait()
        raise
    return server, login


def _new(project: Path, env: dict, title: str, *flags: str) -> str:
    said = _run(project, env, sys.executable, str(CQ), "specs", "new", re.sub(r"\W+", "-", title)[:40],
                "--title", title, "--json", *flags)
    return str(json.loads(said)["id"])


def _deliver(project: Path, env: dict, title: str, approved: int, done: int) -> str:
    """A spec approved `approved` days ago and archived as delivered `done` days ago."""
    ident = _new(project, env, title)
    headings = ("Problem", "Proposal", "Out of Scope", "Impact", "Validation", "Design",
                "Alternatives Considered", "Open Decisions", "Risks", "Tasks", "Outcome")
    bodies = {"Tasks": "### 1. Work\n\n- [x] 1.1 deliver it", "Outcome": "Delivered."}
    _run(project, env, sys.executable, str(CQ), "specs", "section", ident, ",".join(headings), "--write",
         stdin="".join(f"## {name}\n\n{bodies.get(name, '- none — a seeded spec')}\n\n" for name in headings))
    day = (datetime.date.today() - datetime.timedelta(days=approved)).isoformat()
    for back, verb in ((approved, ("record", ident, "approved", "--set", "by=session", "--set", f"date={day}")),
                       (done, ("promote", ident, "--outcome", "done"))):
        _run(project, env, sys.executable, "-c", SHIFTED, str(CQ.parent), str(CQ), str(back), "specs", *verb)
    return ident


def seed(base: Path, login: dict | None = None) -> tuple[Path, dict]:
    """A project whose specs store holds two open stories under one epic, a dated milestone, a step
    a few delivered specs, a request in each situation, a question, a decision and an open choice, and the environment that keeps the machine out of it.
    With the `login` of a database, the store is there."""
    (base / "gitconfig").write_text("[user]\n\tname = portal round\n\temail = round@example.invalid\n"
                                    "[init]\n\tdefaultBranch = main\n", encoding="utf-8")
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    env |= {"GIT_CONFIG_GLOBAL": str(base / "gitconfig"), "GIT_CONFIG_NOSYSTEM": "1",
            "XDG_CACHE_HOME": str(base / "cache"), "LOCALAPPDATA": str(base / "cache"),
            "QUENCHING_USER_CONFIG": str(base / "user.json")}
    project, origin = base / "project", base / "origin.git"
    _run(base, env, "git", "init", "--quiet", "--bare", str(origin))
    _run(base, env, "git", "clone", "--quiet", str(origin), str(project))
    (project / ".agents").mkdir()
    ahead = {days: (datetime.date.today() + datetime.timedelta(days=days)).isoformat() for days in (7, 30)}
    release = {"id": MILESTONE, "name": "the first release", "due": ahead[30]}
    if login:
        env |= {SECRET: login["password"]}
        if folder := os.environ.get("QUENCHING_TEST_PG_BIN"):
            env["PATH"] = folder + os.pathsep + env["PATH"]
        (base / "user.json").write_text(json.dumps({"specs": {"credential": {"postgres": {
            "source": "env", "user": login["user"], "env": SECRET}}}}), encoding="utf-8")
        where = {name: login[name] for name in ("host", "port", "database")}
        # The milestone is of the file: one written as an element is not read back from this store (spec 3403).
        _configure(project, LANGUAGES[0], {"store": {"postgres": {**where, "repository": REPOSITORY}},
                                           "people": [PERSON], "milestones": [release]})
    else:
        _configure(project, LANGUAGES[0])
    _run(project, env, "git", "add", ".agents")
    _run(project, env, "git", "commit", "--quiet", "-m", "Seed")
    _run(project, env, "git", "push", "--quiet", "origin", "HEAD")
    stories = [_new(project, env, title) for title in SPECS]
    epic = _new(project, env, EPIC, "--level", "epic")
    specs = [sys.executable, str(CQ), "specs"]
    for story in stories:
        _run(project, env, *specs, "link", "add", epic, story)
    if not login:
        _run(project, env, *specs, "milestone-set", MILESTONE, "--name", release["name"], "--due", release["due"])
    for story in stories:
        _run(project, env, *specs, "milestone", story, MILESTONE)
    # Born proposed when an agent runs the seed and open when a person does: both hold the story.
    _run(project, env, *specs, "step-set", STEP, "--name", "grant the access", "--depends-on",
         "the infrastructure area", "--add", stories[-1], "--due", ahead[7])
    shipped = [_deliver(project, env, *delivered) for delivered in DELIVERED]
    # One of them in production, so the follow-up page draws its release card.
    _run(project, env, *specs, "record", shipped[0], "released", "--set", f"date={datetime.date.today().isoformat()}")
    for key, value in (("specs.workItemTypes", {"story": {"name": "Story", "description": "A piece of value"},
                                             "defect": {"name": "Bug", "description": "Something broken"}}),
                       ("specs.teams", [{"id": "core", "name": "Core"}])):
        _run(project, env, sys.executable, str(CQ), "config", "set", key, json.dumps(value), "--layer", "branch")
    for title, triage in REQUESTS:
        said = _run(project, env, *specs, "request", "--today", "I copy the numbers by hand.", "--need",
                    "One button that exports them.", "--desired", ahead[30], "--json", "--", title)
        if triage:
            _run(project, env, *specs, "triage", str(json.loads(said)["id"]), *triage)
    # What Triagem lists beside the requests: a question, a decision and a choice a spec leaves open.
    _run(project, env, *specs, "note", stories[0], "--subject", "question", "--", "which format does the export take?")
    _run(project, env, *specs, "note", f"milestone:{MILESTONE}", "--subject", "decision", "--",
         "choose whether the release waits for the export")
    _run(project, env, *specs, "section", stories[1], "Open Decisions", "--write",
         stdin="## Open Decisions\n\n- One file for the year, or one for each month?\n")
    _run(project, env, sys.executable, str(CQ), "specs", "push")
    return project, env


def _ignore(signum, frame) -> None:
    """A stop signal during the cleanup: a handler, not `SIG_IGN`, so one already pending is taken too."""


def _hold() -> dict:
    """Make the stop signals do nothing, and give the handlers they had."""
    return {signum: signal.signal(signum, _ignore) for signum in STOPS if signal.getsignal(signum) is not None}


def _stop(signum, frame) -> None:
    """The first stop signal of a run: it ends the run as Ctrl-C does, and the ones after it wait."""
    _hold()
    raise KeyboardInterrupt


def _hosting(base: Path, project: Path, env: dict, login: dict, writes: str) -> tuple[Path, list[str], dict]:
    """`(folder, command, environment)` of the server of a host: a folder with `.agents/` alone, and the login in the
    variable that `cmd_host` takes away before anything reads it. Nobody's user layer is there."""
    app = base / "app"
    shutil.copytree(project / ".agents", app / ".agents")
    # A host is no agent's run: the page it serves has the button to approve that the policy gives the person.
    env = {**env, "QUENCHING_USER_CONFIG": str(base / "nobody.json"), "QUENCHING_AGENT": "0", SECRET: json.dumps(
        {name: login[name] for name in ("user", "password")})}
    return app, [sys.executable, str(Path(__file__).resolve()), "host", writes], env


@contextlib.contextmanager
def served(writes: str | None = None):
    """`(project, payload of cq portal serve)` over a fresh store; the server and the store go on exit. With `writes`,
    the server is a host's, over a Postgres that goes with them."""
    store = server = database = None
    try:
        with _deferred():
            store = tempfile.TemporaryDirectory(prefix="portal-round-", ignore_cleanup_errors=True)
        argv = [sys.executable, str(CQ), "portal", "serve", "--port", "0", "--json"]
        if writes is None:
            project, env = seed(Path(store.name))
        else:
            database, login = _database(Path(store.name))
            project, env = seed(Path(store.name), login)
            project, argv, env = _hosting(Path(store.name), project, env, login, writes)
        with _deferred():
            server = subprocess.Popen(argv,
                                      cwd=project, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                      text=True, encoding="utf-8")
        said = ""
        for line in server.stdout:
            said += line
            if line.rstrip() == "}":
                break
        payload = json.loads(said) if said.rstrip().endswith("}") else {}
        if not payload.get("url"):
            raise Refusal(f"`{' '.join(argv[1:])}` did not start:\n{said}")
        yield project, payload
    finally:
        handlers = _hold()
        try:
            if server:
                server.terminate()
                server.wait()
                server.stdout.close()
            if database:
                database.terminate()
                database.wait()
            if store:
                store.cleanup()
        finally:
            for signum, handler in handlers.items():
                signal.signal(signum, handler)


def cmd_host(args) -> int:
    """The process of a hosted round: the portal of this folder for `PERSON`, on a free port of the loopback."""
    sys.path.insert(0, str(CQ.parent))
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from quenching.portal import host
    login = json.loads(os.environ.pop(SECRET))
    writes = [name for name in args.writes.split(",") if name]

    class Handler(host.StrictHeaders, BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _answer(self) -> None:
            host.respond(self, self.command, portal.handle)

        do_GET = do_HEAD = do_POST = _answer

        def log_message(self, *args) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        person = host.Caller("round", person=PERSON["id"], writes=writes)
        portal = host.embed(os.getcwd(), lambda request: person, database=lambda: login, writes=writes, origin=url)
        print(json.dumps({"url": f"{url}/"}, indent=1), flush=True)
        with contextlib.suppress(KeyboardInterrupt):
            server.serve_forever()
    return 0


def _opened(args) -> str | None:
    """What `served` takes of `--hosted` and `--writes`."""
    if args.writes is not None and not args.hosted:
        raise Refusal("`--writes` is what a host opens: add `--hosted`")
    return (ACTIONS if args.writes is None else args.writes) if args.hosted else None


def cmd_serve(args) -> int:
    with served(_opened(args)) as (project, payload), contextlib.suppress(KeyboardInterrupt):
        print(f"project: {project}\nurl (opens once): {payload['url']}\nCtrl-C to stop and remove the store", flush=True)
        while True:  # a bare Event.wait() does not see Ctrl-C on Windows
            time.sleep(1)
    return 0


def _playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise Refusal("the playwright package is missing: run this through\n"
                      "  uv run --no-project --with playwright python scripts/portal_round.py round ...") from None
    return sync_playwright


def _launch(playwright, browser: str | None):
    try:
        return playwright.chromium.launch(**({"executable_path": browser} if browser else {}))
    except Exception as exc:  # playwright's own error class, not imported here
        raise Refusal(f"no browser could be launched: {str(exc).strip()}\n"
                      "Pass --browser <path of a Chromium>, or install the one this playwright asks for:\n"
                      "  uv run --no-project --with playwright playwright install chromium") from None


def _shot_name(route: str, theme: str, language: str, width: int) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", route).strip("-") or "home"
    return f"{slug}.{theme}.{language}.{width}.png"


def _widths(given: str) -> list[int]:
    return [int(width) for width in given.split(",")]


def _step(given: str) -> tuple[str, str, str]:
    verb, _, rest = given.partition(":")
    name, equals, value = rest.partition("=")
    if not name or (verb, equals) not in (("click", ""), ("fill", "=")):
        raise argparse.ArgumentTypeError(f"{given!r} is neither click:<data-test> nor fill:<data-test>=<value>")
    return verb, name, value


def _act(page, steps: list[tuple[str, str, str]]) -> list[str]:
    """Run the steps on the loaded page; the finding of the first one that cannot run, which ends them."""
    for verb, name, value in steps:
        target = page.locator(f'[data-test="{name}"]').first
        try:
            if verb == "click":
                target.click(timeout=STEP_MS)
            elif target.evaluate("element => element.tagName", timeout=STEP_MS) == "SELECT":
                target.select_option(value, timeout=STEP_MS)  # by the option's value or label
            else:
                target.fill(value, timeout=STEP_MS)
        except Exception as exc:  # playwright's own error classes, not imported here
            return [f"step {verb}:{name}: {str(exc).splitlines()[0]}"]
    if steps:
        page.wait_for_timeout(SETTLE_MS)
        page.evaluate("scrollTo(0, 0)")  # a click scrolls, and the full-page shot would show the sticky header midway
    return []


def cmd_round(args) -> int:
    sync_playwright = _playwright()
    out = Path(args.out).resolve()
    found = shots = 0
    with sync_playwright() as playwright:
        browser = _launch(playwright, args.browser)
        out.mkdir(parents=True, exist_ok=True)
        with served(_opened(args)) as (project, payload):
            context = browser.new_context()
            page = context.new_page()
            wrong: list[str] = []
            page.on("console", lambda m: m.type == "error" and wrong.append(f"console: {m.text}"))
            page.on("pageerror", lambda e: wrong.append(f"page: {e}"))
            page.on("response", lambda r: r.status >= 400 and wrong.append(f"HTTP {r.status}: {r.url}"))
            page.goto(payload["url"], wait_until="networkidle")  # trades the one-use nonce for the cookie
            home = payload["url"].split("?")[0]
            for language in LANGUAGES:
                _configure(project, language)
                for theme in THEMES:
                    page.emulate_media(color_scheme=theme)
                    for width in args.widths:
                        page.set_viewport_size({"width": width, "height": 900})
                        for route in args.routes:
                            page.goto("about:blank")  # a hash alone would not load the page again
                            wrong.clear()
                            page.goto(home + route, wait_until="networkidle")
                            wrong.extend(_act(page, args.steps))
                            over = page.evaluate("document.documentElement.scrollWidth - innerWidth")
                            if over > 0:
                                wrong.append(f"horizontal overflow: {over}px")
                            name = _shot_name(route, theme, language, width)
                            page.screenshot(path=str(out / name), full_page=True)
                            shots += 1
                            found += len(wrong)
                            for line in wrong:
                                print(f"{name}: {line}")
        browser.close()
    print(f"{shots} screenshots in {out}, {found} findings")
    return 1 if found else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    modes = parser.add_subparsers(dest="mode", required=True)
    serve = modes.add_parser("serve", help="seed a throwaway store and serve it, without a browser")
    serve.set_defaults(run=cmd_serve)
    around = modes.add_parser("round", help="open routes in both themes and languages at each width")
    around.add_argument("routes", nargs="+", help="hash routes, such as '#/' or '#/tarefas/board'")
    around.add_argument("--step", dest="steps", action="append", default=[], type=_step, metavar="STEP",
                        help="click:<data-test> or fill:<data-test>=<value> (a select too) before each shot; repeatable, in order")
    around.add_argument("--widths", default="1280,375", type=_widths, help="viewport widths (default: %(default)s)")
    around.add_argument("--out", default=str(ROOT / ".quenching" / "portal-round"), help="screenshot folder")
    around.add_argument("--browser", help="a Chromium to use instead of playwright's own")
    around.set_defaults(run=cmd_round)
    for mode in (serve, around):
        mode.add_argument("--hosted", action="store_true", help="the portal of a host, over a Postgres of this run")
        mode.add_argument("--writes", metavar="NAMES", help="what the host opens, by comma (default: every action; '' for none)")
    inner = modes.add_parser("host", help="the server process of --hosted, which starts it itself")
    inner.add_argument("writes")
    inner.set_defaults(run=cmd_host)
    args = parser.parse_args(argv)
    if argv is None:
        # A kill or a closed terminal still stops the server and drops the store. A signal already ignored stays
        # ignored (`nohup`), but for the kill.
        for signum in STOPS:
            if signum == signal.SIGTERM or signal.getsignal(signum) != signal.SIG_IGN:
                signal.signal(signum, _stop)
    try:
        return args.run(args)
    except Refusal as refusal:
        print(f"portal_round: {refusal}", file=sys.stderr)
        return 2
    finally:
        if argv is None:  # nothing is left to stop, and a late signal would change the exit code as Python shuts down
            for signum in STOPS:
                signal.signal(signum, signal.SIG_IGN)


if __name__ == "__main__":
    sys.exit(main())
