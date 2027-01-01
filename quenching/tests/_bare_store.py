"""A store that answers the five primitives and the artifacts, and nothing else of the interface:
no findings, elements, notes or feed. It is what a tracker reader is, and what the memory fake was
before it held every rule of the store (spec 3374)."""
from quenching.specs.backends.base import SpecBackend
from quenching.specs.backends.memory import MemoryBackend


class BareStore(SpecBackend):
    name = "bare"

    def __init__(self) -> None:
        self._held = MemoryBackend()
        for answered in ("list_specs", "read_spec", "write_spec", "create_spec", "move_spec",
                         "rewrite_specs", "list_artifacts", "read_artifact", "write_artifact",
                         "remove_artifact"):
            setattr(self, answered, getattr(self._held, answered))

    @property
    def docs(self):
        return self._held.docs
