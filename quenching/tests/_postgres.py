"""A Postgres for the tests: the one of `QUENCHING_TEST_PG`, or a private server of this process.

`QUENCHING_TEST_PG` is an address, `postgresql://user:password@host:port/database`, of a role that may
create databases. `QUENCHING_TEST_PG_BIN` is a folder with `initdb`, `postgres` and `psql`. With neither,
the tests that ask for a server skip, and fail when `QUENCHING_TEST_PG_REQUIRED` is `1`.

Each process gets a database of its own with the shape of the store, and each store in it a repository of
its own, so two tests never share a row."""
from __future__ import annotations

import atexit
import base64
import contextlib
import hashlib
import hmac
import os
import pathlib
import queue
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
import unittest
import uuid
from dataclasses import dataclass, replace
from urllib.parse import unquote, urlsplit

import _paths  # noqa: F401

SHAPE = pathlib.Path(__file__).resolve().parent.parent / "assets" / "specs" / "postgres"
PASSWORD = "private-to-this-run"


@dataclass(frozen=True)
class Server:
    host: str
    port: int
    user: str
    password: str
    database: str
    psql: str

    def run(self, sql: str, check: bool = True) -> subprocess.CompletedProcess:
        """`sql` through a `psql` of its own, which shares nothing with the transport under test."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
        env.update(PGPASSWORD=self.password, PGCLIENTENCODING="UTF8", LC_ALL="C")
        done = subprocess.run([self.psql, "-X", "-q", "-A", "-t", "-v", "ON_ERROR_STOP=1", "-f", "-", "-d",
                               f"host={self.host} port={self.port} user={self.user} dbname={self.database}"],
                              input=sql.encode(), capture_output=True, env=env, timeout=120)
        if check and done.returncode:
            raise AssertionError(done.stderr.decode("utf-8", "replace"))
        return done

    def ask(self, sql: str) -> str:
        return self.run(sql).stdout.decode().rstrip("\n")


def literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _private(folder: str) -> Server:
    """A server of this process, over the loopback, which ends with it."""
    top = tempfile.mkdtemp(prefix="quenching-pg-")
    data, secret = os.path.join(top, "data"), os.path.join(top, "password")
    pathlib.Path(secret).write_text(PASSWORD, encoding="utf-8")
    subprocess.run([os.path.join(folder, "initdb"), "-D", data, "-U", "postgres", "-A", "scram-sha-256",
                    f"--pwfile={secret}", "-E", "UTF8", "--locale=C", "-N"],
                   check=True, capture_output=True)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    log = open(os.path.join(top, "log"), "wb")
    process = subprocess.Popen([os.path.join(folder, "postgres"), "-D", data, "-F", "-p", str(port),
                                "-c", "listen_addresses=127.0.0.1", "-c", "unix_socket_directories="],
                               stdout=log, stderr=log)

    def stop():
        process.terminate()         # a fast stop waits for the connections this process still holds
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        log.close()
        shutil.rmtree(top, True)

    atexit.register(stop)
    server = Server("127.0.0.1", port, "postgres", PASSWORD, "postgres", os.path.join(folder, "psql"))
    for _ in range(200):
        if server.run("select 1", check=False).returncode == 0:
            return server
        time.sleep(0.05)
    raise AssertionError(pathlib.Path(top, "log").read_text(encoding="utf-8", errors="replace"))


def _declared() -> Server | None:
    address, folder = os.environ.get("QUENCHING_TEST_PG"), os.environ.get("QUENCHING_TEST_PG_BIN")
    if address:
        at = urlsplit(address)
        psql = os.path.join(folder, "psql") if folder else shutil.which("psql") or "psql"
        return Server(at.hostname, at.port or 5432, unquote(at.username or "postgres"),
                      unquote(at.password or ""), at.path.lstrip("/") or "postgres", psql)
    return _private(folder) if folder else None


_held: dict[str, Server] = {}


def server() -> Server:
    """The database of this process, with the shape loaded; skips the test when there is no server."""
    if "own" not in _held:
        declared = _declared()
        if declared is None:
            said = "no Postgres: set QUENCHING_TEST_PG or QUENCHING_TEST_PG_BIN"
            if os.environ.get("QUENCHING_TEST_PG_REQUIRED") == "1":
                raise AssertionError(said)
            raise unittest.SkipTest(said)
        name = f"quenching_{uuid.uuid4().hex[:12]}"
        declared.run(f"create database {name} encoding 'UTF8' template template0")
        atexit.register(declared.run, f"drop database if exists {name} with (force)", False)
        own = replace(declared, database=name)
        for step in sorted(SHAPE.glob("*.sql")):
            own.run(step.read_text(encoding="utf-8"))
        _held["own"] = own
    return _held["own"]


def repository() -> str:
    """A new empty repository in that database."""
    name = f"r-{uuid.uuid4().hex[:12]}"
    server().run(f"insert into quenching.repository (name) values ({literal(name)})")
    return name


# -- what stands between `psql` and the server ------------------------------------ #
def _message(kind: bytes, body: bytes) -> bytes:
    return kind + struct.pack("!i", len(body) + 4) + body


class Wire:
    """One connection of Postgres's protocol, a message at a time."""

    def __init__(self, link: socket.socket) -> None:
        self.link = link
        self.source = link.makefile("rb")

    def read(self) -> bytes:
        """The next message whole; `EOFError` at the end."""
        head = self.source.read(5)
        if len(head) < 5:
            raise EOFError
        return head + self.source.read(struct.unpack("!i", head[1:])[0] - 4)

    def startup(self) -> bytes:
        """What a client says first, after it was told that there is no encryption here."""
        while True:
            head = self.source.read(4)
            if len(head) < 4:
                raise EOFError
            body = self.source.read(struct.unpack("!i", head)[0] - 4)
            if struct.unpack("!i", body[:4])[0] not in (80877103, 80877104):
                return head + body
            self.send(b"N")

    def send(self, data: bytes) -> None:
        self.link.sendall(data)

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self.link.shutdown(socket.SHUT_RDWR)
        self.link.close()


class _Between:
    """Listens on the loopback and answers each client in a thread of its own."""

    def __init__(self, at: Server) -> None:
        self.at = at
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.server = replace(at, host="127.0.0.1", port=self.listener.getsockname()[1])
        self.wires: list[Wire] = []
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        with contextlib.suppress(OSError):
            while True:
                client = self._wire(self.listener.accept()[0])
                threading.Thread(target=self._quietly, args=(self.serve, client), daemon=True).start()

    def _wire(self, link: socket.socket) -> Wire:
        self.wires.append(Wire(link))
        return self.wires[-1]

    @staticmethod
    def _quietly(call, *given) -> None:
        with contextlib.suppress(OSError, EOFError, ValueError):
            call(*given)

    def connected(self) -> Wire:
        return self._wire(socket.create_connection((self.at.host, self.at.port)))

    def serve(self, client: Wire) -> None:
        raise NotImplementedError

    def close(self) -> None:
        self.listener.close()
        for wire in self.wires:
            wire.close()


class Cut(_Between):
    """Passes everything on, and cuts the connection at a statement that `plan` names.

    `plan` is `[(text of the statement, how)]`, each used once, in order: `lost`, it never reaches the server;
    `unheard`, the server does it and nobody hears the answer; `late`, it reaches the server only at `release`,
    whose answer goes to `answers`."""

    def __init__(self, at: Server) -> None:
        super().__init__(at)
        self.plan: list[tuple[str, str]] = []
        self.release = threading.Event()
        self.answers: queue.Queue = queue.Queue()

    def serve(self, client: Wire) -> None:
        server = self.connected()
        server.send(client.startup())
        threading.Thread(target=self._quietly, args=(self._back, client, server), daemon=True).start()
        try:
            while True:
                message = client.read()
                if self.plan and message[:1] == b"P" and self.plan[0][0].encode() in message:
                    while message[-5:] != b"S\0\0\0\4":          # the whole statement, up to its Sync
                        message += client.read()
                    return self._cut(self.plan.pop(0)[1], client, server, message)
                server.send(message)
        finally:
            client.close()

    def _back(self, client: Wire, server: Wire) -> None:
        said = b""
        while True:
            message = server.read()
            if getattr(server, "deaf", False):
                said += message
                if message[:1] == b"Z":
                    client.close()
                    self.answers.put(said)
            else:
                client.send(message)

    def _cut(self, how: str, client: Wire, server: Wire, statement: bytes) -> None:
        server.deaf = True
        if how == "lost":
            server.close()
        elif how == "unheard":
            server.send(statement)
            self.answers.put(self.answers.get(timeout=30))
        else:
            client.close()
            self.release.wait(60)
            server.send(statement)


class Pooler(_Between):
    """A pooler in transaction mode: a few logins of its own, and each transaction of a client goes to
    whichever is free. So nothing a session would hold is there at the next statement."""

    def __init__(self, at: Server, logins: int = 3) -> None:
        super().__init__(at)
        self.free: queue.Queue = queue.Queue()
        for _ in range(logins):
            self.free.put(self._login())

    def serve(self, client: Wire) -> None:
        client.startup()
        status = b"".join(_message(b"S", name + b"\0" + value + b"\0") for name, value in (
            (b"server_version", b"16.0"), (b"client_encoding", b"UTF8"), (b"standard_conforming_strings", b"on")))
        client.send(_message(b"R", struct.pack("!i", 0)) + status + _message(b"K", bytes(8)) + _message(b"Z", b"I"))
        while True:
            message = client.read()
            if message[:1] == b"X":
                return client.close()
            while message[-5:] != b"S\0\0\0\4" and message[:1] != b"Q":
                message += client.read()
            server = self.free.get(timeout=60)
            server.send(message)
            while True:
                answer = server.read()
                client.send(answer)
                if answer[:1] == b"Z":
                    break
            self.free.put(server)

    def _login(self) -> Wire:
        """A session of its own, by the password (SCRAM) or by none."""
        wire = self.connected()
        names = b"".join(part.encode() + b"\0" for part in ("user", self.at.user, "database", self.at.database))
        body = struct.pack("!i", 196608) + names + b"\0"
        wire.send(struct.pack("!i", len(body) + 4) + body)
        first, signed = "n=,r=" + uuid.uuid4().hex, b""
        while (message := wire.read())[:1] != b"Z":
            step = struct.unpack("!i", message[5:9])[0] if message[:1] == b"R" else 0
            if message[:1] == b"E":
                raise AssertionError(message[5:].replace(b"\0", b" ").decode())
            if step == 10:
                said = ("n,," + first).encode()
                wire.send(_message(b"p", b"SCRAM-SHA-256\0" + struct.pack("!i", len(said)) + said))
            elif step == 11:
                asked = message[9:].decode()
                held = dict(part.split("=", 1) for part in asked.split(","))
                salted = hashlib.pbkdf2_hmac("sha256", self.at.password.encode(), base64.b64decode(held["s"]),
                                             int(held["i"]))
                key = hmac.digest(salted, b"Client Key", "sha256")
                last = "c=biws,r=" + held["r"]
                signed = hmac.digest(hashlib.sha256(key).digest(), f"{first},{asked},{last}".encode(), "sha256")
                proof = base64.b64encode(bytes(a ^ b for a, b in zip(key, signed))).decode()
                wire.send(_message(b"p", f"{last},p={proof}".encode()))
        return wire
