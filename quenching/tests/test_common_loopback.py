"""The loopback rules shared by every local server (`quenching.common.loopback`)."""
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.loopback import bind_refusal, is_loopback


class Loopback(unittest.TestCase):
    def test_only_loopback_names_and_addresses_pass(self):
        for host in ("localhost", "127.0.0.1", "127.0.0.2", "::1"):
            with self.subTest(host=host):
                self.assertTrue(is_loopback(host))
        for host in ("0.0.0.0", "192.168.1.5", "::", "example.com", ""):
            with self.subTest(host=host):
                self.assertFalse(is_loopback(host))

    def test_a_failed_bind_is_a_refusal_naming_the_port_and_the_way_out(self):
        refusal = bind_refusal("127.0.0.1", 8080, OSError(98, "Address already in use"))
        self.assertEqual((refusal["code"], refusal["exit"], refusal["port"]),
                         ("sp-serve-bind", 2, 8080))
        self.assertIn("Address already in use", refusal["message"])
        self.assertIn("--port", refusal["message"])

    def test_the_servers_read_the_same_rules(self):
        from quenching.portal import server
        from quenching.specs.commands import sync
        for module in (server, sync):
            with self.subTest(module=module.__name__):
                self.assertIs(module.is_loopback, is_loopback)
                self.assertIs(module.bind_refusal, bind_refusal)


if __name__ == "__main__":
    unittest.main()
