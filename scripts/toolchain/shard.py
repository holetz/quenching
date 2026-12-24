"""Split the gate's test selection into disjoint parts, and check that the parts add up to it.

The unit is the test file, so a class or module with shared fixtures stays whole. Files are placed
heaviest first on the lightest part, which is deterministic for a tree. The weight of a slow file is
its stored duration (`shard_weights.json`); any other counts its `def test_` functions at the
average cost stored there, and part 1 starts with the cost of the steps that are not pytest. Stored
figures move the balance only: a stale or missing one never drops or repeats a test.

    python -m scripts.toolchain.shard split --part 1/2 --manifest FILE [--whole] [TARGET...]
    python -m scripts.toolchain.shard check MANIFEST...

`split` expands each directory target into its test files, writes the manifest and prints the files
of the part, one per line. `--whole` gives part 1 everything (a run that measures coverage).
`check` exits 1 unless the manifests hold every part once, agree on the selection and the commit,
and their files are disjoint and add up to the selection. Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys

PART = re.compile(r"([1-9]\d*)/([1-9]\d*)")
WEIGHTS = pathlib.Path(__file__).with_name("shard_weights.json")
TEST_DEF = re.compile(r"(?m)^\s*(?:async\s+)?def test")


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


def split(files: list[str], parts: int, root: pathlib.Path) -> list[list[str]]:
    shares: list[list[str]] = [[] for _ in range(parts)]
    table = stored()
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


def _head(root: pathlib.Path) -> str:
    done = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True,
                          text=True, encoding="utf-8", check=False)
    return done.stdout.strip()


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
    checker = sub.add_parser("check")
    checker.add_argument("manifests", nargs="*")
    args = parser.parse_args(argv)
    root = args.root.resolve()

    if args.action == "check":
        try:
            manifests = [json.loads(text) for text in args.manifests]
            problems = check(manifests)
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
        args.manifest.write_text(json.dumps(manifest, separators=(",", ":")) + "\n",
                                 encoding="utf-8")
    for name in mine:
        print(name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
