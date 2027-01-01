"""`cq specs doctor` names what an older `cq` wrote to the branch after its specs moved."""
import unittest

import _paths  # noqa: F401
from _move_repo import MoveRepo


class LateWrites(MoveRepo):
    def found(self) -> dict | None:
        said = self.here("doctor")[1]
        codes = {finding["code"]: finding for finding in said["findings"]}
        self.assertNotIn("sp-store-branch-unmarked", codes)
        return codes.get("sp-store-late-writes")

    def write(self, **files) -> None:
        """As a `cq` that does not know the mark writes: over it, and leaving it there."""
        with self.opened("git") as store:
            held = store.read_whole()
            self.assertTrue(store.put_once(held, held.mark, {**held.files, **files}))

    def test_only_what_was_written_after_the_move_is_named(self):
        self.move("postgres", "--write")
        self.assertIsNone(self.found())
        self.ok("specs", "discover", "1", "decision: in the database")
        self.assertIsNone(self.found(), "a write on the new store is no late write")
        self.write(**{"specs/.next-id": b"40\n"})
        self.assertIsNone(self.found(), "a number nobody used holds nothing")
        with self.opened("git") as store:
            text = store.read_whole().files["specs/2.md"]
        self.write(**{"specs/2.md": text + b"\nlate\n", "specs/7.md": b"new and late\n"})
        said = self.found()
        self.assertEqual((["specs/2.md", "specs/7.md"], "warn"), (said["paths"], said["severity"]))
        self.assertIn("spec 2, spec 7", said["message"])
        shown = said["remedy"].split("`")[1].split()
        self.assertIn("late", self.git(*shown[1:]))
        self.git("update-ref", "-d", "refs/heads/quenching", cwd=self.origin)
        self.assertIsNone(self.found())


if __name__ == "__main__":
    unittest.main()
