"""The model behind the Configuração screen, run in node over the shipped modules with the real guide and the real payload:
which layer wins and why, where an edit goes, what stops a write, and the trip between the JSON of the file and the rows of
a table (spec 3250)."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _paths  # noqa: F401
from _portal_words import SHELL, WORDS
from quenching.portal import settings
from quenching.portal.host import Extension, Setting, SettingField, SettingsSection
from quenching.portal.settings_data import guide_payload, settings_payload

SCREEN = SHELL / "screens" / "configuracao"
KIT = """
const formatNumber = (n) => n === undefined || n === null ? "" : String(n).replace(".", ",");
const parseNumber = (text) => { const n = Number(text.trim().replace(",", ".")); return Number.isFinite(n) ? n : null; };
"""
BOARD = Extension("acme", "1.3", settings=(
    Setting("columns", "table", "Colunas", "As raias do board.", "board", "Layout", fields=(
        SettingField("id", "Id", required=True), SettingField("limit", "Limite", "number"))),
    Setting("refresh", "integer", "Atualização", "O intervalo da leitura.", "board", "Layout", scopes=("user", "project", "local"),
            default=30, minimum=5, unit="s")), setting_sections=(SettingsSection("board", "Board", "O board."),))


def source(name: str) -> str:
    """A module of the screen with its imports taken out and its exports as plain names."""
    text = re.sub(r"^import [^;]*;\n", "", (SCREEN / name).read_text("utf-8"), flags=re.M)
    return re.sub(r"^export ", "", text, flags=re.M)


def node(body: str) -> None:
    code = WORDS + KIT + source("model.js") + "\nimport assert from 'node:assert/strict';\n" + body
    done = subprocess.run(["node", "--input-type=module"], input=code, capture_output=True, text=True, timeout=60)
    if done.returncode:
        raise AssertionError(done.stderr[-3000:])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Case(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="quenching-cfg-screen-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        (self.root / ".agents").mkdir()
        self.user = self.root / "home.json"
        env = mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": str(self.user)})
        env.start()
        self.addCleanup(env.stop)

    def write(self, layer: str, data: dict) -> None:
        path = {"user": self.user, "project": self.root / ".agents/quenching.json",
                "local": self.root / ".agents/quenching.local.json"}[layer]
        path.write_text(json.dumps(data), encoding="utf-8")

    def screen(self, body: str, declared: dict | None = None) -> None:
        """`body` with `items`, `sections` and `groups` built from the payloads the server answers; `declared` adds a value to a
        layer of a key, for the branch, which needs a store to be read."""
        extra = settings.declared((BOARD,))
        _, schema = settings_payload(str(self.root), {}, extra)
        for key, said in (declared or {}).items():
            schema["layerPaths"]["branch"] = "quenching:quenching.json"
            schema["declared"].setdefault(key, {}).update(said)
        guide = guide_payload("pt-BR", extra)
        node(f"const schema = {json.dumps(schema)}, guide = {json.dumps(guide)};\n"
             "const { items, groups, sections } = build(schema, guide);\n" + body)


class Layout(Case):
    def test_every_key_of_the_config_has_one_place_and_the_extension_comes_first(self):
        self.screen("""
const placed = sections.flatMap((s) => s.parts.flatMap((p) => p.items.map((i) => i.key)));
assert.deepEqual([...placed].sort(), schema.keys.map((k) => k.key).sort());
assert.equal(new Set(placed).size, placed.length);
assert.equal(groups[0].id, "extension-acme");
assert.deepEqual(groups.map((g) => g.extension), [true, ...groups.slice(1).map(() => false)]);
for (const item of Object.values(items)) assert.ok(item.words.title && item.words.text && item.kind, item.key);
""")

    def test_the_branch_is_a_layer_only_where_the_store_keeps_a_configuration(self):
        self.write("project", {"backend": "files"})
        self.screen('assert.ok(Object.values(items).every((i) => !i.layers.includes("branch")));')
        self.screen('assert.deepEqual(items["specs.subjects"].layers, ["project", "branch"]);',
                    {"specs.subjects": {"branch": {"core": {"name": "Core"}}}})


class Winner(Case):
    KEY = "shared.cache.costStyle"

    def test_the_strongest_layer_that_declares_wins_and_the_others_are_named(self):
        self.write("user", {"shared": {"cache": {"costStyle": "times"}}})
        self.write("local", {"shared": {"cache": {"costStyle": "tokens"}}})
        self.screen(f"""
const item = items["{self.KEY}"];
assert.equal(winner(item, {{}}), item.layers.at(-1) === "local" ? "local" : item.source);
const now = winner(item, {{}}), other = now === "local" ? "user" : "local";
assert.equal(targetOf(item, {{}}), now);
assert.match(noteOf(item, {{}}, now), /sobrepõe/);
assert.match(noteOf(item, {{}}, other), /Sobreposta/);
""")

    def test_an_unsaved_edit_moves_the_winner_and_removing_it_gives_the_layer_below(self):
        self.write("project", {"shared": {"autonomy": {"merge": "all"}}})
        self.write("local", {"shared": {"autonomy": {"merge": "never"}}})
        self.screen("""
const item = items["shared.autonomy.merge"], top = item.source, value = inForce(item, {});
const staged = { [slot(item.key, top)]: { unset: true } };
assert.notEqual(winner(item, staged), top);
assert.notEqual(inForce(item, staged), undefined);
assert.equal(value, inForce(item, {}));
assert.deepEqual(changesOf(staged), [{ key: item.key, layer: top, action: "unset" }]);
""")

    def test_a_layer_whose_block_the_project_replaces_is_said_not_to_hold(self):
        self.write("user", {"shared": {"autonomy": {"maxWorkers": 5}}})
        self.write("project", {"shared": {"autonomy": {"merge": "all"}}})
        self.screen("""
const item = items["shared.autonomy.maxWorkers"];
if (item.source === "default") {
  assert.deepEqual(masked(item), ["user"]);
  assert.match(noteOf(item, {}, "user"), /substitui o seu inteiro/);
  assert.equal(short(item, inForce(item, {})), short(item, item.row.default));
} else assert.equal(item.source, "user");
""")


class Target(Case):
    def test_an_edit_goes_to_the_layer_in_force_then_to_the_one_most_the_persons_own(self):
        self.screen("""
assert.equal(targetOf(items["shared.git.integrationBranch"], {}), "project");
assert.equal(targetOf(items["shared.denylistFile"], {}), "local");
assert.equal(targetOf(items["extensions.acme.columns"], {}), "project");
assert.equal(targetOf(items["specs.subjects"], {}), "project");
""")

    def test_the_branch_receives_an_edit_only_when_the_configuration_is_there(self):
        tags = 'items["specs.tagCatalog"]'
        self.screen(f'assert.equal(targetOf({tags}, {{}}), "project");', {"specs": {"branch": {}}})
        self.screen(f'assert.equal(targetOf({tags}, {{}}), "branch");', {"specs.subjects": {"branch": {}}})

    def test_a_list_whose_items_have_files_of_their_own_is_not_written_on_the_branch(self):
        self.screen("""
const own = Object.values(items).filter((i) => i.layout.elements);
assert.ok(own.length);
for (const item of own) { assert.equal(canWrite(item, "branch"), false); assert.equal(targetOf(item, {}), "project"); }
""", {"specs.subjects": {"branch": {}}})


class Values(Case):
    def test_a_field_the_guide_does_not_know_survives_an_edit(self):
        node("""
const editor = { keyed: true, fields: [{ id: "id" }, { id: "name" }, { id: "handles.github" }] };
const file = { ana: { name: "Ana", handles: { github: "ana", other: "x" }, later: [1] } };
const [line] = split(editor, file);
const next = { ...line, data: put(line.data, "handles.github", "aninha") };
assert.deepEqual(join(editor, [next], file), { ana: { name: "Ana", handles: { github: "aninha", other: "x" }, later: [1] } });
assert.deepEqual(file.ana.handles, { github: "ana", other: "x" });
assert.deepEqual(put({ a: { b: 1 } }, "a.b", ""), {});
""")

    def test_each_shape_of_a_table_comes_back_as_it_was(self):
        node("""
const cases = [
  [{ fields: [] }, [{ id: "a" }, { id: "b", x: 1 }]],
  [{ keyed: true, fields: [] }, { a: { x: 1 }, b: {} }],
  [{ keyed: true, bare: true, fields: [] }, { a: "one", b: "two" }],
  [{ grouped: "event", fields: [] }, { before: [{ c: 1 }, { c: 2 }], after: [{ c: 3 }] }],
  [{ wrap: "items", fields: [] }, { items: [{ id: "a" }], more: true }],
];
for (const [editor, value] of cases) assert.deepEqual(join(editor, split(editor, value), value), value);
""")

    def test_every_table_of_the_guide_reads_back_the_example_it_receives(self):
        self.write("project", {"specs": {"subjects": {"core": {"name": "Core", "description": "x", "zz": 1}}},
                               "extensions": {"acme": {"columns": [{"id": "todo", "limit": 4}]}}})
        self.screen("""
for (const item of Object.values(items).filter((i) => i.kind === "rows" && i.declared.project !== undefined)) {
  const value = item.declared.project;
  assert.deepEqual(join(item.layout.editor, split(item.layout.editor, value), value), value, item.key);
  assert.equal(shaped(item, value), true, item.key);
  assert.equal(wrong(item, value), "", item.key);
}
""")

    def test_what_stops_a_write_is_said_before_the_server(self):
        self.screen("""
const columns = items["extensions.acme.columns"], refresh = items["extensions.acme.refresh"];
assert.match(wrong(columns, [{ limit: 1 }]), /Item 1: Preencha Id/);
assert.match(wrong(columns, [{ id: "a", limit: "x" }]), /número/);
assert.match(wrong(columns, [{ id: "a" }, { id: "a" }]), /dois itens/);
assert.equal(wrong(columns, [{ id: "a", limit: 2 }]), "");
assert.match(wrong(refresh, 2), /mínimo é 5/);
assert.match(wrong(refresh, 5.5), /inteiro/);
assert.match(wrong(refresh, ""), /Digite um número/);
assert.equal(wrong(refresh, 5), "");
assert.match(wrong(items["shared.portal.brand.accent"], "red"), /Formato/);
assert.equal(shaped(columns, {}), false);
""")


class Filters(Case):
    def test_the_search_ignores_accents_and_the_filters_read_the_open_layer(self):
        self.write("user", {"shared": {"autonomy": {"merge": "never"}}})
        self.write("project", {"shared": {"autonomy": {"merge": "all"}}})
        self.screen("""
const keys = (view, staged = {}) => Object.values(items).filter((i) => passes(i, staged, { layer: "force", query: "", filter: "all", ...view })).map((i) => i.key);
assert.equal(keys({}).length, schema.keys.length);
assert.ok(keys({ query: "ATUALIZACAO acme" }).includes("extensions.acme.refresh"));
assert.deepEqual(keys({ query: "zzz" }), []);
assert.ok(keys({ filter: "over" }).includes("shared.autonomy.merge"));
assert.deepEqual(keys({ layer: "local", filter: "set" }), []);
assert.deepEqual(keys({ layer: "user", filter: "set" }), ["shared.autonomy.merge"]);
assert.ok(!keys({ layer: "user" }).includes("shared.git.integrationBranch"));
const staged = { [slot("shared.portal.language", "project")]: { value: "en" } };
assert.deepEqual(keys({ filter: "changed" }, staged), ["shared.portal.language"]);
""")


REVIEW = """
let at = 0, tree, effects = [], live = true;
const slots = [], answers = [], calls = [];
const useState = (first) => { const i = at++; if (!(i in slots)) slots[i] = first; return [slots[i], (v) => { slots[i] = v; }]; };
const useEffect = (run, [key]) => { const i = at++; if (slots[i] !== key) { slots[i] = key; effects.push(run); } };
const Dialog = 0, Loading = 0;
const html = (parts, ...values) => ({ parts, values });
const api = (path, options) => { calls.push(options.body); return new Promise((resolve, reject) => answers.push({ resolve, reject })); };
"""
ACT = """
let staged = { "a|project": { value: 1 }, "b|local": { value: 2 } };
const written = [];
const render = () => { at = 0; tree = Review({ path: "p", items: {}, staged, onDrop() {}, onClose() {}, onWritten: (...said) => written.push(said) });
  effects.splice(0).forEach((run) => run()); };
const settle = async (how, value) => { answers.shift()[how](value); await new Promise((r) => setTimeout(r)); render(); };
const primary = () => { const i = tree.parts.findIndex((p) => p.includes("btn primary")); return { disabled: tree.values[i], click: tree.values[i + 1] }; };
const shown = (...layers) => ({ errors: [], files: layers.map((layer) => ({ layer, path: layer, version: "v-" + layer, lines: [] })) });
render();
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Review(unittest.TestCase):
    """The confirmation writes only what the review shows (the rule of spec 2970)."""

    def review(self, body: str) -> None:
        text = source("review.js")
        code = (WORDS + KIT + source("model.js").replace("export ", "") + "\nimport assert from 'node:assert/strict';\n"
                + "{\n" + REVIEW + text + ACT + body + "\n}\n")
        done = subprocess.run(["node", "--input-type=module"], input=code, capture_output=True, text=True, timeout=60)
        if done.returncode:
            raise AssertionError(done.stderr[-3000:])

    def test_the_write_carries_the_versions_the_review_read(self):
        self.review("""
assert.equal(primary().disabled, true);
await settle("resolve", shown("project", "local"));
assert.equal(primary().disabled, false);
primary().click();
assert.deepEqual(calls.at(-1).versions, { project: "v-project", local: "v-local" });
assert.equal(calls.at(-1).confirm, true);
await settle("resolve", { written: ["project", "local"] });
assert.deepEqual(written, [[["project", "local"]]]);
""")

    def test_undoing_a_change_locks_the_write_until_the_review_is_read_again(self):
        self.review("""
await settle("resolve", shown("project", "local"));
staged = { "a|project": { value: 1 } };
render();
assert.equal(primary().disabled, true);
await settle("resolve", shown("project"));
assert.equal(primary().disabled, false);
""")

    def test_a_refused_change_locks_the_write_and_a_conflict_reads_the_files_again(self):
        self.review("""
await settle("resolve", { errors: [{ key: "a", layer: "project", message: "não" }], files: shown("local").files });
assert.equal(primary().disabled, true);
staged = { "b|local": { value: 2 } };
render();
await settle("resolve", shown("local"));
primary().click();
const before = calls.length;
await settle("reject", { message: "mudou", body: { message: "mudou" } });
assert.equal(calls.length, before + 1);
assert.deepEqual(written, []);
""")

    def test_a_file_written_before_the_one_that_failed_is_told_to_the_screen(self):
        self.review("""
await settle("resolve", shown("project", "local"));
primary().click();
await settle("reject", { message: "mudou", body: { message: "mudou", changed: ["project"] } });
assert.deepEqual(written, [[["project"], true]]);
""")


if __name__ == "__main__":
    unittest.main()
