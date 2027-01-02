"""O desvio do `az` no Windows, dirigido em qualquer host por `os.name` e `which` mockados."""
import os
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401
from quenching.common import doctor, tools


class SpawnArgv(unittest.TestCase):
    def test_fora_do_windows_o_argv_e_identidade(self):
        with mock.patch.object(tools.os, "name", "posix"):
            self.assertEqual(tools.spawn_argv(["az", "version"]), ["az", "version"])

    def test_outra_ferramenta_no_windows_nao_muda(self):
        with mock.patch.object(tools.os, "name", "nt"), \
                mock.patch.object(tools.shutil, "which") as which:
            self.assertEqual(tools.spawn_argv(["gh", "pr", "list"]), ["gh", "pr", "list"])
        which.assert_not_called()

    def test_no_windows_o_az_vira_o_python_do_cli_com_o_argv_intacto(self):
        launcher = r"C:\AzureCLI\wbin\az.cmd"
        with mock.patch.object(tools.os, "name", "nt"), \
                mock.patch.object(tools.shutil, "which", return_value=launcher), \
                mock.patch.object(tools.os.path, "isfile", return_value=True):
            argv = tools.spawn_argv(["az", "repos", "pr", "create", "--title", "A & B %TEMP%"])
        self.assertEqual(argv, [r"C:\AzureCLI\python.exe", "-IBm", "azure.cli",
                                "repos", "pr", "create", "--title", "A & B %TEMP%"])

    def test_sem_lancador_o_argv_fica_como_esta(self):
        with mock.patch.object(tools.os, "name", "nt"), \
                mock.patch.object(tools.shutil, "which", return_value=None):
            self.assertEqual(tools.spawn_argv(["az", "version"]), ["az", "version"])

    def test_sem_o_python_ao_lado_do_lancador_o_argv_fica_como_esta(self):
        with mock.patch.object(tools.os, "name", "nt"), \
                mock.patch.object(tools.shutil, "which", return_value=r"C:\CLI\wbin\az.cmd"), \
                mock.patch.object(tools.os.path, "isfile", return_value=False):
            self.assertEqual(tools.spawn_argv(["az", "version"]), ["az", "version"])

    def test_argv_vazio_nao_quebra(self):
        with mock.patch.object(tools.os, "name", "nt"):
            self.assertEqual(tools.spawn_argv([]), [])


class SkipCurrentFolder(unittest.TestCase):
    def skip(self, os_name, before):
        with mock.patch.dict(tools.os.environ, before, clear=True), \
                mock.patch.object(tools.shutil, "which", tools._which), \
                mock.patch.object(tools.os, "name", os_name):
            tools.skip_current_folder()
            # Windows upper-cases the names `os.environ` lists, so the value is asked of it.
            return tools.os.environ.get(tools.CURRENT_FOLDER), tools.declared_env()

    def test_fora_do_windows_nada_muda(self):
        self.assertEqual((None, None), self.skip("posix", {"A": "1"}))

    def test_o_comando_declarado_recebe_o_ambiente_sem_a_variavel_que_o_cq_pos(self):
        value, declared = self.skip("nt", {"A": "1"})
        self.assertEqual("quenching", value)
        self.assertEqual({"A": "1"}, declared)

    def test_a_variavel_que_ja_estava_fica(self):
        value, declared = self.skip("nt", {tools.CURRENT_FOLDER: "1"})
        self.assertEqual("1", value)
        self.assertEqual(["1"], list(declared.values()))


class DeclaredProgram(unittest.TestCase):
    def on_windows(self, call):
        extensions = os.pathsep.join((".COM", ".EXE", ".BAT", ".CMD"))
        with mock.patch.object(tools.os, "name", "nt"), \
                mock.patch.dict(tools.os.environ, {"PATHEXT": extensions}):
            return call()

    def test_a_primeira_palavra_com_pasta_vira_absoluta_na_raiz(self):
        for first in ("tools/x.cmd", "./x.cmd"):
            with self.subTest(first=first):
                argv = self.on_windows(lambda: tools.program_from_root([first, "a/b"], "/repo"))
                self.assertEqual([os.path.abspath(os.path.join("/repo", first)), "a/b"], argv)

    def test_um_nome_so_e_fora_do_windows_ficam_como_estao(self):
        self.assertEqual(["x.cmd"], self.on_windows(lambda: tools.program_from_root(["x.cmd"], "/repo")))
        with mock.patch.object(tools.os, "name", "posix"):
            self.assertEqual(["a/x"], tools.program_from_root(["a/x"], "/repo"))
            self.assertEqual("", tools.top_program_hint("x", "/repo"))

    def test_a_recusa_nomeia_a_forma_quando_o_arquivo_esta_no_topo(self):
        with tempfile.TemporaryDirectory() as top:
            open(os.path.join(top, "gradlew.bat"), "w").close()
            for name in ("gradlew.bat", "gradlew"):
                with self.subTest(name=name):
                    self.assertIn("write `./gradlew.bat`",
                                  self.on_windows(lambda: tools.top_program_hint(name, top)))
            self.assertEqual("", self.on_windows(lambda: tools.top_program_hint("make", top)))

    def test_um_nome_em_bytes_vai_para_a_funcao_original(self):
        with mock.patch.object(tools, "_which", return_value=b"x") as which:
            self.assertEqual(b"x", tools._which_of_path(b"git"))
        which.assert_called_once()


class Doctor(unittest.TestCase):
    def test_o_doctor_acha_o_az_pelo_mesmo_which_do_spawn(self):
        def which(name):
            return r"C:\AzureCLI\wbin\az.cmd" if name == "az" else None

        with mock.patch.object(doctor.shutil, "which", side_effect=which):
            report = doctor.inspect_environment(".", config={"data": {"backend": "azure-boards"}})
        self.assertIn("az", [item["name"] for item in report["requirements"]])
        self.assertTrue(next(item for item in report["requirements"] if item["name"] == "az")["found"])


if __name__ == "__main__":
    unittest.main()
