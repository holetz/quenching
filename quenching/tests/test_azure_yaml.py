"""An Azure pipeline is recognized by its content, wherever the file sits."""
from __future__ import annotations

import pathlib
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common.azure_yaml import (PIPELINE, UNKNOWN, classify, dynamic_refs, find_pipelines,
                                         may_name, template_refs, templates_by_expression)


class Classify(unittest.TestCase):
    def _all(self, expected, texts):
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(expected, classify(text))

    def test_a_body_key_at_the_top_is_a_pipeline_however_it_is_written(self):
        self._all(PIPELINE, (
            "phases:\n- phase: a\n", "trigger: none\n", "pr:\n- main\n", "stages:\n- stage: a\n", "jobs: []\n",
            "steps:\n- script: x\n", "# note\n\nparameters: []\nsteps: []\n",
            "\ufeffsteps: []\n", '"steps": []\n', "'steps': []\n", "steps : []\n", "Steps: []\n",
            "  steps:\n  - script: x\n", "%YAML 1.2\n---\nsteps: []\n", "name: a\n---\nsteps: []\n",
            "title: another tool\nsteps: []\n", "{{ if .x }}\nsteps: []\n{{ end }}\n"))

    def test_what_cannot_be_ruled_out_is_unknown(self):
        self._all(UNKNOWN, (
            "variables:\n  a: b\n", "parameters: []\nvariables: []\n", "extends:\n  template: a.yml\n",
            "{steps: [{script: x}]}\n", "${{ if eq(1, 1) }}:\n  steps: []\n", "? steps\n: []\n",
            '"st\\u0065ps": []\n', "&a steps: []\n", "!!str steps: []\n", "<<: *base\n",
            "--- {steps: []}\n", "title: x\n{steps: []}\n", "{{ template \"x\" }}\n"))

    def test_a_malformed_file_that_names_a_pipeline_key_is_unknown(self):
        self._all(UNKNOWN, (
            "title: x\n  steps:\n  - script: y\n", "title: x\n\tsteps: []\n", "list: [a\n  steps: []\n",
            "list:\n    a: 1\n  steps: []\n", "title: 'x' y\nsub:\n  jobs: []\n",
            "title: a: b\nsub:\n  jobs: []\n", "sub:\n  jobs: []\n  stray\n", "sub:\n  steps: \"x\n",
            "- a\n  steps: []\n", "sub:\n  phases: []\n- b\n"))

    def test_a_well_formed_file_may_name_a_pipeline_key_below_the_top(self):
        self._all(None, (
            "a: 'x'\nb:\n- steps: 1\n  d: 2\n- e\nf: g\n", "- a\n- jobs: |\n    x: y: z\n  k: http://x\n",
            "a: x\n  y z\nb:\n  steps: \"p\n    q\"\n", "a: 'it''s # b: c'  # d: e\nb: {steps: [1,\n  2]}\n",
            "- - steps: a\n  - b\n", "a: &x\n  steps: it's\nb: *x\n", "a: ${{ b: c }}\nd:\n  jobs: []\n"))

    def test_a_file_azure_would_refuse_or_not_run_is_not_a_pipeline(self):
        self._all(None, (
            "", "# only a comment\n", "services:\n  web:\n    image: x\n", "name: x\n",
            "services: {}\nvolumes: {}\n", "apiVersion: v1\nkind: Pod\nspec:\n  steps: []\n",
            "- hosts: all\n  tasks: []\n", "extends: base\nrules: {}\n", "variables: {}\njob: x\n",
            "{{- if .x }}\napiVersion: v1\n{{- end }}\n", "list: [\n  a\n]\nother: {\n}\n",
            "/path/{id}:\n  get: {}\n", "text: |\n  steps: []\n", "url:port: x\n"))

    def test_a_lone_extends_or_variables_of_strings_is_another_tools_file(self):
        self._all(None, (
            "extends: eslint:recommended\n", "extends: 'standard'  # note\n", "# c\n---\nextends: base\n",
            "extends: [a, \"plugin:x/recommended\"]\n", "extends:\n- airbnb\n- plugin:x/recommended\n",
            "extends:\n  - a\n", "variables: [a, b]\n", "variables:\n- a\n"))

    def test_a_lone_extends_or_variables_in_doubt_stays_unknown(self):
        self._all(UNKNOWN, (
            "extends:\n", "extends: {template: a.yml}\n", "extends:\n  template: a.yml\n",
            "extends:\n  parameters: {}\n", "extends: ${{ parameters.x }}\n", "extends: *base\n",
            "extends: |\n  a\n", "extends:\n  a\n", "extends: [{template: a.yml}]\n", "extends: []\n",
            "extends:\n- template: a.yml\n", "extends: a\nparameters: []\n", "extends: a\n  b\n",
            "variables:\n- name: a\n  value: b\n", "variables:\n- group: g\n", "variables:\n- template: a.yml\n",
            "variables:\n  a: b\n", "variables: []\n", "variables:\n- *v\n", "variables:\n- ${{ x }}\n",
            'variables: ["group":secrets]\n', 'variables: ["template":"inc/vars2.txt"]\n',
            "variables: [? group : g]\n", "variables:\n- ? group\n  : g\n", "variables:\n- ? group\n",
            'variables:\n- "group":secrets\n', "variables:\n- 'group' : g\n", 'extends: "a\n', "extends: 'a\n",
            'extends: ["a]\n', 'extends: "a" b\n', "extends: a]\n", "variables: [a]]\n", "extends: @x\n"))


class TemplateRefs(unittest.TestCase):
    def test_a_reference_resolves_inside_this_repository(self):
        text = ("steps:\n- template: a.yml  # note\n- template: ../b.yml\n- template: '/c/d.yml'\n"
                "- template: e.yml@self\n- template: f.yml@tools\n# - template: g.yml\n"
                "- template: ../../h.yml\n")
        self.assertEqual(["ci/a.yml", "b.yml", "c/d.yml", "ci/e.yml"], template_refs("ci/p.yml", text))


    def test_a_flow_or_wrapped_reference_is_followed(self):
        text = ("steps:\n- {template: a.txt}\n- { parameters: {x: 1}, \"template\": '/b.yml' }\n"
                "- template:\n    c.yml\n- template : d.yml\n- {\n  template: e.yml }\n"
                "- myTemplate: f.yml\n- parameters:\n    template:\n      g: h.yml\n")
        refs = template_refs("ci/p.yml", text)
        self.assertLessEqual({"ci/a.txt", "b.yml", "ci/c.yml", "ci/d.yml", "ci/e.yml"}, set(refs))
        self.assertFalse([ref for ref in refs if ref.endswith(("f.yml", "h.yml"))])

    def test_a_path_with_an_expression_is_a_pattern_of_what_it_may_name(self):
        cases = (("steps/${{ parameters.kind }}.yml", "ci/steps/a.yml", True),
                 ("steps/${{ parameters.kind }}.yml", "ci/other/a.yml", False),
                 ("steps/${{ parameters.kind }}.txt@self", "ci/steps/a.txt", True),
                 ("steps/${{ parameters.kind }}.txt@tools", "ci/steps/a.txt", False),
                 ("a.txt@${{ parameters.repo }}", "ci/a.txt", True),
                 ("${{ parameters.folder }}/a.txt", "a.txt", True),
                 ("/${{ parameters.folder }}/a.txt", "x/a.txt", True),
                 ("${{ parameters.path }}", "ci/a.yml", True),
                 ("${{ parameters.path }}", "ci/run.sh", False),
                 ("${{ parameters.path }}", "other/a.yml", False))
        for value, path, expected in cases:
            for line in (f"- template: {value}\n", f"- {{template: '{value}'}}\n"):
                with self.subTest(line=line, path=path):
                    patterns = dynamic_refs("ci/p.yml", "steps:\n" + line)
                    self.assertEqual(expected, any(may_name(p, path) for p in patterns), patterns)


class FindPipelines(unittest.TestCase):
    FILES = {
        "azure_pipelines/check/pipeline.yml": "pr: [main]\nsteps:\n- template: steps/run.yml\n",
        "azure_pipelines/check/steps/run.yml": "steps:\n- template: ../../vars.yml\n- script: pytest\n",
        "azure_pipelines/vars.yml": "variables:\n  a: b\n",
        ".azure/release.yaml": "trigger: none\nextends:\n  template: /shared/base.yml\n",
        "shared/base.yml": "stages:\n- stage: a\n",
        "tests/fixtures/pipeline.yml": "steps:\n- script: pytest\n",
        "node_modules/x/pipeline.yml": "steps:\n- script: pytest\n",
        "buildkite.yml": "steps:\n- command: make\n",
        "tutorial.yml": "title: x\nsteps:\n- script: y\n",
        "compose.yml": "services: {}\n",
    }

    def _find(self, files):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            for name, text in files.items():
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text(text, encoding="utf-8")
            return find_pipelines(root)

    def test_pipelines_and_their_templates_are_found_anywhere(self):
        expected = {
            ".azure/release.yaml": ["shared/base.yml"],
            "azure_pipelines/check/pipeline.yml": ["azure_pipelines/check/steps/run.yml",
                                                   "azure_pipelines/vars.yml"]}
        self.assertEqual(expected, self._find(self.FILES))

    def test_another_checkout_inside_the_folder_is_not_read(self):
        files = {"wt/.git": "gitdir: x\n", "wt/p.yml": "steps:\n- script: x\n", "p.yml": "steps:\n- script: x\n"}
        self.assertEqual({"p.yml": []}, self._find(files))

    def test_the_default_name_is_a_pipeline_whatever_it_holds(self):
        self.assertEqual({"azure-pipelines.yml": []}, self._find({"azure-pipelines.yml": "- script: x\n"}))

    def test_an_included_file_with_a_trigger_is_a_pipeline_of_its_own(self):
        self.assertEqual({"a.yml": ["b.yml"], "b.yml": []}, self._find({
            "a.yml": "steps:\n- template: b.yml\n", "b.yml": "trigger: [main]\nsteps:\n- script: x\n"}))

    def test_a_dynamic_path_removes_no_file_and_marks_whole_segments_only(self):
        steps = "steps:\n- script: x\n"
        each = "steps:\n- template: ${{ parameters.x }}/build.yml\n"
        files = {"ci/p.yml": "trigger: [main]\n" + each, "a/build.yml": each, "b/build.yml": each,
                 "build.yml": steps, "other/nightly-build.yml": steps, "services/api/prebuild.yml": steps,
                 "own/build.yml": "trigger: [main]\n" + steps}
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            for name, text in files.items():
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text(text, encoding="utf-8")
            found = find_pipelines(root)
            marked = templates_by_expression(root, found)
        self.assertEqual(sorted(files), sorted(found))
        self.assertEqual({"a/build.yml": ["b/build.yml", "ci/p.yml"], "b/build.yml": ["a/build.yml", "ci/p.yml"],
                          "build.yml": ["a/build.yml", "b/build.yml", "ci/p.yml"]}, marked)

    def test_a_dynamic_path_with_no_text_of_its_own_marks_nothing(self):
        steps = "steps:\n- script: x\n"
        for ref, marked in (("${{ parameters.path }}", []), ("${{ parameters.name }}.yml", []),
                            ("steps/${{ parameters.os }}.yml", ["ci/steps/linux.yml"]),
                            ("${{ parameters.os }}-run.yml", ["ci/linux-run.yml"]),
                            ("run.yml@${{ parameters.r }}", []), ("../../${{ x }}/a.yml", [])):
            files = {"ci/p.yml": f"steps:\n- template: {ref}\n", "ci/steps/linux.yml": steps,
                     "ci/linux-run.yml": steps, "ci/steps/linux/deep.yml": steps}
            with self.subTest(ref=ref), tempfile.TemporaryDirectory() as raw:
                root = pathlib.Path(raw)
                for name, text in files.items():
                    (root / name).parent.mkdir(parents=True, exist_ok=True)
                    (root / name).write_text(text, encoding="utf-8")
                self.assertEqual(marked, list(templates_by_expression(root, find_pipelines(root))))


if __name__ == "__main__":
    unittest.main()
