"""Executable proofs for the delivery probe, inventory and C3 findings."""
from __future__ import annotations

import json
import contextlib
import io
import pathlib
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.delivery.cli import main
from quenching.delivery.doctor import doctor


HERE = pathlib.Path(__file__).resolve().parent
GOLDEN = HERE / "fixtures" / "golden" / "delivery-results.json"


class DeliveryResults(unittest.TestCase):
    def _run(self, files: dict[str, str]) -> tuple[dict, int]:
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            for name, content in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            payload, error, code = doctor(str(root))
            self.assertEqual({}, error)
            assert payload is not None
            return payload, code

    def test_workflow_mapping_indentation_preserves_inventory_and_findings(self):
        baseline = None
        for trigger_width, job_width in ((2, 2), (4, 4), (2, 4), (4, 2), (6, 6)):
            with self.subTest(trigger_width=trigger_width, job_width=job_width):
                trigger = " " * trigger_width
                job = " " * job_width
                payload, code = self._run({
                    ".github/workflows/ci.yml": (
                        "on:\n # trigger comment\n\n"
                        + trigger + "push:\n"
                        + trigger + "  branches: [main]\n"
                        + trigger + "pull_request:\n"
                        "jobs:\n # job comment\n\n"
                        + job + "test:\n"
                        + job + "  strategy:\n"
                        + job + "    matrix:\n"
                        + job + "      python-version: ['3.12']\n"
                        + job + "  steps:\n"
                        + job + "    - uses: actions/checkout@v4\n"
                        + job + "    - run: python -m unittest\n"
                        + job + "lint:\n"
                        + job + "  needs: [test]\n"
                        + job + "  steps:\n"
                        + job + "    - uses: actions/checkout@v4\n"
                        + job + "    - run: python -m compileall .\n"
                    ),
                })
                workflow = payload["inventory"]["workflows"][0]
                self.assertEqual(["pull_request", "push"], workflow["triggers"])
                self.assertEqual(["lint", "test"], workflow["jobs"])
                details = {item["name"]: item for item in workflow["jobDetails"]}
                self.assertEqual({"test", "lint"}, set(details))
                self.assertEqual(["python -m unittest"], details["test"]["commands"])
                self.assertEqual(["python -m compileall ."], details["lint"]["commands"])
                self.assertEqual(["test"], details["lint"]["needs"])
                codes = {item["code"] for item in payload["findings"]}
                self.assertIn("delivery-setup-missing", codes)
                self.assertNotIn("delivery-trigger-unreachable", codes)
                self.assertEqual(1, code)
                observed = (workflow, payload["findings"], code)
                if baseline is None:
                    baseline = observed
                else:
                    self.assertEqual(baseline, observed)

    def test_step_condition_does_not_disable_its_job(self):
        for condition in ("false", "${{ false }}", "never"):
            with self.subTest(condition=condition):
                payload, _ = self._run({
                    ".github/workflows/ci.yml": (
                        "on: push\njobs:\n  test:\n    steps:\n"
                        "      - name: disabled\n        if: " + condition + "\n"
                        "        run: echo skipped\n"
                        "      - run: python -m unittest\n"
                    ),
                })
                job = payload["inventory"]["workflows"][0]["jobDetails"][0]
                self.assertTrue(job["active"])
                codes = {finding["code"] for finding in payload["findings"]}
                self.assertIn("delivery-checkout-missing", codes)
                self.assertIn("delivery-setup-missing", codes)

    def test_azure_top_level_step_condition_does_not_disable_synthetic_job(self):
        payload, _ = self._run({
            "azure-pipelines.yml": (
                "trigger: [main]\nsteps:\n- script: echo skipped\n  if: false\n"
                "- script: python -m unittest\n"
            ),
        })
        job = payload["inventory"]["workflows"][0]["jobDetails"][0]
        self.assertTrue(job["active"])
        self.assertIn("delivery-setup-missing", {item["code"] for item in payload["findings"]})

    def test_job_false_condition_stays_inactive(self):
        for indent in ("    ", "      "):
            with self.subTest(indent=len(indent)):
                payload, _ = self._run({
                    ".github/workflows/ci.yml": (
                        "on: push\njobs:\n  test:\n" + indent + "if: ${{ false }}\n"
                        + indent + "steps:\n" + indent + "  - run: python -m unittest\n"
                    ),
                })
                self.assertFalse(payload["inventory"]["workflows"][0]["jobDetails"][0]["active"])
                codes = {finding["code"] for finding in payload["findings"]}
                self.assertNotIn("delivery-checkout-missing", codes)
                self.assertNotIn("delivery-setup-missing", codes)

    def test_multiline_commands_preserve_runtime_and_publish_evidence(self):
        for marker in ("|", ">", "|-", ">+", "|2-"):
            for provider in ("github", "azure-bash", "azure-script", "azure-pwsh", "gitlab"):
                with self.subTest(provider=provider, marker=marker):
                    if provider == "github":
                        path = ".github/workflows/ci.yml"
                        body = ("on: push\njobs:\n  test:\n    steps:\n"
                                "      - run: " + marker + "\n"
                                "          echo starting\n          python -m build\n"
                                "          npm publish\n"
                                "        name: metadata\n      - run: echo next\n")
                    elif provider.startswith("azure"):
                        path = "azure-pipelines.yml"
                        key = provider.split("-", 1)[1]
                        body = ("trigger: [main]\nsteps:\n- " + key + ": " + marker + "\n"
                                "    echo starting\n    python -m build\n    npm publish\n"
                                "  displayName: metadata\n- script: echo next\n")
                    else:
                        path = ".gitlab-ci.yml"
                        body = ("test:\n  script: " + marker + "\n"
                                "    echo starting\n    python -m build\n    npm publish\n"
                                "  after_script:\n    - echo after\n")
                    payload, _ = self._run({path: body})
                    job = payload["inventory"]["workflows"][0]["jobDetails"][0]
                    self.assertEqual(["echo starting", "python -m build", "npm publish"] +
                                     ([] if provider == "gitlab" else ["echo next"]), job["commands"])
                    self.assertTrue(job["release"])
                    codes = {finding["code"] for finding in payload["findings"]}
                    self.assertIn("delivery-setup-missing", codes)
                    if provider == "github":
                        self.assertIn("delivery-checkout-missing", codes)
                    else:
                        self.assertNotIn("delivery-checkout-missing", codes)

    def _job_findings(self, steps: str) -> dict[str, str]:
        payload, _ = self._run({
            ".github/workflows/ci.yml": "on: push\njobs:\n  job:\n    steps:\n" + steps})
        return {item["code"]: item["severity"] for item in payload["findings"]}

    _DOWNLOAD = ("      - uses: actions/download-artifact@v4\n"
                 "        with:\n          name: out\n          path: dist\n")

    def test_gh_job_naming_its_repo_and_a_downloaded_artifact_needs_no_checkout(self):
        findings = self._job_findings(
            self._DOWNLOAD
            + "      - run: |\n"
              "          gh release view \"$TAG\" --repo \"$REPO\" >/dev/null 2>&1 \\\n"
              "            || gh release create \"$TAG\" --repo \"$REPO\" --verify-tag \\\n"
              "                 --title \"t $TAG\" --notes \"a; b / c.md.\"\n"
              "          gh release upload \"$TAG\" dist/* --repo \"$REPO\" --clobber\n")
        self.assertNotIn("delivery-checkout-missing", findings)

    def test_jobs_that_read_the_repo_without_checkout_stay_errors(self):
        gh = "gh release upload \"$TAG\" dist/* --repo o/r"
        cases = {
            "unittest": "      - run: python -m unittest\n",
            "repo script": "      - run: python3 scripts/build.py\n",
            "make": "      - run: make test\n",
            "npm": "      - run: npm test\n",
            "gh without repo": self._DOWNLOAD + "      - run: gh release upload T dist/*\n",
            "gh without download": "      - run: " + gh + "\n",
            "gh file of the repo": self._DOWNLOAD + "      - run: gh release upload T CHANGELOG.md --repo o/r\n",
            "gh path outside download": self._DOWNLOAD + "      - run: gh release upload T out/x --repo o/r\n",
            "gh notes file": self._DOWNLOAD + "      - run: gh release create T --repo o/r --notes-file notes.txt\n",
            "gh substitution": self._DOWNLOAD + "      - run: gh release view \"$(cat VERSION)\" --repo o/r\n",
            "gh then make": self._DOWNLOAD + "      - run: gh release view T --repo o/r && make build\n",
            "gh after quoted semicolon": self._DOWNLOAD
            + "      - run: gh release view T --repo o/r --json \"a;b\"; make build\n",
            "local action": self._DOWNLOAD + "      - uses: ./.github/actions/x\n      - run: gh release view T --repo o/r\n",
            "gh api -F": self._DOWNLOAD + "      - run: gh api repos/o/r/releases -Fbody=@README.md\n",
            "gh api --field": self._DOWNLOAD + "      - run: gh api x --repo o/r --field=body=@README.md\n",
            "gh repo create source": self._DOWNLOAD + "      - run: gh repo create o/r --source=.\n",
            "gh upload dotdot": self._DOWNLOAD + "      - run: gh release upload v1 dist/../README.md --repo o/r\n",
            "gh upload clobber var": self._DOWNLOAD + "      - run: gh release upload v1 --repo o/r --clobber $F\n",
            "gh upload clobber quoted": self._DOWNLOAD
            + "      - run: gh release upload v1 --repo o/r --clobber 'my file.zip'\n",
            "gh unknown flag": self._DOWNLOAD + "      - run: gh release upload v1 dist/* --repo o/r --bogus\n",
            "gh unknown subcommand": self._DOWNLOAD + "      - run: gh release delete v1 --repo o/r\n",
        }
        for name, steps in cases.items():
            with self.subTest(name):
                self.assertEqual("error", self._job_findings(steps).get("delivery-checkout-missing"))

    def test_python_script_without_setup_is_a_warning_and_the_rest_stays_an_error(self):
        checkout = "      - uses: actions/checkout@v4\n"
        warned = ("      - run: python3 scripts/a.py --x 1 \\\n          --y 2\n",
                  "      - run: FOO=1 python scripts/a.py && python3 b.py\n")
        for steps in warned:
            with self.subTest(steps):
                findings = self._job_findings(checkout + steps)
                self.assertEqual("warning", findings["delivery-setup-missing"])
                self.assertNotIn("delivery-checkout-missing", findings)
        errors = ("      - run: python -m unittest\n", "      - run: python3 -c 'print(1)'\n",
                  "      - run: pip install x\n", "      - run: python3 a.py && npm ci\n",
                  "      - run: python3\n", "      - run: python3 -m pytest a.py\n")
        for steps in errors:
            with self.subTest(steps):
                self.assertEqual("error", self._job_findings(checkout + steps)["delivery-setup-missing"])

    def _setup_missing(self, command: str, **files: str) -> str | None:
        workflow = ("on: push\njobs:\n  job:\n    steps:\n      - uses: actions/checkout@v4\n"
                    "      - run: " + command + "\n")
        payload, _ = self._run({".github/workflows/ci.yml": workflow,
                                **{name.replace("__", "/") + ".py": text for name, text in files.items()}})
        return next((item["severity"] for item in payload["findings"]
                     if item["code"] == "delivery-setup-missing"), None)

    def test_a_python_job_on_the_standard_library_needs_no_setup(self):
        files = {"tools__pkg__run": "import json\nfrom pkg import other\n\ndef f():\n    import yaml\n",
                 "tools__pkg__other": "import sys\n"}
        for command in ('python3 -I tools/pkg/run.py', 'python3 -m pkg.run --x',
                        'python3 "${DIR}/copy/tools/pkg/run.py"', 'x=$(python3 -m pkg.run)',
                        '|\n          tool="${DIR}/tools/pkg/run.py"\n          python3 "${tool}" go'):
            with self.subTest(command):
                self.assertIsNone(self._setup_missing(command, **files))

    def test_a_python_job_that_may_need_a_package_still_reports(self):
        files = {"pkg__run": "from pkg import other\n", "pkg__other": "import yaml\n"}
        self.assertEqual("warning", self._setup_missing("python3 pkg/run.py", **files))
        self.assertEqual("error", self._setup_missing('python3 "${unknown}"', **files))
        self.assertEqual("error", self._setup_missing("python3 -m pkg.run", **files))
        self.assertEqual("error", self._setup_missing("python3 -m unittest", **files))

    def test_a_relative_import_or_a_path_outside_the_repository_is_not_taken_on_trust(self):
        files = {"pkg__run": "from .types import x\n", "pkg__types": "import yaml\n"}
        self.assertEqual("warning", self._setup_missing("python3 pkg/run.py", **files))
        self.assertEqual("warning", self._setup_missing("python3 ../run.py"))

    def test_a_command_in_a_substitution_is_read_by_its_own_first_word(self):
        self.assertIsNone(self._setup_missing("state=$(databricks bundle validate -o json)"))
        for command in ("x=$(npm view a)", "x=$(npm view a | head -1)", "x=$(pwd) npm ci",
                        'x="$(date)" && npm ci'):
            with self.subTest(command):
                self.assertEqual("error", self._setup_missing(command))

    def test_a_steps_template_or_the_uv_installer_sets_the_runtime_up(self):
        job = "jobs:\n- job: a\n  steps:\n  - template: env.yml\n  - script: uv run x\n"
        install = "steps:\n- bash: curl -LsSf https://astral.sh/uv/0.1.2/install.sh | sh\n"
        for templates, expected in (({"env": install}, []), ({}, []),
                                    ({"env": "steps:\n- bash: echo\n"}, ["delivery-setup-missing"])):
            with self.subTest(templates=templates):
                _workflow, findings = self._azure(job, **templates)
                self.assertEqual(expected, [code for code, *_ in findings
                                            if code == "delivery-setup-missing"])

    def test_a_read_template_with_expression_names_is_not_an_unreachable_trigger(self):
        body = "extends:\n  template: a.yml\n"
        _workflow, findings = self._azure(body, a="stages:\n- stage: s_${{ parameters.n }}\n")
        self.assertEqual([], findings)
        _workflow, findings = self._azure(body)
        self.assertEqual(["delivery-trigger-unreachable"], [code for code, *_ in findings])

    def test_a_runtime_inside_a_quoted_command_still_needs_setup(self):
        checkout = "      - uses: actions/checkout@v4\n"
        flagged = (
            ('"echo hi && npm ci"', 'echo hi && npm ci'),
            ("'cd web && pytest -q'", 'cd web && pytest -q'),
            ('bash -c "cd x && npm ci"', 'bash -c "cd x && npm ci"'),
            ("sh -ec 'cd x; npm ci'", "sh -ec 'cd x; npm ci'"),
            ('"echo \\"a\\" && npm ci"', 'echo "a" && npm ci'),
            ("'echo ''a b'' && npm ci'", "echo 'a b' && npm ci"),
        )
        for quoted, bare in flagged:
            with self.subTest(quoted):
                self.assertEqual("error", self._job_findings(
                    checkout + "      - run: " + quoted + "\n")["delivery-setup-missing"])
                self.assertEqual("error", self._job_findings(
                    checkout + "      - run: " + bare + "\n")["delivery-setup-missing"])
        payload, _ = self._run({".github/workflows/ci.yml": (
            "on: push\njobs:\n  job:\n    steps:\n" + checkout + "      - run: \"echo hi && npm ci\"\n")})
        self.assertEqual(["echo hi && npm ci"],
                         payload["inventory"]["workflows"][0]["jobDetails"][0]["commands"])

    def test_the_command_of_shell_c_is_found_after_options_that_take_a_value(self):
        checkout = "      - uses: actions/checkout@v4\n"
        groupings = (
            "-c", "-ec", "-lc", "-euo pipefail -c", "-euxo pipefail -c", "-eu -o pipefail -c",
            "-o errexit -o pipefail -c", "-oo errexit pipefail -c", "+o posix -c", "-euoc pipefail",
            "-ceuo pipefail", "-c -e", "-c -o pipefail", "-c --", "-o pipefail -c -",
        )
        bash_only = (
            "-O extglob -c", "+O extglob -c", "-eO extglob -o pipefail -c", "--rcfile f -c",
            "--init-file f -euo pipefail -c", "-rcfile f -c", "--norc -c", "-norc -c", "-login -c",
            "--noprofile --norc -euo pipefail -c", "-e -rcfile", "--rcfile - -c", "--rcfile -- -c",
            "--init-file - -c", "--init-file -- -c",
        )
        shells = [("bash", options) for options in groupings + bash_only]
        # BusyBox `sh` ignores `--rcfile` and `--init-file`; the `-c` after them is its own option.
        busybox = ("--rcfile -c", "--init-file -ec", "--rcfile -euo pipefail -c", "-c --rcfile")
        shells += [("sh", options) for options in groupings + busybox]
        for shell, options in shells:
            with self.subTest(shell=shell, options=options):
                self.assertEqual("error", self._job_findings(
                    checkout + f"      - run: {shell} {options} \"cd x && npm ci\"\n"
                ).get("delivery-setup-missing"))
                self.assertNotIn("delivery-setup-missing", self._job_findings(
                    checkout + f"      - run: {shell} {options} \"echo 'npm ci; pytest'\"\n"))

    def test_a_script_file_or_an_option_value_is_not_the_command_of_shell_c(self):
        checkout = "      - uses: actions/checkout@v4\n"
        quiet = (
            "bash -euo pipefail x.sh", "bash -euo pipefail x.sh -c 'npm ci'", "bash -login x.sh -c 'npm ci'",
            "bash --rcfile npm x.sh", "bash -O extglob x.sh 'npm ci'", "bash -euo pipefail -c",
            "bash -euo pipefail -c 'echo hi' npm", "bash -- x.sh -c 'npm ci'", "bash -restricted 'npm ci'",
            "echo bash -euo pipefail -c 'npm ci'",
        )
        for command in quiet:
            with self.subTest(command):
                self.assertNotIn("delivery-setup-missing", self._job_findings(
                    checkout + "      - run: " + command + "\n"))

    def test_quoted_prose_and_shell_quotes_do_not_become_a_runtime(self):
        checkout = "      - uses: actions/checkout@v4\n"
        quiet = (
            "\"echo 'npm ci'\"", "'echo \"a && npm ci\"'", "echo 'a; npm ci'", 'echo "npm ci; pytest"',
            "bash -c 'echo npm ci'", 'sh -c "echo hi; echo bye"', "bash scripts/x.sh",
            '"echo hi"', "bash -c",
        )
        for command in quiet:
            with self.subTest(command):
                self.assertNotIn("delivery-setup-missing", self._job_findings(
                    checkout + "      - run: " + command + "\n"))
        block = checkout + "      - run: |\n          'echo a; npm ci'\n"
        self.assertNotIn("delivery-setup-missing", self._job_findings(block))

    def test_absent_is_explicit_not_applicable(self):
        payload, code = self._run({})
        self.assertEqual(0, code)
        self.assertEqual("not-applicable", payload["applicability"]["state"])
        self.assertIsNone(payload["inventory"])
        self.assertEqual([], payload["findings"])

    def test_config_without_delivery_namespace_is_not_applicable(self):
        payload, code = self._run({".claude/quenching.json": "{}\n"})
        self.assertEqual(0, code)
        self.assertEqual("not-applicable", payload["applicability"]["state"])
        self.assertIsNone(payload["inventory"])
        self.assertEqual([], payload["findings"])

    def test_declared_delivery_without_workflow_is_applicable(self):
        payload, code = self._run({".claude/quenching.json": '{"delivery": {}}\n'})
        self.assertEqual(1, code)
        self.assertEqual("applicable", payload["applicability"]["state"])
        self.assertEqual([], payload["inventory"]["workflows"])
        self.assertEqual("delivery-provider-policy", payload["findings"][0]["code"])

    def test_azure_top_level_steps_prove_job_checkout_setup_and_runtime(self):
        payload, code = self._run({
            "azure-pipelines.yml": (
                "trigger: [main]\n"
                "steps:\n"
                "- checkout: self\n"
                "- task: UsePythonVersion@0\n"
                "  inputs:\n"
                "    versionSpec: '3.12'\n"
                "- script: python -m unittest\n"
            ),
        })
        self.assertEqual(0, code)
        workflow = payload["inventory"]["workflows"][0]
        self.assertEqual("azure", workflow["provider"])
        self.assertEqual(["default"], workflow["jobs"])
        job = workflow["jobDetails"][0]
        self.assertTrue(job["checkout"])
        self.assertTrue(job["setup"])
        self.assertEqual(["python:3.12"], job["runtimes"])
        self.assertEqual(["python -m unittest"], job["commands"])
        self.assertEqual([], payload["findings"])

    def test_an_azure_pipeline_in_any_folder_is_a_workflow_and_its_template_is_not(self):
        payload, code = self._run({
            "azure_pipelines/release/pipeline.yml": (
                "trigger: [main]\n"
                "stages:\n"
                "- ${{ if true }}:\n"
                "  - template: build.yml\n"
                "- stage: ship\n"
                "  dependsOn: build\n"
                "  jobs:\n"
                "  - deployment: ship\n"
                "    steps:\n"
                "    - template: notify.yml\n"
            ),
            "azure_pipelines/release/build.yml": "stages:\n- stage: build\n",
            "azure_pipelines/release/notify.yml": "steps:\n- script: ./notify\n",
        })
        self.assertEqual("azure", payload["applicability"]["provider"])
        self.assertEqual([("azure_pipelines/release/pipeline.yml", ["ship", "template:build.yml"])],
                         [(w["path"], w["jobs"]) for w in payload["inventory"]["workflows"]])
        self.assertEqual(([], 0), (payload["findings"], code))

    def test_a_file_a_dynamic_path_may_name_stays_listed_and_only_checkout_drops_to_a_warning(self):
        payload, _code = self._run({
            "ci/p.yml": "trigger: [main]\njobs:\n- template: jobs/${{ parameters.os }}.yml\n",
            "ci/jobs/linux.yml": ("jobs:\n- job: a\n  dependsOn: typo\n  steps:\n"
                                  "  - checkout: none\n  - script: make\n"),
        })
        rows = {w["path"]: w.get("mayBeTemplateOf") for w in payload["inventory"]["workflows"]}
        self.assertEqual({"ci/p.yml": None, "ci/jobs/linux.yml": ["ci/p.yml"]}, rows)
        severities = {f["code"]: f["severity"] for f in payload["findings"]
                      if f["path"] == "ci/jobs/linux.yml"}
        self.assertEqual("warning", severities["delivery-checkout-missing"])
        self.assertEqual("error", severities["delivery-stage-unreachable"])

    def _azure(self, body, **templates):
        files = {"ci/p.yml": "trigger: [main]\n" + body}
        files |= {f"ci/{name}.yml": text for name, text in templates.items()}
        payload, _code = self._run(files)
        workflow = next(w for w in payload["inventory"]["workflows"] if w["path"] == "ci/p.yml")
        return workflow, [(f["code"], f["severity"], f["message"]) for f in payload["findings"]]

    SHIP = "- stage: ship\n  dependsOn: {need}\n  jobs:\n  - deployment: ship\n    steps: []\n"

    def test_a_depends_on_is_judged_with_the_names_the_templates_declare(self):
        body = "stages:\n- template: a.yml\n" + self.SHIP
        nested = {"a": "stages:\n- {template: b.yml}\n", "b": "stages:\n- stage: build  # note\n"}
        workflow, findings = self._azure(body.format(need="build"), **nested)
        self.assertEqual((["build"], []), (workflow["jobDetails"][0]["needs"], findings))
        workflow, findings = self._azure(body.format(need="typo"), **nested)
        self.assertNotIn("unreadTemplates", workflow)
        self.assertEqual([("delivery-stage-unreachable", "error",
                           "job `ship` cannot reach its declared predecessor(s): typo")], findings)

    def test_a_template_that_cannot_be_read_relaxes_the_depends_on_and_is_named(self):
        dynamic = {"a": "stages:\n- stage: ${{ parameters.name }}\n"}
        for ref, templates in (("a.yml@tools", {}), ("${{ parameters.path }}", {}), ("gone.yml", {}),
                               ("a.yml", dynamic)):
            with self.subTest(ref=ref):
                workflow, findings = self._azure(
                    f"stages:\n- template: {ref}\n" + self.SHIP.format(need="typo"), **templates)
                self.assertEqual([ref], workflow["unreadTemplates"])
                self.assertEqual([("delivery-stage-unreachable", "warning")], [f[:2] for f in findings])
                self.assertIn(ref, findings[0][2])

    def test_a_steps_template_never_excuses_a_depends_on(self):
        workflow, findings = self._azure(
            "jobs:\n- job: a\n  dependsOn: typo\n  steps:\n  - template: gone.yml@tools\n")
        self.assertEqual([("delivery-stage-unreachable", "error")], [f[:2] for f in findings])

    def test_an_azure_pipeline_made_only_of_templates_has_a_path_to_its_jobs(self):
        base = {"base": "stages:\n- stage: a\n"}
        for body in ("extends:\n  template: base.yml\n", "extends: {template: base.yml}\n",
                     "stages: [{template: base.yml}]\n"):
            with self.subTest(body=body):
                workflow, findings = self._azure(body, **base)
                self.assertEqual((["template:base.yml"], []), (workflow["jobs"], findings))
        _workflow, findings = self._azure("jobs:\n- template: base.yml@shared\n")
        self.assertEqual([("delivery-trigger-unreachable", "warning")], [f[:2] for f in findings])
        _workflow, findings = self._azure("jobs:\n- template: base.yml\n", base="parameters: []\n")
        self.assertEqual([("delivery-trigger-unreachable", "error")], [f[:2] for f in findings])

    def test_an_azure_pipeline_of_phases_exposes_its_jobs(self):
        workflow, findings = self._azure("phases:\n- phase: a\n- phase: b\n  dependsOn: a\n")
        self.assertEqual((["a", "b"], []), (workflow["jobs"], findings))

    def test_an_azure_job_checks_out_by_default_and_a_deployment_does_not(self):
        job = "jobs:\n- job: a\n  steps:\n"
        deployment = ("jobs:\n- deployment: a\n  strategy:\n    runOnce:\n      deploy:\n"
                      "        steps:\n")
        run = "  - script: make\n"
        deploy = "        - script: make\n"
        for name, body, missing in (
                ("job", job + run, False),
                ("top-level steps", "steps:\n- script: make\n", False),
                ("none", job + "  - checkout: none\n" + run, True),
                ("flow none", job + "  - {checkout: 'none'}\n" + run, True),
                ("another repository", job + "  - checkout: tools\n" + run, True),
                ("none in a template", job + "  - template: skip.yml\n" + run, True),
                ("deployment", deployment + deploy, True),
                ("deployment with self", deployment + "        - checkout: self\n" + deploy, False),
                ("deployment with self in a template",
                 deployment + "        - template: own.yml\n" + deploy, False)):
            with self.subTest(name):
                _workflow, findings = self._azure(
                    body, skip="steps:\n- checkout: none\n", own="steps:\n- checkout: self\n")
                self.assertEqual(missing, "delivery-checkout-missing" in [f[0] for f in findings])

    def test_an_azure_checkout_the_file_cannot_settle_is_said_not_to_be_known(self):
        steps = "jobs:\n- job: a\n  steps:\n"
        run = "  - script: make\n"
        deployment = "jobs:\n- deployment: a\n  strategy:\n    runOnce:\n      deploy:\n        steps:\n"
        for name, body, expected in (
                ("expression", steps + "  - checkout: ${{ parameters.repo }}\n" + run, "warning"),
                ("value below", steps + "  - checkout:\n      none\n" + run, "error"),
                ("self below", steps + "  - checkout:\n      self\n" + run, None),
                ("comment", steps + "  # {checkout: none}\n  - script: make  # - checkout: none\n", None),
                ("comment in a deployment", deployment + "        # {checkout: self}\n        - script: make\n",
                 "error"),
                ("other repository's steps", steps + "  - template: s.yml@tools\n" + run, "warning"),
                ("missing steps", steps + "  - template: gone.yml\n" + run, "warning"),
                ("dynamic steps", steps + "  - template: ${{ parameters.s }}\n" + run, "warning"),
                ("unread after none", steps + "  - checkout: none\n  - template: gone.yml\n" + run, "error"),
                ("unread variables", "jobs:\n- job: a\n  variables:\n  - template: gone.yml\n  steps:\n"
                 + run, None),
                ("unread jobs after", steps + run + "- template: gone.yml\n", None)):
            with self.subTest(name):
                _workflow, findings = self._azure(body)
                found = [f[1] for f in findings if f[0] == "delivery-checkout-missing"]
                self.assertEqual([expected] if expected else [], found)

    def test_azure_named_jobs_prove_dependency_chain(self):
        payload, code = self._run({
            "azure-pipelines.yml": (
                "trigger: [main]\n"
                "jobs:\n"
                "- job: build\n"
                "  steps:\n"
                "  - checkout: self\n"
                "  - task: UsePythonVersion@0\n"
                "    inputs:\n"
                "      versionSpec: '3.12'\n"
                "  - script: python -m build\n"
                "- deployment: deploy\n"
                "  dependsOn: build\n"
                "  steps:\n"
                "  - checkout: self\n"
                "  - task: UsePythonVersion@0\n"
                "    inputs:\n"
                "      versionSpec: '3.12'\n"
                "  - script: python -m deploy\n"
            ),
        })
        self.assertEqual(0, code)
        workflow = payload["inventory"]["workflows"][0]
        self.assertEqual("azure", workflow["provider"])
        self.assertEqual(["build", "deploy"], workflow["jobs"])
        self.assertEqual([[], ["build"]],
                         [job["needs"] for job in workflow["jobDetails"]])
        self.assertEqual([], payload["findings"])

    def test_conformant_workflow_is_stable_and_read_only(self):
        payload, code = self._run({
            ".github/workflows/ci.yml": (
                "name: CI\non: [push, pull_request]\nconcurrency:\n  group: ci\n  cancel-in-progress: true\njobs:\n"
                "  test:\n    runs-on: ubuntu-latest\n    timeout-minutes: 10\n    steps:\n"
                "      - uses: actions/checkout@v4\n"
                "      - uses: actions/setup-python@v5\n"
                "        with:\n          python-version: '3.11'\n"
                "      - run: python -m unittest\n"
            ),
        })
        self.assertEqual(0, code)
        self.assertTrue(payload["ok"])
        self.assertEqual([".github/workflows/ci.yml"],
                         [item["path"] for item in payload["inventory"]["workflows"]])
        self.assertEqual([], payload["findings"])

    def test_structural_findings_cover_pipeline_reachability_and_provenance(self):
        payload, code = self._run({
            ".github/workflows/broken.yml": (
                "name: Broken\non: push\njobs:\n"
                "  test:\n    needs: missing\n    steps:\n      - run: pytest\n"
                "  py310:\n    steps:\n      - uses: actions/checkout@v4\n"
                "        - uses: actions/setup-python@v5\n"
                "          python-version: '3.10'\n"
                "  py311:\n    steps:\n      - uses: actions/checkout@v4\n"
                "        - uses: actions/setup-python@v5\n"
                "          python-version: '3.11'\n"
                "  release:\n    needs: missing-release\n    steps:\n      - run: echo pending\n"
            ),
        })
        self.assertEqual(1, code)
        codes = {item["code"] for item in payload["findings"]}
        self.assertTrue({
            "delivery-stage-unreachable",
            "delivery-checkout-missing",
            "delivery-setup-missing",
            "delivery-runtime-drift",
            "delivery-release-unreachable",
        } <= codes)
        self.assertTrue(all(item["band"] == "Structural"
                            for item in payload["findings"]))

    def test_list_form_triggers_are_triggers(self):
        github, _ = self._run({
            ".github/workflows/ci.yml": (
                "name: CI\non:\n  - push\njobs:\n  test:\n    runs-on: ubuntu-latest\n"
                "    steps:\n      - run: echo ok\n"
            ),
        })
        azure, _ = self._run({
            "azure-pipelines.yml": "trigger:\n- main\nsteps:\n- script: echo ok\n",
        })
        self.assertEqual(["push"], github["inventory"]["workflows"][0]["triggers"])
        self.assertEqual(["main"], azure["inventory"]["workflows"][0]["triggers"])
        for payload in (github, azure):
            self.assertNotIn("delivery-trigger-unreachable",
                             {item["code"] for item in payload["findings"]})

    def test_trigger_none_is_no_trigger(self):
        for body in ("trigger: none\n", "trigger:\n- none\n"):
            payload, _ = self._run({
                "azure-pipelines.yml": body + "steps:\n- script: echo ok\n",
            })
            self.assertEqual([], payload["inventory"]["workflows"][0]["triggers"])
            self.assertNotIn("delivery-trigger-unreachable",
                          {item["code"] for item in payload["findings"]})

    def test_azure_pr_and_schedules_are_triggers_with_trigger_none(self):
        bodies = {
            "pr": "trigger: none\npr:\n- main\n",
            "pr-branches": "trigger: none\npr:\n  branches:\n    include:\n    - main\n",
            "schedules": "trigger: none\nschedules:\n- cron: '0 0 * * *'\n  branches:\n    include: [main]\n",
        }
        for name, body in bodies.items():
            payload, _ = self._run({
                "azure-pipelines.yml": body + "steps:\n- script: echo ok\n",
            })
            self.assertNotEqual([], payload["inventory"]["workflows"][0]["triggers"], name)
            self.assertNotIn("delivery-trigger-unreachable",
                             {item["code"] for item in payload["findings"]}, name)

    def test_azure_pr_none_lists_no_trigger_and_is_not_reported(self):
        for body in ("trigger: none\npr: none\n", "trigger: none\npr:\n- none\n"):
            payload, _ = self._run({
                "azure-pipelines.yml": body + "steps:\n- script: echo ok\n",
            })
            self.assertEqual([], payload["inventory"]["workflows"][0]["triggers"])
            self.assertNotIn("delivery-trigger-unreachable",
                          {item["code"] for item in payload["findings"]})

    def test_github_schedule_in_on_is_a_trigger(self):
        for on in ("on:\n  schedule:\n    - cron: '0 0 * * *'\n", "on: schedule\n"):
            payload, _ = self._run({
                ".github/workflows/nightly.yml": (
                    "name: N\n" + on + "jobs:\n  t:\n    runs-on: ubuntu-latest\n"
                    "    steps:\n      - run: echo ok\n"),
            })
            self.assertEqual(["schedule"], payload["inventory"]["workflows"][0]["triggers"])
            self.assertNotIn("delivery-trigger-unreachable",
                             {item["code"] for item in payload["findings"]})

    def test_quoted_on_key_is_a_trigger(self):
        for key in ('"on"', "'on'"):
            payload, code = self._run({
                ".github/workflows/ci.yml": (
                    "name: CI\n" + key + ":\n  push:\n    branches: [main]\njobs:\n"
                    "  t:\n    runs-on: ubuntu-latest\n    timeout-minutes: 10\n    steps:\n"
                    "      - uses: actions/checkout@v4\n      - run: echo ok\n"),
            })
            self.assertEqual(["push"], payload["inventory"]["workflows"][0]["triggers"], key)
            self.assertNotIn("delivery-trigger-unreachable",
                             {item["code"] for item in payload["findings"]}, key)
            self.assertEqual(0, code, key)

    def test_absent_trigger_key_is_the_platform_default_push(self):
        cases = {
            "azure": ("azure-pipelines.yml",
                      "pool:\n  vmImage: ubuntu-latest\nsteps:\n- checkout: self\n- script: echo ok\n"),
            "gitlab": (".gitlab-ci.yml", "test:\n  script:\n    - echo ok\n"),
        }
        for name, (path, body) in cases.items():
            payload, code = self._run({path: body})
            self.assertEqual(["push"], payload["inventory"]["workflows"][0]["triggers"], name)
            self.assertNotIn("delivery-trigger-unreachable",
                             {item["code"] for item in payload["findings"]}, name)
            self.assertEqual(0, code, name)

    def test_github_job_container_is_setup(self):
        for container in ("    container: python:3.12-slim\n",
                          "    container:\n      image: python:3.12-slim\n"):
            payload, code = self._run({
                ".github/workflows/ci.yml": (
                    "on: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    timeout-minutes: 10\n" + container
                    + "    steps:\n      - uses: actions/checkout@v4\n"
                    "      - run: python -m unittest\n"),
            })
            job = payload["inventory"]["workflows"][0]["jobDetails"][0]
            self.assertTrue(job["setup"], container)
            self.assertNotIn("delivery-setup-missing",
                             {item["code"] for item in payload["findings"]}, container)
            self.assertEqual(0, code, container)

    def test_matrix_setup_uv_and_bash_only_jobs_raise_no_false_errors(self):
        payload, code = self._run({
            ".github/workflows/ci.yml": (
                "name: CI\non:\n  push:\n    branches: [main]\njobs:\n"
                "  gate:\n    strategy:\n      matrix:\n"
                "        python-version: ['3.11', '3.13']\n    steps:\n"
                "      - uses: actions/checkout@v4\n"
                "      - uses: actions/setup-python@v5\n"
                "        with:\n          python-version: ${{ matrix.python-version }}\n"
                "      - run: python -m unittest\n"
                "  lint:\n    steps:\n      - uses: actions/checkout@v4\n"
                "      - uses: astral-sh/setup-uv@v5\n"
                "      - run: uv run ruff check .\n"
                "  functional:\n    steps:\n      - uses: actions/checkout@v4\n"
                "      - run: bash scripts/check.sh\n"
            ),
        })
        self.assertEqual([], [item for item in payload["findings"]
                              if item["severity"] == "error"])
        gate = payload["inventory"]["workflows"][0]["jobDetails"][0]
        self.assertEqual(["python:matrix:3.11", "python:matrix:3.13"], gate["runtimes"])

    def test_rustup_toolchain_install_is_setup_provenance(self):
        payload, _ = self._run({
            ".github/workflows/ci.yml": (
                "name: CI\non: push\njobs:\n"
                "  check:\n    steps:\n      - uses: actions/checkout@v4\n"
                "      - run: rustup toolchain install\n"
                "        working-directory: desktop\n"
                "      - run: cargo check --locked\n"
            ),
        })
        self.assertEqual([], [item["code"] for item in payload["findings"]
                              if item["code"] == "delivery-setup-missing"])

    def test_cargo_without_any_setup_still_reports(self):
        payload, _ = self._run({
            ".github/workflows/ci.yml": (
                "name: CI\non: push\njobs:\n"
                "  check:\n    steps:\n      - uses: actions/checkout@v4\n"
                "      - run: rustup --version\n"
                "      - run: cargo check --locked\n"
            ),
        })
        self.assertIn("delivery-setup-missing", [item["code"] for item in payload["findings"]])

    def test_real_runtime_drift_still_reports_beside_a_matrix(self):
        payload, _ = self._run({
            ".github/workflows/ci.yml": (
                "name: CI\non: push\njobs:\n"
                "  gate:\n    steps:\n      - uses: actions/checkout@v4\n"
                "      - uses: actions/setup-python@v5\n"
                "        with:\n          python-version: ['3.11', '3.13']\n"
                "      - run: pytest\n"
                "  old:\n    steps:\n      - uses: actions/checkout@v4\n"
                "      - uses: actions/setup-python@v5\n"
                "        with:\n          python-version: '3.9'\n"
                "      - run: pytest\n"
            ),
        })
        self.assertIn("delivery-runtime-drift", {item["code"] for item in payload["findings"]})

    def test_judgement_findings_preserve_owner_boundaries(self):
        payload, code = self._run({
            ".github/workflows/release.yml": (
                "name: Release\non: push\npermissions:\n  contents: write\njobs:\n"
                "  publish:\n    environment: production\n    steps:\n"
                "      - uses: actions/checkout@v4\n"
                "      - uses: actions/setup-python@v5\n"
                "      - run: python -m build && twine upload dist/*\n"
            ),
        })
        self.assertEqual(1, code)
        codes = {item["code"] for item in payload["findings"]}
        self.assertEqual({"delivery-environment-policy", "delivery-publish-scope",
                          "delivery-permission-policy"}, codes)
        self.assertTrue(all(item["band"] == "Judgement"
                            for item in payload["findings"]))

    def _permission_findings(self, workflow_permissions: str, job_permissions: str = "") -> list[dict]:
        payload, _ = self._run({
            ".github/workflows/ci.yml": (
                f"name: CI\non: push\n{workflow_permissions}jobs:\n"
                f"  test:\n{job_permissions}    steps:\n"
                "      - uses: actions/checkout@v4\n"
                "      - uses: actions/setup-python@v5\n"
                "      - run: pytest\n"
            ),
        })
        return [item for item in payload["findings"]
                if item["code"] == "delivery-permission-policy"]

    def test_read_only_permissions_are_not_a_finding(self):
        for workflow_permissions, job_permissions in (
                ("permissions:\n  contents: read\n", ""),
                ("permissions:\n  contents: read\n  issues: none\n",
                 "    permissions:\n      contents: read\n"),
                ("permissions: read-all\n", ""),
                ("permissions: {}\n", "    permissions: {}\n")):
            with self.subTest(workflow=workflow_permissions, job=job_permissions):
                self.assertEqual([], self._permission_findings(workflow_permissions,
                                                               job_permissions))

    def test_permissions_above_read_remain_a_judgement_finding(self):
        for workflow_permissions, job_permissions, elevated in (
                ("permissions:\n  contents: read\n  pull-requests: write\n", "",
                 "pull-requests:write"),
                ("permissions: write-all\n", "", "write-all"),
                ("", "    permissions:\n      contents: write\n", "contents:write"),
                ("permissions:\n  contents: ${{ inputs.level }}\n", "",
                 "contents:${{ inputs.level }}")):
            with self.subTest(workflow=workflow_permissions, job=job_permissions):
                findings = self._permission_findings(workflow_permissions, job_permissions)
                self.assertTrue(findings)
                self.assertTrue(all(item["band"] == "Judgement" for item in findings))
                self.assertTrue(all(elevated in item["message"] for item in findings))

    def test_second_provider_equivalent_target_uses_gitlab_shape(self):
        payload, code = self._run({
            ".gitlab-ci.yml": (
                "workflow:\n  rules:\n    - if: $CI_COMMIT_BRANCH\n"
                "stages:\n  - build\n  - release\n"
                "build:\n  stage: build\n  image: python:3.12\n  script:\n"
                "    - python -m build\n"
                "release:\n  stage: release\n  needs: [build]\n"
                "  image: python:3.12\n  script:\n    - echo complete\n"
            ),
        })
        self.assertEqual(0, code)
        workflow = payload["inventory"]["workflows"][0]
        self.assertEqual("gitlab", workflow["provider"])
        self.assertEqual(["build", "release"], workflow["jobs"])
        self.assertEqual(["build", "release"], workflow["stages"])
        self.assertEqual(["python:3.12", "python:3.12"],
                         [runtime for job in workflow["jobDetails"]
                          for runtime in job["runtimes"]])
        self.assertEqual([], payload["findings"])

    def test_unmeasured_provider_is_not_reported_as_conformant(self):
        payload, code = self._run({
            ".claude/quenching.json": '{"delivery": {"provider": "jenkins"}}\n',
        })
        self.assertEqual(1, code)
        self.assertEqual("applicable", payload["applicability"]["state"])
        self.assertEqual([], payload["inventory"]["workflows"])
        self.assertEqual("delivery-provider-policy", payload["findings"][0]["code"])


class CiWasteReads(unittest.TestCase):
    CODES = {"delivery-run-not-cancelled", "delivery-no-time-limit", "delivery-sum-job-skippable"}

    def _read(self, path: str, content: str) -> tuple[set[str], list[dict]]:
        payload, _ = DeliveryResults._run(self, {path: content})
        return ({item["code"] for item in payload["findings"]} & self.CODES, payload["findings"])

    def _github(self, content: str) -> set[str]:
        return self._read(".github/workflows/ci.yml", content)[0]

    def _job(self, name: str = "test", extra: str = "    timeout-minutes: 10\n",
             run: str = "make test") -> str:
        return (f"  {name}:\n    runs-on: ubuntu-latest\n{extra}    steps:\n"
                f"      - uses: actions/checkout@v4\n      - run: {run}\n")

    def test_github_run_of_an_old_commit_is_not_cancelled(self):
        for concurrency in ("", "concurrency: ci-${{ github.ref }}\n",
                            "concurrency:\n  group: ci\n  cancel-in-progress: false\n"):
            with self.subTest(concurrency=concurrency):
                self.assertEqual({"delivery-run-not-cancelled"}, self._github(
                    "on: [pull_request]\n" + concurrency + "jobs:\n" + self._job()))

    def test_a_block_that_does_not_cancel_is_changed_not_repeated(self):
        for head, extra in (("concurrency: ci\n", "    timeout-minutes: 5\n"),
                            ("", "    timeout-minutes: 5\n    concurrency: t\n"),
                            ("", "    timeout-minutes: 5\n")):
            with self.subTest(head=head, extra=extra):
                _, findings = self._read(".github/workflows/ci.yml",
                                         "on: [pull_request]\n" + head + "jobs:\n" + self._job(extra=extra))
                message = next(item["message"] for item in findings
                               if item["code"] == "delivery-run-not-cancelled")
                self.assertEqual("concurrency" in head + extra, "do not add a second one" in message)

    def test_github_cancellation_it_has_or_cannot_judge_is_left_out(self):
        cancel = "concurrency:\n  group: ci\n  cancel-in-progress: "
        for head in ("on: [pull_request]\n" + cancel + "true\n",
                     "on: [pull_request]\n" + cancel + "${{ github.event_name == 'pull_request' }}\n",
                     "on: [pull_request]\nconcurrency: {group: ci, cancel-in-progress: true}\n",
                     "on:\n  pull_request:\n    types: [closed]\n",
                     "on:\n  push:\n"):
            with self.subTest(head=head):
                self.assertEqual(set(), self._github(head + "jobs:\n" + self._job()))
        extra = ("    timeout-minutes: 10\n    concurrency:\n      group: t\n"
                 "      cancel-in-progress: true\n")
        self.assertEqual(set(), self._github("on: pull_request\njobs:\n" + self._job(extra=extra)))

    def test_a_commented_line_is_not_read(self):
        commented = "concurrency:\n  group: ci\n  # cancel-in-progress: true\n"
        self.assertEqual({"delivery-run-not-cancelled"}, self._github(
            "on: [pull_request]\n" + commented + "jobs:\n" + self._job()))
        extra = "    # timeout-minutes: 10\n"
        self.assertEqual({"delivery-no-time-limit"}, self._github("on: push\njobs:\n" + self._job(extra=extra)))

    def test_github_job_with_no_time_limit(self):
        codes, findings = self._read(".github/workflows/ci.yml",
                                     "on: push\njobs:\n" + self._job("slow", extra="")
                                     + self._job("bounded")
                                     + "  called:\n    uses: ./.github/workflows/other.yml\n")
        self.assertEqual({"delivery-no-time-limit"}, codes)
        message = next(item["message"] for item in findings if item["code"] == "delivery-no-time-limit")
        self.assertIn("on slow:", message)

    def _sum(self, extra: str, run: str) -> str:
        return ("on: push\njobs:\n" + self._job("part")
                + "  gate:\n    needs: [part]\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n"
                + extra + "    steps:\n" + run)

    def test_github_summing_job_that_can_be_skipped(self):
        reads = "      - run: test \"${{ needs.part.result }}\" = success\n"
        for extra, run in (("", "      - run: echo all green\n"), ("", reads),
                           ("    if: github.event_name == 'push'\n", reads)):
            with self.subTest(extra=extra, run=run):
                self.assertIn("delivery-sum-job-skippable", self._github(self._sum(extra, run)))

    def test_github_job_that_runs_on_failure_or_does_work_is_not_a_skippable_sum(self):
        reads = "      - run: test \"${{ needs.part.result }}\" = success\n"
        for extra, run in (("    if: always()\n", reads),
                           ("    if: ${{ !cancelled() }}\n", reads),
                           ("    if: failure()\n", "      - run: echo red\n"),
                           ("    if: needs.part.result == 'success'\n",
                            "      - uses: actions/checkout@v4\n      - run: make docs\n"),
                           ("    outputs:\n      v: x\n", "      - run: echo v\n")):
            with self.subTest(extra=extra, run=run):
                self.assertNotIn("delivery-sum-job-skippable", self._github(self._sum(extra, run)))

    def test_the_summing_job_as_pasted_raises_nothing(self):
        bands = (HERE.parent / "references" / "delivery-align" / "bands.md").read_text(encoding="utf-8")
        pasted = bands.split("list every part in `needs`:\n\n```yaml\n", 1)[1].split("```", 1)[0]
        parts = self._job("part-a") + self._job("part-b")
        _, findings = self._read(".github/workflows/ci.yml",
                                 "on: [push, pull_request]\nconcurrency:\n  group: ci\n"
                                 "  cancel-in-progress: true\njobs:\n" + parts + pasted)
        self.assertEqual([], findings)

    def test_a_job_that_only_prints_is_judged_as_any_job(self):
        for extra, steps in (("", "      - run: echo all green\n"), ("", "      - run: exit 1\n"),
                             ("    env:\n      BASH_ENV: ./x.sh\n", "      - run: echo a\n"),
                             ("    defaults:\n      run:\n        shell: make {0}\n",
                              "      - run: echo a\n")):
            with self.subTest(extra=extra, steps=steps):
                _, findings = self._read(".github/workflows/ci.yml",
                                         "on: push\njobs:\n  t:\n    runs-on: x\n    timeout-minutes: 5\n"
                                         + extra + "    steps:\n" + steps)
                self.assertIn("delivery-checkout-missing", {item["code"] for item in findings})

    def test_azure_reads_only_what_the_platform_does_not_already_cover(self):
        job = ("jobs:\n- job: test\n{limit}  steps:\n  - checkout: self\n  - script: make test\n"
               "    timeoutInMinutes: 0\n")
        codes, _ = self._read("azure-pipelines.yml",
                              "trigger: [main]\npr: [main]\n" + job.format(limit=""))
        self.assertEqual(set(), codes)
        codes, _ = self._read("azure-pipelines.yml",
                              "trigger: [main]\npr:\n  autoCancel: false\n  branches:\n"
                              "    include: [main]\n" + job.format(limit="  timeoutInMinutes: 0\n"))
        self.assertEqual({"delivery-run-not-cancelled", "delivery-no-time-limit"}, codes)


class FrozenDeliveryResults(unittest.TestCase):
    def test_golden_declares_all_result_classes(self):
        payload = json.loads(GOLDEN.read_text(encoding="utf-8"))
        self.assertEqual({"absent", "conformant", "mechanical", "structural",
                          "judgement", "not-measured"}, set(payload))
        self.assertEqual([], payload["mechanical"]["codes"])
        self.assertEqual({"delivery-stage-unreachable", "delivery-checkout-missing",
                          "delivery-setup-missing", "delivery-runtime-drift",
                          "delivery-release-unreachable"},
                         set(payload["structural"]["codes"]))
        self.assertEqual({"delivery-provider-policy", "delivery-environment-policy",
                          "delivery-publish-scope", "delivery-permission-policy",
                          "delivery-run-not-cancelled", "delivery-no-time-limit",
                          "delivery-sum-job-skippable"},
                         set(payload["judgement"]["codes"]))


class DeliveryCli(unittest.TestCase):
    def test_cli_routes_inventory_status_and_no_command(self):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(2, main(["--root", str(root)]))

            workflow = root / ".github" / "workflows" / "ci.yml"
            workflow.parent.mkdir(parents=True)
            workflow.write_text(
                "name: CI\non: [push, pull_request]\nconcurrency:\n  group: ci\n  cancel-in-progress: true\njobs:\n"
                "  test:\n    runs-on: ubuntu-latest\n    timeout-minutes: 10\n    steps:\n"
                "      - uses: actions/checkout@v4\n"
                "      - uses: actions/setup-python@v5\n"
                "        with:\n          python-version: '3.11'\n"
                "      - run: python -m unittest\n", encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(0, main(["--root", str(root), "inventory", "--json"]))
            self.assertEqual([".github/workflows/ci.yml"],
                             [item["path"] for item in json.loads(output.getvalue())["workflows"]])

            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(0, main(["--root", str(root), "status", "--json"]))
            self.assertTrue(json.loads(output.getvalue())["ok"])

            workflow.write_text(workflow.read_text(encoding="utf-8").replace(
                "      - uses: actions/checkout@v4\n", ""), encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(1, main(["--root", str(root), "doctor"]))
            self.assertIn("delivery-checkout-missing", output.getvalue())
            self.assertIn("[error  ]", output.getvalue())
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(0, main(["--root", str(root), "status"]))


if __name__ == "__main__":
    unittest.main()
