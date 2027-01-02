"""Twenty writers at once, a connection cut at its worst moment, a write that arrives late and a pooler in
transaction mode: nothing is lost, nothing is done twice and nothing is said that is not so."""
import json
import os
import statistics
import subprocess
import sys
import threading
import time
import unittest

import _postgres
from _store_cases import document

from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.pg_transport import Address
from quenching.specs.backends.postgres import PostgresBackend

WRITERS, TURNS = 20, 3
HERE = os.path.dirname(os.path.abspath(__file__))
RUN = "import sys, test_specs_pg_contention as test; test.writer(sys.argv[1])"
AT = "2027-01-01T12:00:00Z"
WRITE, ASK = "quenching.store_write(", "quenching.store_asked("


def opened(server: _postgres.Server, repository: str) -> PostgresBackend:
    return PostgresBackend(Address(server.host, server.database, server.user, server.port, server.password,
                                   psql=server.psql), repository)


def shared(text: str, name: str, turn: int) -> str:
    return text.replace(f"## {name}\n\n{turn - 1}\n", f"## {name}\n\n{turn}\n")


def writer(name: str) -> None:
    """One process: specs of its own, its section of spec 1 and a count that all of them add to."""
    at = json.loads(os.environ["QUENCHING_TEST_WRITER"])
    store = opened(_postgres.Server(**at["server"]), at["repository"])
    send, took, ids = store._send, [], []

    def timed(read, changes):
        began = time.perf_counter()
        try:
            return send(read, changes)
        finally:
            took.append(time.perf_counter() - began)
    store._send = timed
    for turn in range(1, TURNS + 1):
        ids.append(store.create_spec("plans", document(f"{name} {turn}")).rsplit("/", 1)[1])
        info = store.read_spec(1)[0]
        store.write_spec(info, shared(info["text"], name, turn))
        store.update_element("milestone", "m", lambda held, _: ({**held, "n": held["n"] + 1}, None))
    store.close()
    print(json.dumps({"ids": ids, "took": took}))


class Opened(unittest.TestCase):
    def setUp(self):
        self.server, self.repository = _postgres.server(), _postgres.repository()

    def open(self, server: _postgres.Server | None = None) -> PostgresBackend:
        store = opened(server or self.server, self.repository)
        self.addCleanup(store.close)
        return store


class Contention(Opened):
    def writers(self, server: _postgres.Server) -> list[float]:
        """Run them all at once, check what they left and answer how long each call of a write took."""
        names = [f"W{n}" for n in range(WRITERS)]
        store = self.open()
        store.create_spec("plans", document("Shared", more="".join(f"\n## {name}\n\n0\n" for name in names)))
        store.update_element("milestone", "m", lambda *_: ({"id": "m", "n": 0}, None))
        env = {**os.environ, "QUENCHING_TEST_WRITER": json.dumps({"server": vars(server),
                                                                 "repository": self.repository})}
        running = [subprocess.Popen([sys.executable, "-c", RUN, name], env=env, text=True, cwd=HERE,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE) for name in names]
        said = []
        for process in running:
            out, err = process.communicate(timeout=240)
            self.assertEqual(0, process.returncode, err[-2000:])
            said.append(json.loads(out.splitlines()[-1]))
        ids = [i for one in said for i in one["ids"]]
        self.assertEqual(WRITERS * TURNS, len(set(ids)))
        store = self.open()
        self.assertEqual(WRITERS * TURNS + 1, len(store.list_specs()))
        text = store.read_spec(1)[0]["text"]
        self.assertEqual([], [name for name in names if f"## {name}\n\n{TURNS}\n" not in text])
        self.assertEqual(WRITERS * TURNS, store.list_elements("milestone")[0][0]["n"])
        events = [event["kind"] for event in store.list_events()[0]]
        self.assertEqual(WRITERS * TURNS + 1, events.count("create"))
        self.assertEqual(WRITERS * TURNS, events.count("section"))
        return [t for one in said for t in one["took"]]

    def test_twenty_processes_lose_nothing_and_share_no_id(self):
        took = sorted(self.writers(self.server))
        print(f"\n{WRITERS} writers, {len(took)} calls of store_write: median {statistics.median(took) * 1000:.0f} ms, "
              f"p95 {took[int(len(took) * 0.95)] * 1000:.0f} ms, the wait for the others included")

    def test_a_pooler_in_transaction_mode_serves_them_too(self):
        pooler = _postgres.Pooler(self.server)
        self.addCleanup(pooler.close)
        store = self.open(pooler.server)
        self.assertGreater(len({store.psql.ask("select to_jsonb(pg_backend_pid())") for _ in range(6)}), 1)
        self.writers(pooler.server)

    def test_what_judges_the_newest_judges_it_again(self):
        """A revocation, which has to see the approval that came in meanwhile."""
        a, b = self.open(), self.open()
        a.create_spec("plans", document("One"))
        send, seen = a._send, []

        def late(read, changes):
            if len(seen) == 1:
                b.write_spec_now(1, lambda info: info["text"].replace("---\n\n# One", "approved: {by: x}\n---\n\n# One"))
            return send(read, changes)
        a._send = late

        def revoke(info):
            seen.append("approved" in info["frontmatter"])
            return info["text"].replace("---\n\n# One", "revoked: {reason: r}\n---\n\n# One")
        a.write_spec_now(1, revoke)
        self.assertEqual([False, True], seen)
        self.assertEqual({"approved", "revoked"}, {"approved", "revoked"} & set(b.read_spec(1)[0]["frontmatter"]))


class Reservation(Opened):
    """The number of a new spec, while another writer holds the repository's row."""

    def reserve(self, setting: str | None = None, value: str = "") -> tuple:
        store = self.open()
        if setting:
            store.psql.send(f"select to_jsonb(set_config('{setting}', '{value}', false))")
        holder = threading.Thread(target=self.server.run, args=(
            "begin; update quenching.repository set next_id = next_id + 1 where name = "
            f"{_postgres.literal(self.repository)}; select pg_sleep(1); commit;",))
        holder.start()
        self.addCleanup(holder.join)
        for _ in range(200):
            if self.server.ask("select count(*) from pg_stat_activity where datname = current_database() "
                               "and wait_event = 'PgSleep'") != "0":
                break
            time.sleep(0.01)
        return store._reserve()

    def test_a_beaten_reservation_is_made_again(self):
        self.assertEqual((2, None), self.reserve("default_transaction_isolation", "repeatable read"))

    def test_a_reservation_waits_for_the_other_one(self):
        self.assertEqual((2, None), self.reserve())

    def test_a_refusal_that_no_retry_mends_is_said(self):
        with self.assertRaises(BackendRefusal) as caught:
            self.reserve("default_transaction_read_only", "on")
        self.assertEqual(("sp-pg-denied", "25006"), (caught.exception.err["code"], caught.exception.err["sqlstate"]))


class CutConnection(Opened):
    def setUp(self):
        super().setUp()
        self.cut = _postgres.Cut(self.server)
        self.addCleanup(self.cut.close)
        self.store = self.open(self.cut.server)
        self.store.create_spec("plans", document("One"))

    def write(self) -> None:
        """A write that would show if it were done twice."""
        self.store.append_log("notes", AT, lambda writer: [{"id": "n"}])

    def lines(self) -> int:
        return len("".join(self.open().read_log("notes")).splitlines())

    def test_a_write_that_landed_is_never_called_lost(self):
        self.cut.plan = [(WRITE, "unheard")]
        self.write()
        self.assertEqual(([], 1), (self.cut.plan, self.lines()))

    def test_a_write_that_did_not_land_is_sent_again_and_lands_once(self):
        self.cut.plan = [(WRITE, "lost")]
        self.write()
        self.assertEqual(([], 1), (self.cut.plan, self.lines()))

    def test_a_write_that_arrives_late_does_nothing(self):
        self.cut.plan = [(WRITE, "late")]
        self.write()
        self.assertEqual(1, self.lines())
        self.cut.release.set()
        self.assertIn(b'"void": true', self.cut.answers.get(timeout=30))
        self.assertEqual(1, self.lines())

    def test_with_no_answer_at_all_nobody_says_what_became_of_it(self):
        for how, landed in (("unheard", 1), ("lost", 1)):
            with self.subTest(how):
                self.cut.plan = [(WRITE, how), (ASK, "lost"), (ASK, "lost")]
                with self.assertRaises(BackendRefusal) as caught:
                    self.write()
                self.assertEqual(("sp-pg-unanswered", "unanswered"), (caught.exception.err["code"], caught.exception.kind))
                self.assertIn("not known", caught.exception.err["message"])
                self.assertEqual(landed, self.lines())
        self.write()                    # by hand it is a new write
        self.assertEqual(2, self.lines())

    def test_a_number_whose_answer_was_lost_is_skipped(self):
        self.cut.plan = [("set next_id = next_id + 1", "unheard")]
        self.assertTrue(self.store.create_spec("plans", document("Two")).endswith("/3.md"))
        self.assertEqual([1, 3], [row["id"] for row in self.store.list_specs()])


if __name__ == "__main__":
    unittest.main()
