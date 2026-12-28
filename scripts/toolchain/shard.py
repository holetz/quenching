"""Split the gate's test selection into disjoint parts, and check that the parts add up to it.

The unit is the test file, so a class or module with shared fixtures stays whole. Files are placed
heaviest first on the lightest part, which is deterministic for a tree. The weight of a slow file is
its stored duration (`shard_weights.json`); any other counts its `def test_` functions at the
average cost stored there, and part 1 starts with the cost of the steps that are not pytest. Stored
figures move the balance only: a stale or missing one never drops or repeats a test.

    python -m scripts.toolchain.shard split --part 1/2 --manifest FILE [--whole] [TARGET...]
    python -m scripts.toolchain.shard seal --manifest FILE --data FILE --coverage FILE
    python -m scripts.toolchain.shard check [--full] [--coverage DIR] MANIFEST...
    python -m scripts.toolchain.shard weigh --runs ID[:ATTEMPT]... [--write]

`split` expands each directory target into its test files, writes the manifest and prints the files
of the part, one per line. `--whole` gives part 1 everything (a run that measures coverage).
`check` exits 1 unless the manifests hold every part once, agree on the selection and the commit,
and their files are disjoint and add up to the selection. `--full` is the full gate: no part may be
empty, the selection is every test file of the tree and the commit is the one checked out.
`seal` copies a measured part's coverage data to `--coverage` and writes its sha256 in the manifest;
`check --coverage DIR` wants exactly the sealed file of every part in that folder, because
`coverage combine` takes fewer files in silence. `weigh` computes the stored figures from
the logs of `ci-develop.yml` runs (read with `gh`), prints for each run its parts as they ran and as
the new figures split that run's own durations, and with `--write` stores the figures with the
runs and the command they came from. Stdlib only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import statistics
import subprocess
import sys

PART = re.compile(r"([1-9]\d*)/([1-9]\d*)")
SUITE = "quenching/tests"
WEIGHTS = pathlib.Path(__file__).with_name("shard_weights.json")
TEST_DEF = re.compile(r"(?m)^\s*(?:async\s+)?def test")
# One line of `gh run view --log`: job, step, timestamp, text.
LOG_LINE = re.compile(r"^Light suite \(part (\d+) of (\d+)\)\t[^\t]*\t\S+Z (.*)$")
PYTEST_END = re.compile(r"\bpassed\b.* in (\d+\.\d+)s\b")
STEPS_END = re.compile(r"slowest steps \(total (\d+)s\)")
DURATIONS = "file durations: "
SLOW_SECONDS = 10


def parse_part(text: str) -> tuple[int, int]:
    match = PART.fullmatch(text)
    if not match or int(match.group(1)) > int(match.group(2)):
        raise ValueError(f'a part is "i/n" with 1 <= i <= n, got "{text}"')
    return int(match.group(1)), int(match.group(2))


def expand(targets: list[str], root: pathlib.Path) -> list[str]:
    """The test files the targets name, a directory standing for what pytest collects under it."""
    files: set[str] = set()
    for target in targets:
        path = root / target
        if path.is_dir():
            found = [*path.rglob("test_*.py"), *path.rglob("*_test.py")]
            files.update(item.relative_to(root).as_posix() for item in found)
        else:
            files.add(pathlib.PurePath(target).as_posix())
    return sorted(files)


def stored() -> dict:
    return json.loads(WEIGHTS.read_text(encoding="utf-8"))


def weight(name: str, root: pathlib.Path, table: dict) -> float:
    stem = pathlib.PurePath(name).stem
    if stem in table["files"]:
        return table["files"][stem]
    try:
        count = len(TEST_DEF.findall((root / name).read_text(encoding="utf-8")))
    except OSError:
        return 0
    return count * table["per_test"]


def split(files: list[str], parts: int, root: pathlib.Path,
          table: dict | None = None) -> list[list[str]]:
    shares: list[list[str]] = [[] for _ in range(parts)]
    table = table or stored()
    loads = [table["part_one"]] + [0] * (parts - 1)
    weights = {name: weight(name, root, table) for name in files}
    for name in sorted(files, key=lambda item: (-weights[item], item)):
        lightest = min(range(parts), key=lambda index: (loads[index], len(shares[index]), index))
        shares[lightest].append(name)
        loads[lightest] += weights[name]
    return [sorted(share) for share in shares]


def check(manifests: list[dict]) -> list[str]:
    """What is wrong with a run's manifests; empty when the parts add up to the selection."""
    if not manifests:
        return ["no manifest"]
    first = manifests[0]
    problems = []
    if sorted(doc["part"] for doc in manifests) != list(range(1, first["of"] + 1)):
        problems.append(f"expected parts 1..{first['of']}, got {[doc['part'] for doc in manifests]}")
    for key in ("of", "head", "seed", "selection"):
        if any(doc[key] != first[key] for doc in manifests):
            problems.append(f"the parts disagree on `{key}`")
    ran = [name for doc in manifests for name in doc["files"]]
    repeated = sorted({name for name in ran if ran.count(name) > 1})
    if repeated:
        problems.append(f"in more than one part: {', '.join(repeated)}")
    missing = sorted(set(first["selection"]) - set(ran))
    if missing:
        problems.append(f"selected and in no part: {', '.join(missing)}")
    extra = sorted(set(ran) - set(first["selection"]))
    if extra:
        problems.append(f"in a part and not selected: {', '.join(extra)}")
    return problems


def check_full(manifests: list[dict], root: pathlib.Path) -> list[str]:
    """What the full gate asks beyond `check`: the whole suite of this checkout, in every part."""
    problems = [f"part {doc['part']} holds no test file" for doc in manifests if not doc["files"]]
    if any(doc["selection"] != expand([SUITE], root) for doc in manifests):
        problems.append(f"the selection is not every test file under {SUITE}")
    if any(not doc["head"] or doc["head"] != _head(root) for doc in manifests):
        problems.append("the parts ran another commit than the one checked out")
    return problems


def seal(manifest: pathlib.Path, data: pathlib.Path, coverage: pathlib.Path) -> None:
    content = data.read_bytes()
    if not content:
        raise ValueError(f"{data} is empty")
    document = json.loads(manifest.read_text(encoding="utf-8"))
    document["coverage"] = {"name": coverage.name, "sha256": hashlib.sha256(content).hexdigest()}
    coverage.write_bytes(content)
    _write_manifest(manifest, document)


def check_coverage(manifests: list[dict], folder: pathlib.Path) -> list[str]:
    """What is wrong with the coverage files the parts sealed; every file there must be one."""
    problems = []
    sealed = []
    for doc in manifests:
        entry = doc.get("coverage")
        if not entry:
            problems.append(f"part {doc['part']} sealed no coverage file")
            continue
        sealed.append(entry["name"])
        try:
            content = (folder / entry["name"]).read_bytes()
        except OSError:
            problems.append(f"part {doc['part']}: no coverage file {entry['name']}")
            continue
        if not content:
            problems.append(f"part {doc['part']}: the coverage file {entry['name']} is empty")
        elif hashlib.sha256(content).hexdigest() != entry["sha256"]:
            problems.append(f"part {doc['part']}: {entry['name']} is not the file the part sealed")
    if len(set(sealed)) != len(sealed):
        problems.append("two parts sealed a coverage file of the same name")
    found = {path.name for path in folder.iterdir()} if folder.is_dir() else set()
    if extra := sorted(found - set(sealed)):
        problems.append(f"coverage files of no part: {', '.join(extra)}")
    return problems


def read_log(text: str) -> dict[int, dict]:
    """Per part of one run: `files` (seconds by test file), `pytest` (wall) and `total` (steps)."""
    parts: dict[int, dict] = {}
    count = 0
    for line in text.splitlines():
        match = LOG_LINE.match(line)
        if not match:
            continue
        part = parts.setdefault(int(match.group(1)), {"files": {}, "pytest": 0.0, "total": 0})
        count = max(count, int(match.group(2)))
        said = match.group(3)
        if said.startswith(DURATIONS):
            part["files"] = json.loads(said[len(DURATIONS):])
        elif ended := PYTEST_END.search(said):
            part["pytest"] = max(part["pytest"], float(ended.group(1)))
        elif ended := STEPS_END.search(said):
            part["total"] = int(ended.group(1))
    if (not parts or sorted(parts) != list(range(1, count + 1))
            or not all(all(part.values()) for part in parts.values())):
        raise ValueError("the log does not hold the durations and totals of every part")
    return parts


def other_steps(run: dict[int, dict]) -> float:
    """The steps that are not pytest, in the unit of the weights: summed seconds of tests.

    Only part 1 runs them, so what it spends outside pytest beyond the mean of the other parts is
    theirs. Wall seconds turn into test seconds by the run's own ratio between the two.
    """
    others = [part["total"] - part["pytest"] for number, part in run.items() if number != 1]
    wall = run[1]["total"] - run[1]["pytest"] - (statistics.mean(others) if others else 0)
    ratio = (sum(sum(part["files"].values()) for part in run.values())
             / sum(part["pytest"] for part in run.values()))
    return max(0.0, wall) * ratio


def seconds_by_file(run: dict[int, dict]) -> dict[str, float]:
    return {name: seconds for part in run.values() for name, seconds in part["files"].items()}


def weigh(runs: list[dict], files: list[str], root: pathlib.Path) -> dict:
    """The stored figures from the medians over `runs`; `files` is the suite as the tree holds it."""
    per_run = [seconds_by_file(run) for run in runs]
    median = {pathlib.PurePath(name).stem: None for name in files}
    for stem in list(median):
        seen = [seconds[stem] for seconds in per_run if stem in seconds]
        if seen:
            median[stem] = statistics.median(seen)
        else:
            del median[stem]
    slow = {stem: round(value) for stem, value in sorted(median.items()) if value >= SLOW_SECONDS}
    fast = {name: median[stem] for name in files
            if (stem := pathlib.PurePath(name).stem) in median and stem not in slow}
    tests = sum(len(TEST_DEF.findall((root / name).read_text(encoding="utf-8"))) for name in fast)
    return {"per_test": round(sum(fast.values()) / tests, 3) if tests else 0,
            "part_one": round(statistics.median(other_steps(run) for run in runs)),
            "files": slow}


def loads(run: dict[int, dict], shares: list[list[str]]) -> list[float]:
    """Each share's load with the durations `run` measured, part 1 carrying the other steps."""
    seconds = seconds_by_file(run)
    result = [sum(seconds.get(pathlib.PurePath(name).stem, 0.0) for name in share)
              for share in shares]
    result[0] += other_steps(run)
    return result


def gap(shares: list[float]) -> str:
    spread = 100 * (max(shares) - min(shares)) / max(shares)
    return f"{' / '.join(f'{share:.0f}' for share in shares)}, {spread:.1f}%"


def log_of(run: str) -> str:
    number, _, attempt = run.partition(":")
    command = ["gh", "run", "view", number, "--log", *(["--attempt", attempt] if attempt else [])]
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=True).stdout


def report_weights(names: list[str], root: pathlib.Path, write: bool) -> int:
    try:
        runs = [read_log(log_of(name)) for name in names]
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"shard weigh: {exc}", file=sys.stderr)
        return 2
    files = expand([SUITE], root)
    figures = weigh(runs, files, root)
    for name, run in zip(names, runs):
        numbers = sorted(run)
        shares = split(files, len(numbers), root, figures)
        ran = loads(run, [list(run[number]["files"]) for number in numbers])
        walls = " / ".join(f"{run[number]['total']}" for number in numbers)
        print(f"run {name}: as it ran {gap(ran)} (steps {walls} s); "
              f"split by the new figures {gap(loads(run, shares))}")
    command = f"python -m scripts.toolchain.shard weigh --runs {' '.join(names)} --write"
    document = {"per_test": figures["per_test"], "part_one": figures["part_one"],
                "source": {"runs": names, "command": command}, "files": figures["files"]}
    if write:
        WEIGHTS.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"per_test {figures['per_test']}, part_one {figures['part_one']}, "
          f"{len(figures['files'])} slow file(s){' written' if write else ''}")
    return 0


def _head(root: pathlib.Path) -> str:
    done = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True,
                          text=True, encoding="utf-8", check=False)
    return done.stdout.strip()


def _write_manifest(path: pathlib.Path, document: dict) -> None:
    path.write_text(json.dumps(document, separators=(",", ":")) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="shard", description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", default=".", type=pathlib.Path)
    sub = parser.add_subparsers(dest="action", required=True)
    splitter = sub.add_parser("split")
    splitter.add_argument("--part", required=True)
    splitter.add_argument("--manifest", type=pathlib.Path)
    splitter.add_argument("--seed", default="")
    splitter.add_argument("--whole", action="store_true")
    splitter.add_argument("targets", nargs="*")
    sealer = sub.add_parser("seal")
    for name in ("--manifest", "--data", "--coverage"):
        sealer.add_argument(name, type=pathlib.Path, required=True)
    checker = sub.add_parser("check")
    checker.add_argument("--full", action="store_true")
    checker.add_argument("--coverage", type=pathlib.Path, metavar="DIR")
    checker.add_argument("manifests", nargs="*")
    weigher = sub.add_parser("weigh")
    weigher.add_argument("--runs", nargs="+", required=True, metavar="ID[:ATTEMPT]")
    weigher.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    root = args.root.resolve()

    if args.action == "weigh":
        return report_weights(args.runs, root, args.write)

    if args.action == "seal":
        try:
            seal(args.manifest, args.data, args.coverage)
        except (OSError, ValueError) as exc:
            print(f"shard seal: {exc}", file=sys.stderr)
            return 1
        return 0

    if args.action == "check":
        try:
            # An empty argument is an output the workflow declares and no leg of its matrix fills.
            manifests = [json.loads(text) for text in args.manifests if text]
            problems = check(manifests)
            if args.full:
                problems += check_full(manifests, root)
            if args.coverage:
                problems += check_coverage(manifests, args.coverage)
        except (ValueError, KeyError, TypeError) as exc:
            problems = [f"unreadable manifest: {exc!r}"]
            manifests = []
        for problem in problems:
            print(f"shard check: {problem}", file=sys.stderr)
        if problems:
            return 1
        counts = ", ".join(str(len(doc["files"])) for doc in manifests)
        print(f"shard check: {len(manifests[0]['selection'])} test file(s) = parts of {counts}")
        return 0

    try:
        index, parts = parse_part(args.part)
    except ValueError as exc:
        print(f"shard: {exc}", file=sys.stderr)
        return 2
    files = expand(args.targets, root)
    if args.whole:
        shares = [files] + [[] for _ in range(parts - 1)]
    else:
        shares = split(files, parts, root)
    mine = shares[index - 1]
    if args.manifest:
        manifest = {"part": index, "of": parts, "head": _head(root), "seed": args.seed,
                    "selection": files, "files": mine}
        _write_manifest(args.manifest, manifest)
    for name in mine:
        print(name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
