"""What the portal says of a read that failed or came back incomplete (spec 3027). The shipped modules run in node over
a small DOM, so a screen is drawn, reread and clicked as in the page, and read as the words it shows."""
import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_portal_shell import _as_files

DOM = """
import assert from "node:assert/strict";
class Node {
  constructor(name) { this.localName = this.nodeName = name; this.childNodes = []; this.parentNode = null; this.attrs = {}; this.on = {};
    this.style = { setProperty() {} }; this.nodeType = name === "#text" ? 3 : 1; this.ownerDocument = globalThis.document; }
  get firstChild() { return this.childNodes[0] || null; }
  get nextSibling() { const all = this.parentNode ? this.parentNode.childNodes : []; return all[all.indexOf(this) + 1] || null; }
  get attributes() { return Object.entries(this.attrs).map(([name, value]) => ({ name, value })); }
  get isConnected() { return true; }
  get text() { return this.nodeType === 3 ? this.data : this.childNodes.map((c) => c.text).join(" "); }
  insertBefore(node, before) { node.remove(); const at = before ? this.childNodes.indexOf(before) : this.childNodes.length;
    this.childNodes.splice(at, 0, node); node.parentNode = this; return node; }
  appendChild(node) { return this.insertBefore(node, null); }
  removeChild(node) { this.childNodes = this.childNodes.filter((c) => c !== node); node.parentNode = null; return node; }
  remove() { if (this.parentNode) this.parentNode.removeChild(this); }
  setAttribute(name, value) { this.attrs[name] = String(value); }
  removeAttribute(name) { delete this.attrs[name]; }
  addEventListener(type, run) { this.on[type.toLowerCase()] = [type, run]; }
  removeEventListener(type) { delete this.on[type.toLowerCase()]; }
  focus() {}
  querySelector() { return null; }
  querySelectorAll() { return []; }
  all(test) { return [...(this.nodeType === 1 && test(this) ? [this] : []), ...this.childNodes.flatMap((c) => c.all(test))]; }
  click() { const [type, run] = this.on.click; return run.call(this, { type, preventDefault() {}, target: this, currentTarget: this }); }
}
const make = (name) => new Node(name);
const stored = {}, events = [], calls = [];
globalThis.document = { createElement: make, createElementNS: (_, name) => make(name), activeElement: null,
  createTextNode: (data) => Object.assign(make("#text"), { data }) };
globalThis.requestAnimationFrame = (run) => setTimeout(run, 0);
globalThis.cancelAnimationFrame = clearTimeout;
globalThis.localStorage = { getItem: (key) => stored[key] || null, setItem() {} };
globalThis.location = { hash: "" };
globalThis.window = { dispatchEvent: (e) => events.push(e.type), addEventListener() {}, removeEventListener() {} };
// `routes`: path without the query -> what the next requests answer, the last one kept: a body, [status, body], "cut"
// (no answer) or "torn" (the answer ends in the middle of its body).
const routes = {};
globalThis.fetch = async (path, { method }) => {
  calls.push(method + " " + path);
  const queue = routes[path.split("?")[0]] || [[404, { message: "sem rota" }]];
  const next = queue.length > 1 ? queue.shift() : queue[0];
  if (next === "cut") throw new TypeError("network");
  const [status, body] = Array.isArray(next) ? next : [200, next];
  return { status, ok: status < 300, headers: { get: () => null },
    text: async () => { if (next === "torn") throw new TypeError("network"); return JSON.stringify(body); } };
};
const rest = (ms = 60) => new Promise((done) => setTimeout(done, ms));
const { html, render, api, useResource, ResourceView } = await import(ROOT + "/js/kit.mjs");
const page = make("div");
const words = () => page.text.replace(/\\s+/g, " ");
const show = async (tree) => { render(tree, page); await rest(); return words(); };
const by = (test, at = page) => at.all((n) => n.attrs["data-test"] === test);
const button = (label, at = page) => at.all((n) => n.localName === "button" && n.text.trim() === label)[0];
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Screens(unittest.TestCase):
    def node(self, body: str, **given) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _as_files(tmp)
            head = "".join(f"const {name} = {json.dumps(value)};\n"
                           for name, value in {"ROOT": pathlib.Path(tmp).as_uri(), **given}.items())
            run = subprocess.run(["node", "--input-type=module"], input=head + DOM + body, capture_output=True,
                                 text=True, encoding="utf-8", timeout=60)
        self.assertEqual(0, run.returncode, run.stderr[-3000:])


class CutRead(Screens):
    def test_a_read_cut_by_the_network_is_asked_once_more(self):
        self.node("""
for (const how of ["cut", "torn"]) {
  calls.length = 0;
  routes["/r"] = [how, { n: 1 }];
  assert.deepEqual(await api("/r"), { n: 1 }, how);
  assert.equal(calls.length, 2, how);
  calls.length = 0;
  routes["/r"] = [how];
  await assert.rejects(api("/r"), (e) => e.offline === true, how);
  assert.equal(calls.length, 2, how);
}
""")

    def test_an_answer_is_never_asked_again_and_neither_is_a_write(self):
        self.node("""
routes["/r"] = [[500, { message: "quebrou" }]];
await assert.rejects(api("/r"), /quebrou/);
assert.equal(calls.length, 1);
for (const how of ["cut", "torn"]) {
  calls.length = 0;
  routes["/w"] = [how, { ok: true }];
  await assert.rejects(api("/w", { method: "POST", body: {} }), (e) => e.offline === true, how);
  await rest(400);
  assert.deepEqual(calls, ["POST /w"], how);
}
""")


if __name__ == "__main__":
    unittest.main()
