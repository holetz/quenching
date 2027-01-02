"""One statement to Postgres and its one answer, through a `psql` kept open from one to the next, and closed
after `Address.idle` seconds with no request.

Why `psql`, and what it costs, is ADR 0031 of quenching. A statement takes its values as parameters and
answers one `jsonb`, so one line. Each way it can fail has a refusal of its own, and a statement that was
sent and never answered is told apart from one that did nothing (`Unanswered`)."""
from __future__ import annotations

import contextlib
import json
import os
import queue
import re
import subprocess
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from quenching.common.tools import on_path
from quenching.specs.backends.base import BackendRefusal

OLDEST_PSQL = 16
CONNECT_TIMEOUT_S = 5
STATEMENT_TIMEOUT_S = 60
#: The statement undid itself because of another one, so sending it again is safe.
RETRY_STATES = ("40001", "40P01")
#: The server is there and is not taking work: it is starting, stopping or full.
_AWAY_STATES = ("08", "57P", "53300")
_AWAY_WORDS = ("starting up", "shutting down", "recovery mode", "not yet accepting", "too many clients",
               "remaining connection slots", "too many connections")
#: What `psql` says of a server that answered and turned the login away. libpq gives no code for it.
_TURNED_AWAY = ("FATAL:", "no password supplied", "does not support SSL", "certificate", "SSL error",
                "authentication", "invalid connection option", "invalid sslmode")
#: The phrases of ours that are said when `psql`'s own words are left out; `_not_connected` reads them too.
_PHRASES = (*_TURNED_AWAY, *_AWAY_WORDS, "does not exist", "permission denied", "Connection refused",
            "could not translate host name", "timeout expired")
_PREFIX = re.compile(r"^psql:(?:<stdin>:\d+:)? ?(?:error: )?")


@dataclass(frozen=True)
class Address:
    """Where the database is and who logs in. `options` are libpq's (`sslmode`, `sslrootcert`)."""
    host: str
    database: str
    user: str
    port: int = 5432
    password: str | None = field(default=None, repr=False)
    options: dict = field(default_factory=dict)
    psql: str = "psql"
    #: The top of the repository that names this database: no program in it is started.
    within: str | None = None
    #: `{part: "env:<NAME>"}` of the host, port, database and user read from a variable.
    named: dict = field(default_factory=dict)
    #: `() -> {user, password, options}` of a program that answers for the login itself, asked at each one.
    login: Callable[[], dict] | None = field(default=None, repr=False, compare=False)
    #: Seconds with no request after which the connection is closed; 0 keeps it open.
    idle: float = 0

    def logging_in(self) -> Address:
        """The address of one login. What a `login` answers is in this copy alone, which its caller drops."""
        return self if self.login is None else replace(self, login=None, **self.login())

    def shown(self, part: str):
        """How a message names `part`: as it was written, never what a variable holds."""
        return self.named.get(part, getattr(self, part))

    def chosen(self) -> list[str]:
        """The variables the repository chose, whose values no message may hold."""
        return [self.named[part] for part in ("host", "port", "database") if part in self.named]

    def __repr__(self) -> str:
        return "Address({}:{}/{} as {})".format(*(self.shown(p) for p in ("host", "port", "database", "user")))

    def conninfo(self) -> str:
        """libpq's connection text, which is in the process list: it never holds the password."""
        held = {"host": self.host, "port": self.port, "dbname": self.database, "user": self.user,
                "connect_timeout": CONNECT_TIMEOUT_S, "application_name": "cq", **self.options}
        return " ".join("{}='{}'".format(k, str(v).replace("\\", "\\\\").replace("'", "\\'"))
                        for k, v in held.items())

    def environment(self) -> dict[str, str]:
        """The child's environment: nothing of libpq's that the person has set, and the password."""
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PG", "PSQL"))
               # these replace the roots a remote login trusts; `rootCert` is the way for a private authority
               and k.upper() not in ("SSL_CERT_FILE", "SSL_CERT_DIR")}
        nowhere = os.path.join(os.devnull, "none")      # a path that cannot exist
        env.update(PGPASSFILE=nowhere, PGSERVICEFILE=nowhere, PGCLIENTENCODING="UTF8", LC_ALL="C")
        if self.password is not None:
            env["PGPASSWORD"] = self.password
        return env


def _refusal(code: str, message: str, **extra) -> dict:
    return {"code": code, "exit": 2, "message": message, **extra}


class Unanswered(BackendRefusal):
    """A statement was sent and no answer came, so nobody knows here whether it did its work."""

    heard = ""          # `psql`'s own words: read to tell failures apart, never shown


def quoted(value: str) -> str:
    """One value of `\\bind`, which ends at the end of its line."""
    for char, said in (("\\", "\\\\"), ("'", "\\'"), ("\n", "\\n"), ("\r", "\\r"), ("\t", "\\t")):
        value = value.replace(char, said)
    return f"'{value}'"


def _psql(named: str, within: str | None) -> str:
    """The `psql` to start: a bare name is searched in the absolute entries of PATH alone, as it gets the
    password or the token."""
    if found := named if os.path.isabs(named) else on_path(named, within=within):
        return found
    raise Psql._no_client(f"there is no `{named}` in an absolute folder of PATH outside the repository")


def run_script(address: Address, sql: str) -> None:
    """A whole script in one transaction, through a `psql` of its own: all of it happens or none of it."""
    argv = [_psql(address.psql, address.within), "-X", "-q", "-w", "-v", "ON_ERROR_STOP=1", "-v", "VERBOSITY=terse",
            "--single-transaction", "-f", "-", "-d", (at := address.logging_in()).conninfo()]
    try:
        done = subprocess.run(argv, input=sql.encode("utf-8"), capture_output=True, env=at.environment(),
                              timeout=STATEMENT_TIMEOUT_S * 2)
    except subprocess.TimeoutExpired:
        raise Unanswered(_refusal("sp-pg-unanswered", f"the database at {address.shown('host')} did not answer; ask "
                                  "`cq specs database status` what happened")) from None
    except OSError as cause:
        raise Psql._no_client(f"`{address.psql}` did not start ({cause.strerror or cause})") from None
    if done.returncode:
        raise BackendRefusal(_refusal("sp-pg-denied", "the database refused the script, and nothing of it was "
                                      f"kept: {Psql(at)._shown(done.stderr.decode('utf-8', 'replace'))}"))


class Psql:
    """The open `psql`. It starts at the first statement, and again after it ended or was closed as idle."""

    def __init__(self, address: Address, timeout: float = STATEMENT_TIMEOUT_S) -> None:
        self.address = address
        self.timeout = timeout
        self.statements = 0                     # how many were sent, for who measures a command
        self._role = address.user               # the role of the last login with a token
        self._child: subprocess.Popen | None = None
        self._said: queue.Queue = queue.Queue()
        self._errors: queue.Queue = queue.Queue()
        self._lock = threading.RLock()
        self._answered = 0.0                    # when the last answer ended
        self._timer: threading.Timer | None = None

    # -- what a caller asks ----------------------------------------------------- #
    def ask(self, sql: str, *values: str):
        """The answer of a statement that changes nothing. A connection that ended is opened once
        more."""
        with self._lock:
            again = self._child is not None     # an old connection may have ended while nobody used it
            try:
                return self.send(sql, *values)
            except Unanswered as lost:
                if again and not lost.err.get("timedOut"):
                    try:
                        return self.send(sql, *values)
                    except Unanswered as twice:
                        lost = twice
                raise BackendRefusal({**lost.err, "code": "sp-pg-unreachable"}) from None

    def send(self, sql: str, *values: str):
        """The answer of a statement, sent once. `Unanswered` when it may have run."""
        if any("\0" in value for value in values):
            raise BackendRefusal(_refusal("sp-pg-nul", "a text holds a NUL character, which Postgres "
                                          "cannot store; take it out and run the command again. Nothing was "
                                          "written"))
        bound = "".join(" " + quoted(value) for value in values)
        line = f"{' '.join(sql.split())} \\bind{bound} \\g\n".encode("utf-8")
        with self._lock:
            try:
                if self._child is None or self._child.poll() is not None:
                    self._start()
                self.statements += 1
                try:
                    lines, state, said = self._exchange(line, ":SQLSTATE", self.timeout)
                except BaseException:
                    self.close()            # whatever is still on the way belongs to this statement
                    raise
            finally:
                self._rest()
        if state != "00000":
            away = state.startswith(_AWAY_STATES)
            why = self._shown(said) or state
            if self.address.chosen():
                why = f"{why} (SQLSTATE {state})"
            if state == "42501" and (token := self.address.login) and hasattr(token, "grant_command"):
                why = f"{why}; who prepares the database runs `{token.grant_command(self._role)}`"
            raise BackendRefusal(_refusal(
                "sp-pg-unreachable" if away else "sp-pg-denied",
                f"the database refused the statement: {why}", sqlstate=state))
        return json.loads(lines[0]) if lines and lines[0] else None

    def close(self) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            child, self._child = self._child, None
            if child is None:
                return
            child.kill()
            child.wait()
            for stream in (child.stdin, child.stdout, child.stderr):
                try:
                    stream.close()
                except OSError:         # a half-written line nobody will read
                    pass

    def idle_after(self, seconds: float) -> None:
        """A running server was told another time with no request: it holds from now on."""
        with self._lock:
            if seconds == self.address.idle:
                return
            self.address = replace(self.address, idle=seconds)
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            self._rest()

    # -- when nobody asks --------------------------------------------------------- #
    def _rest(self) -> None:
        """A request ended, under the lock: the time with no request counts from here."""
        self._answered = time.monotonic()
        if self.address.idle > 0 and self._child is not None and self._timer is None:
            self._arm(self.address.idle)

    def _arm(self, seconds: float) -> None:
        timer = threading.Timer(seconds, self._expire)
        timer.daemon = True                     # no exit waits for it
        try:
            timer.start()
        except RuntimeError:                    # no thread left: the connection stays open
            return
        self._timer = timer

    def _expire(self) -> None:
        """The timer's thread. It raises and prints nothing: in the MCP server standard output is the protocol.
        The lock waits out a statement or a login, and what either left is judged by its own time."""
        with contextlib.suppress(Exception), self._lock:
            if self._timer is not threading.current_thread():
                return                          # cancelled too late
            self._timer = None
            left = self._answered + self.address.idle - time.monotonic()
            if left > 0:
                self._arm(left)
            else:
                self.close()

    # -- the child ---------------------------------------------------------------- #
    def _start(self) -> None:
        """Connected, or why not. A login of a database that suspends when idle (`wake_s`) is tried again while
        it wakes; nothing was sent yet, so trying again repeats no statement."""
        wake, began, pause = getattr(self.address.login, "wake_s", 0), time.monotonic(), 0.25
        while True:
            try:
                return self._connect()
            except BackendRefusal as refused:
                if not wake or refused.err["code"] != "sp-pg-unreachable" or getattr(refused, "settled", False):
                    raise
                waited = time.monotonic() - began
                if waited + pause >= wake:
                    raise BackendRefusal({**refused.err, "message":
                                          f"{refused.err['message']}. A database that was suspended did not wake in "
                                          f"{waited:.0f} s: run the command again"}) from None
            time.sleep(pause)
            pause = min(pause * 2, 3)

    def _connect(self) -> None:
        self.close()
        self._said, self._errors = queue.Queue(), queue.Queue()
        program = _psql(self.address.psql, self.address.within)          # before a token is asked for one that is not there
        at = self.address.logging_in()
        if hasattr(self.address.login, "role_missing"):
            self._role = at.user
        argv = [program, "-X", "-q", "-A", "-t", "-w", "-v", "VERBOSITY=terse", "-d",
                at.conninfo()]
        try:
            self._child = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                           stderr=subprocess.PIPE, env=at.environment())
        except OSError as cause:
            raise self._no_client(f"`{self.address.psql}` did not start ({cause.strerror or cause})") from None
        for stream, into in ((self._child.stdout, self._said), (self._child.stderr, self._errors)):
            threading.Thread(target=_drain, args=(stream, into), daemon=True).start()
        try:
            # Its own version, which it says only once it is connected.
            _, version, _ = self._exchange(b"", ":VERSION_NUM", CONNECT_TIMEOUT_S + 5)
        except Unanswered as lost:
            self.close()
            lost.err["message"] = self._masked(lost.err["message"], at.password)
            raise self._not_connected(lost, at.user) from None
        except BaseException:
            self.close()
            raise
        if not version.isdigit() or int(version) < OLDEST_PSQL * 10000:
            self.close()
            found = version[:-4] if version.isdigit() else "one that does not say its version"
            raise self._no_client(f"`{self.address.psql}` is version {found}")

    def _exchange(self, line: bytes, variable: str, timeout: float) -> tuple[list[str], str, str]:
        """`(the lines before the mark, what `variable` holds, the errors)` of one line of input."""
        child, mark = self._child, uuid.uuid4().hex
        until = time.monotonic() + timeout
        lines: list[str] = []
        try:
            child.stdin.write(line + f"\\echo {mark} {variable}\n\\warn {mark}\n".encode())
            child.stdin.flush()
        except OSError:
            pass                        # it ended; what it said before is read below
        while True:
            row = self._next(self._said, until)
            if row is None:
                raise self._lost(time.monotonic() >= until, timeout)
            if row.startswith(mark):
                break
            lines.append(row)
        said: list[str] = []
        while (error := self._next(self._errors, until)) not in (None, mark):
            said.append(error)
        return lines, row[len(mark):].strip(), "\n".join(said)

    @staticmethod
    def _next(source: queue.Queue, until: float) -> str | None:
        try:
            return source.get(timeout=max(0.0, until - time.monotonic()))
        except queue.Empty:
            return None

    def _lost(self, timed_out: bool, timeout: float) -> Unanswered:
        said: list[str] = []
        if not timed_out:
            while (error := self._next(self._errors, time.monotonic() + 2)) is not None:
                said.append(error)
        why = f"no answer in {timeout:g} s" if timed_out else self._shown("\n".join(said)) or "the connection ended"
        lost = Unanswered(_refusal("sp-pg-unanswered",
                                   f"the database at {self.address.shown('host')} gave no answer: {why}",
                                   **({"timedOut": True} if timed_out else {})))
        lost.heard = "\n".join(said)
        return lost

    def _masked(self, text: str, answered: str | None = None) -> str:
        """`text` without the password, or the token a login holds; no copy of either is kept here."""
        held = getattr(self.address.login, "held", None)
        for secret in (self.address.password, answered, held and held()):
            if secret:
                text = text.replace(secret, "***")
        return text

    def _not_connected(self, lost: Unanswered, user: str) -> BackendRefusal:
        said = lost.err["message"]
        token = self.address.login if hasattr(self.address.login, "role_missing") else None
        # What a login that waits for a database must not take for one that sleeps, where `psql` is certain.
        if token and "invalid when SSL support is not compiled in" in lost.heard:
            return self._no_client(f"`{self.address.psql}` was built with no SSL support, which this connection needs")
        _, unnamed, why = lost.heard.partition("could not translate host name")
        if token and unnamed and "temporary" not in why.lower():
            refused = BackendRefusal(_refusal(
                "sp-pg-unreachable", f"{said}. The host name does not resolve: check `specs.store.postgres.host` "
                "and your network; nothing was read or written, and nothing is queued"))
            refused.settled = True
            return refused
        denied = any(word in said for word in _TURNED_AWAY) and not any(word in said for word in _AWAY_WORDS)
        if denied:                  # the server answered: it is the login it turned away
            said = said.replace("gave no answer", "turned the login away", 1)
            if token:
                if "permission denied" in lost.heard:
                    command = token.grant_command(user)
                    return BackendRefusal(_refusal(
                        "sp-databricks-permission", f"{said}. The role has no permission on the database: who "
                        f"prepares it runs `{command}`; nothing was read or written", remedy=command))
                if "authentication failed" in lost.heard or ('role "' in lost.heard and "does not exist" in lost.heard):
                    code, way = token.role_missing(user)
                    return BackendRefusal(_refusal(code, f"{said}. {way}; nothing was read or written"))
            return BackendRefusal(_refusal(
                "sp-pg-denied", f"{said}. Check the user, the password, the database and the TLS "
                "options of the store; nothing was read or written"))
        return BackendRefusal(_refusal(
            "sp-pg-unreachable", f"{said}. Check that the server runs and that this machine "
            "reaches it, then run the command again; nothing was read or written, and nothing is queued"))

    @staticmethod
    def _no_client(found: str) -> BackendRefusal:
        return BackendRefusal(_refusal(
            "sp-pg-client", f"the Postgres store needs `psql` {OLDEST_PSQL} or later, and {found}. "
            f"Install the client: `sudo apt install postgresql-client-{OLDEST_PSQL}`, `brew install libpq`, or "
            "the PostgreSQL installer on Windows"))

    def _shown(self, said: str) -> str:
        """What `psql` said, in one line and without the password. Where the repository chose a variable the words
        are left out: they repeat a value cut short, resolved to an address or joined from two lines, which no
        replacement finds."""
        text = " ".join(_PREFIX.sub("", line).strip() for line in said.splitlines() if line.strip())
        if text and (chosen := self.address.chosen()):
            held = ", ".join(f"`{phrase}`" for phrase in _PHRASES if phrase in text)
            return (f"what `psql` said is left out, as it can repeat what {' and '.join(chosen)} holds"
                    + (f"; among its words: {held}" if held else ""))
        text = self._masked(text)
        if "user" in self.address.named:
            text = text.replace(self._role, self.address.named["user"])
        return text


def _drain(stream, into: queue.Queue) -> None:
    """Every line of one output, then None."""
    try:
        for line in stream:
            into.put(line.decode("utf-8", "replace").rstrip("\r\n"))
    except (OSError, ValueError):       # closed under the reader
        pass
    into.put(None)
