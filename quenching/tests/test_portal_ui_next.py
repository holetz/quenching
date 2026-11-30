"""The new interface's asset contract (served under `/ui/`): virtual list, shell, views, read-only.

The old page keeps its own contract in `test_portal_ui.py`; this file pins only `assets/portal/ui/`.
"""

import json
import pathlib
import shutil
import subprocess
import sys
import unittest

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.specs import portal as portal_mod

UI = portal_mod.static_dir() / "ui"
NODE = shutil.which("node")


def read(name):
    return (UI / name).read_text(encoding="utf-8")


class VirtualList(unittest.TestCase):
    def test_the_list_ships_as_a_plain_script(self):
        js = read("vlist.js")
        self.assertIn("root.QVList = api", js)
        for needle in ("innerHTML", "insertAdjacentHTML", "document.write"):
            self.assertNotIn(needle, js)

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_window_holds_a_small_fraction_of_1300_rows(self):
        script = (
            "const {range}=require(process.argv[1]);"
            "const o=(s,c=1300)=>range({count:c,rowHeight:40,scrollTop:s,viewport:600,overscan:6});"
            "console.log(JSON.stringify({top:o(0),mid:o(20000),end:o(1300*40-600),none:o(0,0),neg:o(-50),"
            "one:o(0,1)}));"
        )
        out = subprocess.run([NODE, "-e", script, str(UI / "vlist.js")], capture_output=True,
                             text=True, check=True, timeout=30).stdout
        r = json.loads(out)
        self.assertEqual(r["top"], {"start": 0, "end": 21, "offset": 0, "total": 52000})
        self.assertEqual((r["mid"]["start"], r["mid"]["end"]), (494, 521))
        self.assertEqual(r["mid"]["offset"], 494 * 40)
        self.assertEqual(r["end"]["end"], 1300)
        self.assertLess(r["end"]["end"] - r["end"]["start"], 30)
        self.assertEqual(r["none"], {"start": 0, "end": 0, "offset": 0, "total": 0})
        self.assertEqual(r["neg"]["start"], 0)
        self.assertEqual(r["one"], {"start": 0, "end": 1, "offset": 0, "total": 40})
        for key in ("top", "mid", "end"):
            self.assertLess(r[key]["end"] - r[key]["start"], 80)


if __name__ == "__main__":
    unittest.main()
