"""The portal's brand (`quenching.common.brand`, spec 2744): what the repository declares, what is refused and why,
the generated CSS and the two routes that serve it."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common import brand, doctor
from quenching.portal import server as srv

TOKEN, PORT = "t0ken", 4321
HOST = {"Host": f"127.0.0.1:{PORT}"}
AUTH = {**HOST, "X-Quenching-Token": TOKEN}
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><script>alert(1)</script></svg>'
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 16


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="quenching-brand-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "proj")
        os.makedirs(os.path.join(self.root, ".agents"))
        subprocess.run(["git", "init", "-q", self.root], check=True)
        self.portal = srv.Portal(self.root, TOKEN, port=PORT, panels=[])

    def declare(self, **values):
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as stream:
            json.dump({"backend": "git", "shared": {"portal": {"brand": values}}}, stream)

    def put(self, name, data):
        path = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as stream:
            stream.write(data)

    def get(self, target, headers=AUTH):
        return self.portal.handle("GET", target, headers)


class Declared(Case):
    def test_without_configuration_the_name_is_the_folder_and_nothing_is_wrong(self):
        found = brand.read(self.root)
        self.assertEqual((found.name, found.accent, found.logo, found.declared, found.problems),
                         ("proj", "", b"", False, []))
        self.assertEqual(self.get("/brand/logo")[0], 404)
        self.assertNotIn(b"--primary", self.get("/brand/brand.css")[2])

    def test_a_png_and_an_svg_are_served_with_their_type_and_the_pages_policy(self):
        for name, data, kind in (("img/logo.svg", SVG, "image/svg+xml"), ("img/logo.png", PNG, "image/png")):
            with self.subTest(name=name):
                self.put(name, data)
                self.declare(logo=name, name="Time")
                status, headers, body = self.get("/brand/logo")
                self.assertEqual((status, headers["Content-Type"], body), (200, kind, data))
                self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
                self.assertTrue(headers["Content-Security-Policy"].startswith(srv.CSP))
                self.assertNotIn("unsafe-inline", headers["Content-Security-Policy"])
                self.assertIn("sandbox", headers["Content-Security-Policy"])

    def test_a_logo_the_portal_cannot_show_leaves_the_name_and_says_why(self):
        self.put("big.png", PNG + b"\0" * brand.MAX_LOGO)
        self.put("fake.png", b"<html>")
        self.put("fake.svg", PNG)
        self.put("logo.gif", b"GIF89a")
        with open(os.path.join(self.tmp, "out.svg"), "wb") as stream:
            stream.write(SVG)
        cases = {"../out.svg": "outside", os.path.join(self.tmp, "out.svg"): "outside", "none.svg": "does not exist",
                 "big.png": "larger than 256 KB", "fake.png": "does not match", "fake.svg": "does not match",
                 "logo.gif": "not an .svg or .png", " ": "repo-relative", 3: "repo-relative"}
        if hasattr(os, "symlink"):
            with contextlib.suppress(OSError):
                os.symlink(os.path.join(self.tmp, "out.svg"), os.path.join(self.root, "link.svg"))
                cases["link.svg"] = "outside"
        for logo, why in cases.items():
            with self.subTest(logo=logo):
                self.declare(logo=logo, name="Time")
                found = brand.read(self.root)
                self.assertEqual((found.name, found.logo), ("Time", b""))
                self.assertIn(why, found.problems[0])
                self.assertEqual(self.get("/brand/logo")[0], 404)

    def test_a_value_that_cannot_be_opened_or_encoded_is_refused_with_printable_words(self):
        cases = [("logo", "a\0.svg"), ("logo", "a\ud800.svg"), ("logo", "a.\0"), ("name", "Time \ud800")]
        for key, value in cases:
            with self.subTest(key=key, value=value):
                self.declare(**{key: value})
                found = brand.read(self.root)
                self.assertEqual((found.name, found.logo), ("proj", b""))
                self.assertIn(f"{brand.KEY}.{key} takes", found.problems[0])
                brand.line(found).encode("utf-8")
                self.assertEqual(self.get("/brand/logo")[0], 404)

    def test_the_route_ignores_what_the_request_asks_for(self):
        self.put("logo.svg", SVG)
        self.put("secret.svg", b"<svg>secret</svg>")
        self.declare(logo="logo.svg")
        self.assertEqual(self.get("/brand/logo?path=secret.svg")[2], SVG)
        self.assertEqual(self.get("/brand/secret.svg")[0], 404)

    def test_the_brand_needs_the_token(self):
        for target in ("/brand/logo", "/brand/brand.css"):
            self.assertEqual(self.get(target, HOST)[0], 401)

    def test_the_doctor_says_why_a_value_is_refused_and_is_silent_without_a_brand(self):
        def report():
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                doctor.run(False, self.root)
            return out.getvalue()
        if "Python:" not in report():
            self.skipTest("the environment lacks a prerequisite of the doctor")
        self.assertNotIn("portal brand", report())
        self.declare(logo="none.svg", accent="red")
        self.assertIn("none.svg does not exist", report())
        self.assertIn("accent takes a color", report())


class Accent(Case):
    def test_an_invalid_accent_never_reaches_the_css(self):
        for bad in ("red", "#fff", "#12345g", "#123456;}body{display:none", 7):
            with self.subTest(accent=bad):
                self.declare(accent=bad)
                self.assertNotIn(b"--primary", self.get("/brand/brand.css")[2])
        self.assertNotIn("{", brand.css("#123456}"))

    def test_a_valid_accent_replaces_the_tokens_as_css(self):
        self.declare(accent="#1A7F5C")
        status, headers, body = self.get("/brand/brand.css")
        self.assertEqual((status, headers["Content-Type"]), (200, "text/css; charset=utf-8"))
        self.assertIn(b"--primary: #1a7f5c", body)

    def test_the_text_over_any_accent_reads_at_four_and_a_half_to_one(self):
        steps = ("00", "33", "66", "80", "99", "cc", "ff")
        for color in (f"#{r}{g}{b}" for r in steps for g in steps for b in steps):
            self.assertGreaterEqual(brand.contrast(brand.text_over(color), color), 4.5, color)


if __name__ == "__main__":
    unittest.main()
