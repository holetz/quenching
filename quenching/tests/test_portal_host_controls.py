"""What a hosted page shows of the writes (spec 3380): a control for each write this person has and no other, why the
rest is missing, and who wrote last when a part was taken before them. The role note runs the page's own module."""
import shutil
import subprocess
import textwrap
import unittest
from pathlib import Path

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_portal_host_author import Writes
from quenching.portal import panel as pm


class Controls(Writes):
    def frame(self, portal, who="ana"):
        return self.good(portal, "/api/frame", who)

    def test_a_spec_offers_only_what_the_person_may_write(self):
        portal = self.open("capture", "approve")
        spec = {who: self.good(portal, f"/api/panels/tarefas/spec?id={self.story}", who) for who in ("ana", "bruno", "sem")}
        for who, may in (("ana", {"tarefas/note", "tarefas/approve"}), ("bruno", {"tarefas/note"}), ("sem", set())):
            with self.subTest(who=who):
                self.assertTrue(spec[who]["writable"])
                shown = {f"tarefas/{w}" for w in ("note", "approve", "owner", "due", "effort")} - set(spec[who]["denied"])
                self.assertEqual(may, shown)
        self.assertEqual("po or agilist", spec["bruno"]["denied"]["tarefas/approve"])
        self.assertEqual("whoever the portal's host authorizes", spec["ana"]["denied"]["tarefas/owner"])

    def test_a_person_the_host_gave_nothing_gets_a_page_that_only_reads(self):
        people = {**self.people, "ana": pm.Caller("ana", person="ana")}
        self.people = people
        portal = self.open()
        self.assertTrue(self.frame(portal)["read_only"])
        self.assertFalse(self.spec(portal)["writable"])
        self.assertFalse(self.frame(portal, "bruno")["read_only"])

    def test_a_host_that_opens_nothing_shows_what_it_showed(self):
        portal = self.embed()
        self.assertTrue(self.frame(portal)["read_only"])
        self.assertFalse(self.spec(portal)["writable"])


class WhoWroteLast(Writes):
    def test_a_part_taken_before_says_by_whom_and_when(self):
        portal = self.open()
        self.write(portal, "tarefas/owner", {"spec": self.story, "owner": "bruno", "was": ""})
        for who, route, body in (
                ("ana", "tarefas/owner", {"spec": self.story, "owner": "ana", "was": ""}),
                ("ana", "portfolio/owner", {"specs": [self.story], "owner": "ana", "shown": {self.story: ""}})):
            with self.subTest(route=route):
                status, said = self.ask(portal, f"/api/panels/{route}", who, body)
                self.assertEqual(409, status, said)
                self.assertRegex(said["message"], rf"last to write to #{self.story}: Ana, \w+ \d+, \d{{4}} \d\d:\d\d UTC")
                self.assertEqual(said["message"], said["error"])

    def test_a_refusal_that_is_no_race_names_nobody(self):
        portal = self.open()
        self.write(portal, "tarefas/owner", {"spec": self.story, "owner": "bruno", "was": ""})
        for body in ({"spec": self.story, "owner": "nobody", "was": "bruno"}, {"spec": self.story, "owner": "ana"}):
            status, said = self.ask(portal, "/api/panels/tarefas/owner", "ana", body)
            self.assertNotEqual(200, status)
            self.assertNotIn("last to write", said["message"])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Note(unittest.TestCase):
    def test_the_note_tells_what_the_role_closes_from_what_the_host_closes(self):
        source = (Path(__file__).resolve().parents[1] / "assets" / "portal" / "shell" / "js" / "kit.js").read_text("utf-8")
        start = source.index("export function RoleNote")
        body = source[start:source.index("\n}\n", start) + 2].replace("export ", "")
        script = textwrap.dedent("""
            const consulting = () => false;
            const tr = (text, values = {}) => text.replace(/\\{(\\w+)\\}/g, (_, k) => values[k]);
            const html = (parts, ...values) => parts.reduce((all, part, n) => all + part + (values[n] ?? ""), "");
            """) + body + textwrap.dedent("""
            const host = "quem o anfitrião do portal autorizar";
            const writes = [["a", "aprovar"], ["b", "mudar o dono"], ["c", "anotar"]];
            for (const denied of [{}, { a: "po" }, { b: host }, { a: "po", b: host }])
              console.log(String(RoleNote({ data: { denied }, writes })).replace(/<[^>]*>/g, ""));
            """)
        told = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(["null", "O seu papel não permite aprovar (quem pode: po).",
                          "Quem serve este portal não abriu para você: mudar o dono.",
                          "O seu papel não permite aprovar (quem pode: po). "
                          "Quem serve este portal não abriu para você: mudar o dono."],
                         told.stdout.splitlines(), told.stderr)


if __name__ == "__main__":
    unittest.main()
