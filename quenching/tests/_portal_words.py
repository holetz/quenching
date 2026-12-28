"""The portal's words for a test that runs one module of the shell alone in node, with no page and no catalogue: `WORDS`
declares `LANGUAGE`, `tr` and `trn` as `js/words.js` answers them in pt-BR, and `alone` is a module with them in place of
its import."""
import re
from pathlib import Path

SHELL = Path(__file__).resolve().parent.parent / "assets" / "portal" / "shell"
WORDS = "const { LANGUAGE, tr, trn } = await (async () => {\n" + re.sub(
    r"^export ", "", (SHELL / "js" / "words.js").read_text("utf-8"), flags=re.M) + "\nreturn { LANGUAGE, tr, trn };\n})();\n"


def alone(module: str) -> str:
    return WORDS + re.sub(r'^import \{[^}]*\} from "/static/js/words\.js";\n', "",
                          (SHELL / module).read_text("utf-8"), flags=re.M)
