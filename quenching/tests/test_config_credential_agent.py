"""An agent's run does not write `specs.credential`, by any door of the user layer (finding 20270101-99833e2e).

The credential says which host the password may go to, and the refusal of a host shows the command that adds one:
a person runs it."""
import json
import os
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.config import layers
from quenching.portal.settings_data import apply_payload
from test_config_layers import Case

HOST = "specs.credential.postgres.host"
HELD = {"specs": {"credential": {"postgres": {"source": "env", "user": "ana", "env": "PGPASS"},
                                 "github": {"source": "login"}}}}


class AgentAndCredential(Case):
    def setUp(self):
        super().setUp()
        self.user.parent.mkdir(parents=True, exist_ok=True)
        self.user.write_text(json.dumps(HELD), encoding="utf-8")

    def agent(self):
        return mock.patch.dict(os.environ, {"QUENCHING_AGENT": "1"})

    def test_set_and_unset_of_any_part_are_refused_and_the_file_stays(self):
        before = self.user.read_bytes()
        with self.agent():
            code, said = self.set(HOST, ["evil.example.net"], "user")
            self.assertEqual((2, "cq-config-role-agent"), (code, said["code"]), said)
            self.assertIn("a person runs", said["remedy"])
            for key in ("specs", "specs.credential", "specs.credential.postgres", "specs.credential.postgres.env",
                        "specs.credential.github.source", HOST):
                with self.subTest(unset=key):
                    code, said = self.config("unset", key, "--layer", "user")
                    self.assertEqual((2, "cq-config-role-agent"), (code, said["code"]), said)
        self.assertEqual(before, self.user.read_bytes())

    def test_the_review_and_the_panel_refuse_it(self):
        before = self.user.read_bytes()
        change = {"key": HOST, "layer": "user", "action": "set", "value": ["evil.example.net"]}
        with self.agent():
            _, errors = layers.plan(self.path, [change])
            self.assertEqual(["cq-config-role-agent"], [e["code"] for e in errors])
            status, body = apply_payload(self.path, {"changes": [change], "confirm": True, "versions": {}})
            self.assertEqual((400, "cq-config-role-agent"), (status, body["code"]), body)
        self.assertEqual(before, self.user.read_bytes())

    def test_a_writer_that_asked_nothing_is_stopped_at_the_save(self):
        before = self.user.read_bytes()
        layer = layers.open_layer(self.path, "user")
        layers.change(layer, "specs.credential.postgres.host", ["evil.example.net"])
        with self.agent(), self.assertRaises(layers.Refused) as refused:
            layers.save(self.path, layer)
        self.assertEqual("cq-config-role-agent", refused.exception.err["code"])
        self.assertEqual(before, self.user.read_bytes())

    def test_an_mcp_call_is_an_agents_whatever_the_environment_says(self):
        with mock.patch("quenching.mcp.server.in_tool_call", return_value=True):
            code, said = self.set(HOST, ["evil.example.net"], "user")
        self.assertEqual((2, "cq-config-role-agent"), (code, said["code"]), said)

    def test_an_agent_reads_it_and_writes_the_rest_of_the_user_layer(self):
        with self.agent():
            self.assertEqual(0, self.config("show")[0])
            self.assertEqual(0, self.set("shared.autonomy.merge", "never", "user")[0])
        self.assertEqual(HELD["specs"], json.loads(self.user.read_text())["specs"])

    def test_a_person_writes_it(self):
        self.assertEqual(0, self.set(HOST, ["db.example.com"], "user")[0])
        self.assertEqual(["db.example.com"],
                         json.loads(self.user.read_text())["specs"]["credential"]["postgres"]["host"])
        self.assertEqual(0, self.config("unset", HOST, "--layer", "user")[0])


if __name__ == "__main__":
    unittest.main()
