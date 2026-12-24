"""The whole `quenching` server answers `initialize` and `tools/list` within one second.

A harness gives an MCP server a bounded time to come up (30 s in the session that timed out), and
every catalogued tool is described on `tools/list`; this measures the real server over stdio, the
way a harness starts it. The limit is on the server's CPU time (user + system), which a loaded host
does not inflate; the wall clock only answers to a ceiling well under the harness's deadline.
"""
import _paths  # noqa: F401
import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time
import unittest

try:
    import resource
except ImportError:  # Windows: no rusage of a child, the wall clock carries the limit
    resource = None

CQ = Path(__file__).resolve().parents[1] / "assets" / "bin" / "cq"
LIMIT = 1.0
WALL_CEILING = 10.0
RUNS = 3


def children_cpu():
    """The CPU seconds of every child this process has already reaped."""
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


def measure(root):
    """Start the server, run initialize + tools/list, and return (elapsed, cpu, replies by id).

    `cpu` is the server's own CPU seconds, None where `resource` does not exist.
    """
    cpu_before = children_cpu() if resource else None
    started = time.perf_counter()
    server = subprocess.Popen([sys.executable, str(CQ), "mcp"], cwd=root,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
    try:
        for message in (
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}):
            server.stdin.write(json.dumps(message) + "\n")
        server.stdin.flush()
        replies = {}
        while 2 not in replies:
            line = server.stdout.readline()
            if not line:
                raise AssertionError("the server closed stdout before answering tools/list")
            reply = json.loads(line)
            replies[reply.get("id")] = reply
        elapsed = time.perf_counter() - started
    finally:
        server.stdin.close()
        server.wait(timeout=30)
    cpu = children_cpu() - cpu_before if resource else None
    return elapsed, cpu, replies


class Startup(unittest.TestCase):
    def test_initialize_and_tools_list_answer_within_one_second(self):
        # The median of RUNS starts, on the server's CPU time: a sibling gate's load stretches the
        # wall clock, not the CPU the server spends; a tree that really got slower spends more
        # CPU in every run.
        with tempfile.TemporaryDirectory() as root:
            runs = [measure(root) for _ in range(RUNS)]
        walls = [elapsed for elapsed, _, _ in runs]
        replies = runs[-1][2]
        self.assertEqual("quenching", replies[1]["result"]["serverInfo"]["name"])
        tools = replies[2]["result"]["tools"]
        self.assertGreaterEqual(len(tools), 20)  # one tool per pillar and class (spec 625)
        wall = statistics.median(walls)
        self.assertLess(wall, WALL_CEILING, f"initialize + tools/list wall median {wall:.2f} s")
        if resource is None:
            times, clock = walls, "wall"
        else:
            times, clock = [cpu for _, cpu, _ in runs], "cpu"
        median = statistics.median(times)
        self.assertLess(median, LIMIT, f"initialize + tools/list {clock} median {median:.2f} s "
                                       f"over {RUNS} runs ({', '.join(f'{t:.2f}' for t in times)})")


if __name__ == "__main__":
    unittest.main()
