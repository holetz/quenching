"""No message shows what a variable holds when the repository chose the variable (finding 20270101-36e4221c).

The repository names the host, the port and the database, and may read each from `env:<NAME>`: a clone could
name any variable of the person. The messages show the name."""
import json
import os
import unittest

import _paths  # noqa: F401
from _pg_repo import PgRepo

from quenching.specs.backends.pg_transport import Address

HELD = "QUENCHING_TEST_HELD"
#: Longer than the 63 bytes Postgres keeps of a name, so the server repeats a part of it.
LONG = "held-value-" + "9f3ac1d7b2e4" * 8


class EnvMasked(PgRepo):
    COMMANDS = (("specs", "list"), ("specs", "database", "status"), ("specs", "database", "prepare"),
                ("specs", "database", "prepare", "--write"), ("specs", "doctor"), ("specs", "new", "Nada"),
                ("git", "preflight"), ("config", "check"))

    def said(self, *values: str) -> str:
        """Everything every command says, `--json` and not, checked to hold no part of `values`."""
        heard = []
        for argv in self.COMMANDS:
            for extra in ((), ("--json",)):
                done = self.raw(*argv, *extra)
                text = done.stdout + done.stderr
                for value in values:
                    for part in {value, value[:12]}:
                        self.assertNotIn(part, text, (argv, extra))
                heard.append(text)
        return "".join(heard)

    def person(self, **credential) -> None:
        entry = {"source": "env", "user": self.server.user, "env": "QUENCHING_TEST_PG_SECRET", **credential}
        (self.top / "user.json").write_text(json.dumps({"specs": {"credential": {"postgres": entry}}}),
                                            encoding="utf-8")

    def test_a_database_read_from_a_variable_is_not_repeated_by_the_server(self):
        os.environ[HELD] = LONG
        self.declare(database=f"env:{HELD}")
        said = self.said(LONG)
        self.assertIn(f"env:{HELD}", said)
        self.assertIn("is left out", said)
        self.assertIn("does not exist", said)

    def test_a_database_of_two_lines_is_not_repeated(self):
        os.environ[HELD] = "first-half-of-a-key\nsecond-half-of-a-key"
        self.declare(database=f"env:{HELD}")
        self.said("first-half-of-a-key", "second-half-of-a-key")

    def test_a_host_the_credential_does_not_serve_is_shown_by_its_variable(self):
        os.environ[HELD] = "tok-77aa41c09e.invalid"
        self.declare(host=f"env:{HELD}")
        self.said(os.environ[HELD])
        code, refusal = self.cq("specs", "list")
        self.assertEqual((2, "sp-credential-host"), (code, refusal["code"]), refusal)
        self.assertEqual(f"env:{HELD}", refusal["host"])
        self.assertIn(f'["env:{HELD}"]', refusal["remedy"])

    def test_a_host_the_credential_serves_is_still_shown_by_its_variable(self):
        os.environ[HELD] = "tok-77aa41c09e.invalid"
        self.person(host=[f"env:{HELD}"])
        self.declare(host=f"env:{HELD}")
        # `served` repeats what the person wrote, and this command is refused by no credential.
        self.assertIn(f"env:{HELD}", self.said(os.environ[HELD]))

    def test_a_name_added_from_the_refusal_is_not_resolved_in_the_next_one(self):
        os.environ[HELD] = "tok-77aa41c09e.invalid"
        self.person(host=[f"env:{HELD}"])               # what a person wrote by running the command
        self.declare(host="evil.example.net")
        self.said(os.environ[HELD])

    def test_a_port_read_from_a_variable_is_not_shown_when_nothing_answers(self):
        os.environ.update({HELD: "1", "QUENCHING_TEST_NAMED": self.server.host})
        self.declare(host="env:QUENCHING_TEST_NAMED", port=f"env:{HELD}")
        code, refusal = self.cq("specs", "list")
        self.assertEqual((2, "sp-pg-unreachable"), (code, refusal["code"]), refusal)
        self.assertIn(f"env:{HELD}", refusal["message"])
        self.assertNotIn("port 1 ", refusal["message"])
        self.assertNotIn(self.server.host, refusal["message"])

    def test_status_and_doctor_of_a_store_that_answers_show_the_names(self):
        os.environ.update({HELD: self.server.database, "QUENCHING_TEST_ROLE": self.server.user})
        self.person(user="env:QUENCHING_TEST_ROLE")
        self.declare(host="env:QUENCHING_TEST_NAMED", database=f"env:{HELD}")
        os.environ["QUENCHING_TEST_NAMED"] = self.server.host
        _, status = self.cq("specs", "database", "status")
        self.assertEqual({"host": "env:QUENCHING_TEST_NAMED", "port": self.server.port,
                          "database": f"env:{HELD}"},
                         {k: status["address"][k] for k in ("host", "port", "database")}, status)
        self.assertEqual("env:QUENCHING_TEST_ROLE", status["user"])
        doctor = self.raw("specs", "doctor", "--json").stdout
        self.assertIn(f"env:QUENCHING_TEST_NAMED:{self.server.port}/env:{HELD} answers as "
                      "env:QUENCHING_TEST_ROLE", doctor)

    def test_a_value_that_is_no_text_is_refused_without_a_part_of_it(self):
        os.environ[HELD] = "ab\udcff"
        self.declare(database=f"env:{HELD}")
        code, refusal = self.cq("specs", "list")
        self.assertEqual((2, "sp-store-invalid"), (code, refusal["code"]), refusal)
        self.assertNotIn("udcff", refusal["message"])

    def test_an_address_written_in_the_file_keeps_the_words_of_psql(self):
        self.declare(database="nowhere_at_all")
        _, refusal = self.cq("specs", "list")
        self.assertIn('database "nowhere_at_all" does not exist', refusal["message"])

    def test_the_representation_of_an_address_holds_no_value(self):
        address = Address("held.invalid", "db", "ana", 5432, "pw", named={"host": "env:H"})
        self.assertNotIn("held.invalid", repr(address))
        self.assertIn("env:H", repr(address))


if __name__ == "__main__":
    unittest.main()
