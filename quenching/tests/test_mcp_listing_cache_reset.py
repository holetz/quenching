"""The MCP server drops each backend's full listing before every verb it dispatches."""
import pathlib
import sys
import unittest

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.mcp import server
from quenching.specs import backends as backends_mod


class FakeBackend:
    def __init__(self):
        self.invalidated = 0

    def _invalidate(self):
        self.invalidated += 1


class ListingCacheReset(unittest.TestCase):
    def setUp(self):
        self.backend = FakeBackend()
        backends_mod._BACKEND_CACHE.clear()
        backends_mod._BACKEND_CACHE["/r"] = self.backend
        backends_mod._BACKEND_CACHE["/no-hook"] = object()
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)

    def test_dispatch_invalidates_the_cached_listing_before_each_verb(self):
        server.dispatch(lambda argv: 0, ["x"])
        server.dispatch(lambda argv: 0, ["x"])
        self.assertEqual(self.backend.invalidated, 2)

    def test_the_backend_stays_cached(self):
        backends_mod.reset_listing_cache()
        self.assertIs(backends_mod._BACKEND_CACHE["/r"], self.backend)

    def test_a_store_nobody_could_choose_is_asked_again_on_the_next_verb(self):
        self.backend.undecided = {"code": "sp-store-tracker-unknown"}
        server.dispatch(lambda argv: 0, ["x"])
        self.assertNotIn("/r", backends_mod._BACKEND_CACHE)
        self.assertIn("/no-hook", backends_mod._BACKEND_CACHE)

    def test_a_listing_taken_inside_one_verb_survives_until_the_verb_returns(self):
        seen = []
        server.dispatch(lambda argv: seen.append(self.backend.invalidated) or 0, ["x"])
        self.assertEqual(seen, [1])


if __name__ == "__main__":
    unittest.main()
