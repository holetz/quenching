"""Contract: `/quenching-git push` shows the spec store it will send, and the lease path says it did not."""

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]


def body():
    path = ROOT / "quenching/skills/quenching-git/references/push.md"
    return re.sub(r"\s+", " ", path.read_text(encoding="utf-8"))


class PushProseTests(unittest.TestCase):
    def test_confirmation_shows_the_pending_store_and_its_destination(self):
        text = body()
        self.assertIn('specs_read(verb="status", spec=<any spec id>)', text)
        self.assertIn("always `origin`", text)
        self.assertIn("`pending` null shows nothing", text)

    def test_invariant_allows_the_confirmed_store_and_nothing_else(self):
        text = body()
        self.assertIn("plus the spec store to `origin` when the normal push's confirmation showed it; nothing else", text)

    def test_lease_path_says_the_store_was_not_sent(self):
        text = body()
        self.assertIn("A lease push does not send the store", text)
        self.assertIn('name `specs_external(verb="push")` as a separate step, without running it', text)


if __name__ == "__main__":
    unittest.main()
