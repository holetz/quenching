"""A Postgres for the tests: the one of `QUENCHING_TEST_PG`, or a private server of this process.

`QUENCHING_TEST_PG` is an address, `postgresql://user:password@host:port/database`, of a role that may
create databases. `QUENCHING_TEST_PG_BIN` is a folder with `initdb`, `postgres` and `psql`. With neither,
the tests that ask for a server skip, and fail when `QUENCHING_TEST_PG_REQUIRED` is `1`.

Each process gets a database of its own with the shape of the store, and each store in it a repository of
its own, so two tests never share a row."""
from __future__ import annotations

import atexit
import os
import pathlib
import shutil
import socket
import subprocess
import tempfile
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
