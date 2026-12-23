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
from quenching.common.azure_yaml import PIPELINE, UNKNOWN, classify, find_pipelines, template_refs


class Classify(unittest.TestCase):
    def _all(self, expected, texts):
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(expected, classify(text))

    def test_a_body_key_at_the_top_is_a_pipeline_however_it_is_written(self):
        self._all(PIPELINE, (
            "trigger: none\n", "pr:\n- main\n", "stages:\n- stage: a\n", "jobs: []\n",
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

    def test_a_file_azure_would_refuse_or_not_run_is_not_a_pipeline(self):
        self._all(None, (
            "", "# only a comment\n", "services:\n  web:\n    image: x\n", "name: x\n",
            "services: {}\nvolumes: {}\n", "apiVersion: v1\nkind: Pod\nspec:\n  steps: []\n",
            "- hosts: all\n  tasks: []\n", "extends: base\nrules: {}\n", "variables: {}\njob: x\n",
            "{{- if .x }}\napiVersion: v1\n{{- end }}\n", "list: [\n  a\n]\nother: {\n}\n",
            "/path/{id}:\n  get: {}\n", "text: |\n  steps: []\n", "url:port: x\n"))


class TemplateRefs(unittest.TestCase):
    def test_a_reference_resolves_inside_this_repository(self):
        text = ("steps:\n- template: a.yml  # note\n- template: ../b.yml\n- template: '/c/d.yml'\n"
                "- template: e.yml@self\n- template: f.yml@tools\n# - template: g.yml\n"
                "- template: ../../h.yml\n")
        self.assertEqual(["ci/a.yml", "b.yml", "c/d.yml", "ci/e.yml"], template_refs("ci/p.yml", text))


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


if __name__ == "__main__":
    unittest.main()
