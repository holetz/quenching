"""Import before a fixture patches a name: a module first imported under the patch takes the
mock by `from ... import` and keeps it for every later test in the process."""

import importlib
import pkgutil

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.specs import commands


def command_modules() -> None:
    for found in pkgutil.iter_modules(commands.__path__):
        importlib.import_module(f"{commands.__name__}.{found.name}")
