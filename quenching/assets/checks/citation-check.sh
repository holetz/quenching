#!/usr/bin/env bash
# citation-check.sh — every citation this repository makes, against the base that citation claims.
#
# A rename has two halves, and the cheap one is the trap. Half 1 measures that the OLD name died.
# Half 2 measures that the NEW name was born. A repository in which every citation points at
# nothing passes half 1 on its own — that is exactly what a half-finished rename produces, and it
# is silent: the command registry is rebuilt at SESSION START, so the session that moves a body
# is structurally incapable of observing the breakage it caused.
#
# Half 3 asks half 2's question of the prose this plugin SHIPS, against the base that prose is
# actually read from. A command body and a reference are loaded inside a TARGET checkout, whose
# bundle comes from the skeleton under `assets/knowledge/` — so a link or a bare path to a
# `/docs/standards/**` a target cannot have resolves here and nowhere else. Half 2
# cannot see it by construction: it resolves against THIS checkout, where every standard exists.
#
#   usage:  ./citation-check.sh [--half 1|2|3] [/path/to/repo]
#           ./citation-check.sh --paths-stdin < NUL-separated paths   (the task lane)
#   exit :  0 every selected half passed
#           1 a half failed — a dead name survives, or a citation resolves to nothing
#           2 nothing could be measured — no verdict, do not read it as a pass
#
# `--paths-stdin` measures only the cited paths and commands of the files named on stdin, with half
# 2's own rules; a set that cites nothing is a pass. The gate never passes it.
#
# THE ARGUMENT IS THE REPOSITORY ROOT, AND ANYTHING ELSE EXITS 2. Every pathspec here is written
# from the root, so a subdirectory does not narrow the sweep — it DISARMS the exclusions. Run from
# `quenching`, `--half 1 .` reported six dead patterns as survivors over 202 files instead
# of 466, because the golden fixtures stopped being excluded. Omitting the argument is always safe:
# the root is derived from this file's own location.
#
# BLIND, WITH NO ALLOWLIST. Historical mentions are rewritten to the new name like every other
# citation: git history holds the past, the docs describe the present, and a check with content
# exceptions is a check people learn to ignore.
#
# THREE SCOPE RULES, WHICH ARE NOT EXCEPTIONS:
#
#   - The instrument does not measure itself. A check that greps for a string necessarily
#     contains that string, so this file is out of scope by construction — and to keep that from
#     becoming a hole, half 1 first proves it can SEE, with a canary that must survive the rename.
#     Note what the canary is not: proving that the dead patterns still match something would be
#     a proof that goes false exactly when the rename finishes. What can go silently wrong is the
#     sweep reading an empty corpus — a `git grep` that fails, a pathspec that excludes
#     everything — and then every pattern reports zero hits and half 1 passes over nothing.
#   - `tests/fixtures/golden/`, `tests/capture_golden.py` and `assets/evals/**/runs/` are data, not
#     citations. A golden is STDOUT a pre-refactor script actually printed, frozen the day task 1.1
#     captured it — task 1.1's own constraint is that nothing later may recapture one, so a golden
#     necessarily keeps quoting a script that no longer exists, forever, by design; an eval run log
#     is the same shape, a grading record of one dated invocation that used to route through the
#     old namespace before it was renamed. `tests/test_golden.py` names each script by a paraphrase
#     for exactly this reason (see its own module docstring) and is measured normally: it is prose
#     ABOUT the goldens, not the frozen bytes themselves.
#
# Only tracked files are read (`git ls-files`), which is what makes the sweep blind: no path list
# to maintain, and a file added anywhere is covered the day it is committed.
#
# Established by the `modularizar-specs-knowledge-components` spec, task 1.2.
set -uo pipefail

HALF="1,2,3"
REPO=""
SCOPED=0
while [ $# -gt 0 ]; do
  case "$1" in
    --half)   HALF="${2:-}"; shift 2 ;;
    --half=*) HALF="${1#*=}"; shift ;;
    --paths-stdin) SCOPED=1; HALF=2; shift ;;
    -h|--help) sed -n '2,/^set -uo pipefail/p' "${BASH_SOURCE[0]}" | sed '$d'; exit 0 ;;
    *)        REPO="$1"; shift ;;
  esac
done

# checks -> assets -> quenching -> the repo root.
# RESOLVED BEFORE THE `cd`, AND WITHOUT `realpath`. `${BASH_SOURCE[0]}` is relative to the caller's
# cwd, so reading it after the `cd` names a file that is not there — `bash assets/checks/...` from
# the plugin directory, the way `CLAUDE.md` runs it, left `SELF` empty and every pathspec below
# unparseable, which reads as `exit 2`, not as a pass. `realpath --relative-to` is GNU-only besides.
# The probes below are Python heredocs that print `→` and match `§`: on Windows their standard
# streams default to the ANSI code page, so the encoding is fixed here, not left to the host.
export PYTHONIOENCODING=utf-8
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="${REPO:-$(cd "$SELF_DIR/../../.." && pwd)}"
cd "$REPO" || { echo "citation-check: cannot enter $REPO"; exit 2; }
# Take the repo root back from the shell, absolute, rather than from the argument. `SELF` below is
# a RELATIVE pathspec derived by stripping this prefix off an absolute `SELF_DIR`, so a caller who
# writes the repo as `.` — which is how this repo's own `verify:` lines spell it — strips nothing,
# leaves `SELF` absolute, and the `:!` pathspec excludes no file. The instrument then sweeps
# ITSELF and reports its own dead-name patterns as survivors: measured here, `--half 1 .` failed
# two patterns that `--half 1` passed, in the same tree, in the same second.
REPO="$PWD"
# And refuse anything that is not the repository ROOT. Every pathspec below — the scope excludes,
# `git ls-files`, `SELF` itself — is written from the root, so a subdirectory silently drops all of
# them: measured from `quenching`, the golden fixtures stop being excluded and half 1
# reports SIX dead patterns as survivors over a corpus of 202 files instead of 466. A verdict over
# a fraction of the repository with the exclusions disarmed is not a weaker measurement, it is a
# wrong one — so it exits 2, the code this harness reserves for "nothing could be measured".
TOPLEVEL="$(git rev-parse --show-toplevel 2>/dev/null || true)"
if [ -z "$TOPLEVEL" ]; then
  echo "citation-check: $REPO is not inside a git repository"
  echo "  nothing could be measured — this is not a pass"
  exit 2
fi
# Git for Windows prints `C:/…` where Git Bash's `$PWD` reads `/c/…`: compare the shell's own
# spelling of the same directory, never the two strings.
TOPLEVEL="$(cd "$TOPLEVEL" && pwd)"
if [ "$TOPLEVEL" != "$REPO" ]; then
  echo "citation-check: $REPO is not the repository root ($TOPLEVEL is)"
  echo "  every pathspec here is written from the root, so a subdirectory disarms them"
  echo "  nothing could be measured — this is not a pass"
  exit 2
fi
SELF="${SELF_DIR#"$REPO"/}/$(basename "${BASH_SOURCE[0]}")"

GENERATED_EXCLUDE=()
# The surface `cq deploy` installs under `.agents/quenching/` is a byte copy of this source: its
# citations are the source's, checked once. The target's own `.agents/skills/` and
# `.agents/references/` stay in scope — they are authored here.
GENERATED_EXCLUDE+=(':!.agents/quenching/')

# Half 1's own scope, beyond frozen golden data, not live citations — see the header's third scope
# rule for why.
SCOPE_EXCLUDE=(':!quenching/tests/fixtures/golden/'
               ':!quenching/tests/capture_golden.py'
               ':(exclude,glob)quenching/assets/evals/**/runs/**'
               ':!quenching/assets/checks/citation-check.sh'
               "${GENERATED_EXCLUDE[@]}")

want () { case ",$HALF," in *",$1,"*) return 0 ;; *) return 1 ;; esac; }
FAIL=0

echo "citation-check — repo at $REPO"
echo

# --------------------------------------------------------------------------- #
# Half 1 — the old names are dead.
#
# Each pattern is an extended regex. The four script names are matched with their extension so a
# directory called `specs/` or a front called `skill` does not read as a survivor; the namespaces
# are matched in both citation forms — `/docs:<verb>` for a human to type, `quenching:docs:<verb>`
# for the Skill tool — because rewriting one and not the other is the most common way a namespace
# half-survives. `session\.py` alone carries a leading `\b`: unlike the other three, it is also the
# tail of a real, current, correctly-named file — `tests/test_session.py` — and without the
# boundary the retired script and that live test file's name are the same substring.
#
# THE NAMESPACE PATTERNS NAME VERBS, NOT A BARE PREFIX. The ten `docs` verbs and six `skill` verbs
# below are the CLOSED, historical set this rename actually retired
# (`git log --diff-filter=R -- quenching/commands/` names them exactly), so each pattern
# asserts what died rather than reserving the prefix — a bare `/docs:` would also condemn a name
# nobody retired. That is not hypothetical: this repository's own `.claude/commands/docs/` group
# lived under exactly that prefix and had nothing to do with the plugin's `docs` front, until the
# documentation family replaced it. `\b` after each
# stops `import` from also matching `import-memory` short — it already does, because `-` ends a
# word — so the list needs no separate entry for it.
#
# THE `specs` FRONT IS HERE FOR THE OTHER HALF OF THE SAME RULE, AND IT WAS NEVER RENAMED. Its
# front name did not move, but its citation form did: `naming/command-surface.md` §Two citation
# forms, and the condition on each says the bare slash is correct ONLY where the command file
# lives in the target repo's own `.claude/commands/`, and it does not live there — so `/specs:develop` names a form that resolves
# nowhere, exactly as `/docs:add` did. Leaving one front bare while the other two were qualified
# is the asymmetry this pattern closes, and without it the bare form regrows silently.
#
# Its verb list is the NINE LIVE commands, and the boundary is `[^a-z-]` rather than `\b` — the one
# place the two differ in consequence. Seven retired verbs (`isolate`, `capture`, `apply`,
# `refine`, `from-claude`, `archive`, `align-and-update`) are still cited by dated measurements and
# by the release history in `README.md`; a retirement has no new name to rewrite to, so minting a
# `quenching:specs:` spelling for one would falsify a record rather than repair a citation. (That
# sentence cannot carry the example spelled out: half 2 reads this file like any other, and a
# three-segment name in a comment is a citation to a body that does not exist.) Those stay bare
# and must not match — and `\b` would have matched `align` inside `/specs:align-and-update`, which
# is harmless when every verb is dead and wrong here, where one is retired and its prefix is live.
# --------------------------------------------------------------------------- #
DEAD_PATTERNS=(
  'specs\.py'
  'skills\.py'
  '\bsession\.py'
  'okf-validate\.py'
  '/docs:(add|align|define|documentation|glossary-backfill|harness|import|learn|status)\b'
  '/skill:(align|new|eval|retro|agent|hook)\b'
  '/specs:(align|conclude|continue|create|develop|execute|orchestrate|status|triage)([^a-z-]|$)'
  '/specs:\*'
  'quenching:docs:(add|align|define|documentation|glossary-backfill|harness|import|learn|status)\b'
  'quenching:skill:(align|new|eval|retro|agent|hook)\b'
)

if want 1; then
  echo "1. the old names are dead"

  # The canary is the plugin's own name: it is in every corner of this repo and the rename does
  # not touch it, so it reads the same before and after. Zero hits means the sweep is blind, not
  # that the repo is clean.
  canary="$(git grep -I -l -E -- 'quenching' -- ":!$SELF" "${SCOPE_EXCLUDE[@]}" 2>/dev/null | wc -l)"
  if [ "$canary" -lt 2 ]; then
    echo "  the sweep sees $canary file(s) — the corpus is empty or git grep failed"
    echo "  nothing could be measured — this is not a pass"
    exit 2
  fi
  printf '  ok     %-22s sweep sees %s files\n' '(canary)' "$canary"

  for pat in "${DEAD_PATTERNS[@]}"; do
    # One sweep per pattern: `-o` prints `path:match`, so the files are its distinct paths and the
    # occurrences its lines.
    matches="$(git grep -I -o -E -- "$pat" -- ":!$SELF" "${SCOPE_EXCLUDE[@]}" 2>/dev/null)"
    if [ -n "$matches" ]; then
      occ="$(printf '%s\n' "$matches" | wc -l)"
      hits="$(printf '%s\n' "$matches" | cut -d: -f1 | sort -u | wc -l)"
    else
      occ=0 hits=0
    fi
    if [ "$hits" -gt 0 ]; then
      printf '  FAIL   %-22s %s occurrence(s) in %s file(s)\n' "$pat" "$occ" "$hits"
      FAIL=$((FAIL+1))
    else
      printf '  ok     %-22s gone\n' "$pat"
    fi
  done

  # The hyphenated spelling of a LIVE command. `quenching-knowledge-add` is not a retired name —
  # it is the right command with the wrong separator, and it routes nowhere: the registry takes
  # `quenching:knowledge:add` and the human types `/quenching:knowledge:add`. A reader who follows
  # one types a command the surface does not register.
  #
  # THE NAMES ARE DERIVED FROM DISK, never listed here. A closed verb list was the other candidate
  # — the shape the `/specs:` pattern above uses — and it loses for the same reason `lint`'s own
  # surface predicates derive theirs: a command minted tomorrow would be born outside a list, and
  # nothing would say so. The read is one generic-shape scan per file plus membership in the set.
  #
  # A FOURTH SCOPE RULE, AND IT IS THE SAME KIND AS THE THREE ABOVE: what is swept is the prose
  # that INSTRUCTS an agent to route — command bodies, the references they cite, and the moulds
  # stamped into an adopting repo. It stops there because outside those trees the same spelling is
  # not a routing claim. The TRANSLATED surface (`.agents/**`) is
  # the clearest case: it has no `:` namespace, so the hyphenated name IS the real skill
  # directory there, and the translator's own tests govern it. `README.md` is the other: its
  # `## Upgrade` changelog names directories that really existed between releases 0.11 and 0.18 —
  # rewriting a dated record falsifies it — and its per-command manual is the whole scope of the
  # rewrite-readme-for-collapsed-surface spec, which promises exactly this rename there.
  git ls-files -z -- 'quenching/skills' 'quenching/references' \
                     'quenching/assets/templates' | python3 -c '
import json, os, re, sys

# The retired spelling: the `:` id, `quenching-<module>:<front>:<verb>` or `quenching:<front>:<verb>`,
# with or without the slash. The target dialect drops the module and joins the path with hyphens.
# A `:` tail followed by `/` is the spec store branch (`quenching:specs/41.md`), a path and no citation.
RETIRED_RE = re.compile(r"(?<![\w:/-])quenching(?:-[a-z]+)?((?::[a-z][a-z0-9-]*)+)(?![\w/:-])")

# The live names are the skills the modules own, read from the manifest and never from a list here.
live = set()
with open(os.path.join("quenching", "assets", "modules.json"), encoding="utf-8") as handle:
    for module in json.load(handle)["modules"]:
        live.update(module["owned"]["skills"])

findings, checked = [], 0
for rel in sys.stdin.buffer.read().split(b"\x00"):
    rel = rel.decode("utf-8", "replace")
    if not rel.endswith((".md", ".sh", ".py")):
        continue
    checked += 1
    with open(rel, encoding="utf-8", errors="replace") as handle:
        for number, line in enumerate(handle, 1):
            for tail in RETIRED_RE.findall(line):
                cited = "quenching" + tail.replace(":", "-")
                if cited in live:
                    findings.append((rel, number, cited))

for rel, number, cited in findings[:200]:
    print("         %s:%d: %s" % (rel, number, cited))
if len(findings) > 200:
    print("         … and %d more" % (len(findings) - 200))

# A sweep that read no file measured nothing, and would report the empty corpus as clean — the
# same arming proof the canary gives the patterns above.
if checked == 0:
    print("  the sweep read no file — the pathspec excludes everything")
    print("  nothing could be measured — this is not a pass")
    sys.exit(2)
if findings:
    print("  FAIL   %-22s %d retired `:` spelling(s) of a live command in %d file(s) swept"
          % ("(retired `:` form)", len(findings), checked))
    sys.exit(1)
print("  ok     %-22s none in %d file(s) swept" % ("(hyphenated form)", checked))
'
  case $? in
    0) ;;
    2) echo; echo "  the hyphenated-form sweep could not be measured"; exit 2 ;;
    *) FAIL=$((FAIL+1)) ;;
  esac
  echo
fi

# --------------------------------------------------------------------------- #
# Half 2 — the new names were born.
#
# Two assertions, both over tracked text:
#
#   a. every cited PATH resolves to a file that exists;
#   b. every cited /quenching-<module>:<ns>:<cmd> corresponds to a skill a module owns (`owned.skills`).
#
# Candidate extraction is deliberately conservative: a citation carrying a glob, a placeholder or
# an unresolved variable is not a claim about a file that exists, so it is not measured. What IS
# measured is measured with no exceptions.
#
# SOME OF THIS REPO DESCRIBES A DIFFERENT REPO, and a path there is not a claim about a file here.
# The plugin SHIPS content meant to land in a target checkout — the OKF skeleton under
# `assets/knowledge/`, the moulds under `assets/templates/` — so a `/docs/standards/<subject>/<concept>.md` written there
# is a claim about the repo that installs it, not about this checkout. Reading those as citations
# reports the shipped product as broken. So:
#
#   - a path under a shipped tree is not measured against this checkout;
#   - `tests/fixtures/golden/`, `tests/capture_golden.py` and `assets/evals/**/runs/` are not read
#     at all, for both a cited PATH and a cited COMMAND — the same frozen-data reasoning half 1's
#     header gives, applied here because a golden or a grading record legitimately names a path or
#     a namespace that resolved on the day it was captured and is not asked to resolve today.
#
# THERE USED TO BE A THIRD RULE HERE, AND IT WAS EXCUSING A REAL DEFECT. It read: *a path rooted at
# bare `docs/` is not measured at all — that spelling names the target's bundle, and this repo would
# spell its own `docs/`*. The premise is false. `/docs/standards/architecture/bundle-root.md`
# fixes the bundle at `/docs/` **in the target repository**, not only here, so `docs/` names no
# repo's bundle at all. What the rule actually did was silence 95 links and prose paths the 2026-08-06
# root migration left un-migrated inside the shipped trees — a target that scaffolded from them got
# an `index.md` whose every cross-home link resolved nowhere. `cq knowledge validate` never saw it
# either: measured on both bundles, it reports 0 errors, because it does not resolve absolute
# cross-home links. The skeleton and the moulds now spell `/docs/`, and the rule is gone with
# the thing it was hiding.
#
# None of this is an allowlist: no path is exempted by being on a list, and every exclusion is a
# statement about which repository a tree is describing.
#
# EACH TREE IS MEASURED BY THE INSTRUMENT THAT GOVERNS IT. The bundle's own link integrity is
# `knowledge validate`'s — it runs as the `verify:` of every task in the docs sweep — so a bundle
# doc citing the bundle is not measured twice here. But the bundle CITING THE PLUGIN — a `resource:`
# naming a script, a link into `assets/` — has no other instrument, breaks under exactly this
# rename, and is measured with no exception.
# --------------------------------------------------------------------------- #
half2_files () {
  if [ "$SCOPED" = 1 ]; then cat; else git ls-files -z -- . "${GENERATED_EXCLUDE[@]}"; fi
}

if want 2; then
  echo "2. the new names were born"
  half2_files | python3 -c '
import json, os, re, sys

plugin = "quenching"
scoped = sys.argv[1] == "1"

# `.agents/quenching/<path>`: the payload path a command body cites, which names a file under the
# source tree in this checkout.
PLUGIN_ROOT_RE    = re.compile(r"(?<![A-Za-z0-9_./-])\.agents/quenching/([A-Za-z0-9_./-]+)")
# `.agents/skills/<name>/<path>`: a skill folder as installed; in the source it is `skills/<name>/<path>`.
SKILL_PATH_RE     = re.compile(r"(?<![A-Za-z0-9_./-])\.agents/skills/([a-z0-9-]+/[A-Za-z0-9_./-]+)")
MD_LINK_RE        = re.compile(r"\]\(([^)\s]+)\)")
REPO_PATH_RE      = re.compile(r"(?<![A-Za-z0-9_./-])(quenching/(?:assets|skills|references|agents|tests|hooks)/[A-Za-z0-9_./-]+|quenching/(?:VERSION|README\.md))")
KNOWLEDGE_PATH_RE = re.compile(r"(?<![A-Za-z0-9_./-])/?(docs/[A-Za-z0-9_./-]+)(?![A-Za-z0-9_./-]|\{)")
# A command is cited by its target-dialect id; the slash form is the one a human types. The bare
# form the Skill tool takes is a plain word that module, agent and package names also spell.
CMD_RE            = re.compile(r"(?<![\w:/.-])/(quenching-[a-z0-9]+(?:-[a-z0-9]+)*)(?![\w:/.-]|-)")

# Content the plugin ships for a target checkout to hold, plus the fixture data that names files
# on purpose absent. See the header: these say which repo a tree describes, they exempt no path.
# Every tree the plugin SHIPS for a target checkout to read. The first three were here from the
# start; `skills/`, `references/` and `assets/bin/` (then `commands/` and `assets/references/`) were added on 2026-08-27, and their
# absence was a defect this half carried since half 3 was written. Half 3 exists precisely BECAUSE those two
# trees are loaded inside the target, with the target'"'"'s paths — its own header says so — while
# this half went on resolving their links against THIS checkout and reporting as broken the prose
# that describes another repository correctly. Nothing is uncovered by the move: half 3 measures
# exactly those two trees against the published skeleton, which is the right base.
SHIPPED = (plugin + "/assets/knowledge/", plugin + "/assets/templates/", plugin + "/tests/fixtures/",
           plugin + "/skills/", plugin + "/references/", plugin + "/assets/bin/")

MIRRORS = (".agents/", ".claude/skills/", ".claude/agents/", ".opencode/")

def unmeasurable(p):
    return (not p) or any(c in p for c in "*?<>${}|") or "..." in p \
        or p.startswith(("http:", "https:", "mailto:", "#"))

# A `describes_target(target)` guard used to sit here, keeping any path that contained `/docs/`
# out of the measurement. `in_bundle` below already carries that rule and carries it the right way
# round — as a statement about the citing FILE, not a substring test on the cited path — so the
# guard is gone. A substring rule over paths is exactly how a spelling nobody had migrated stayed
# invisible for two months.

def trim(p):
    # A path ending a sentence carries the final period, and a path in prose carries the comma
    # after it. Neither is part of the claim. (No apostrophes in this block: the whole script
    # below is a single-quoted shell argument, and one would end it mid-parser.)
    return p.rstrip(".,;:)")

path_findings, cmd_findings = [], []
paths_checked = cmds_checked = 0
# The skills the modules own, read from the manifest. A router shares its name with a module
# (`quenching-specs`), and both are cited: the name is live when a skill answers to it.
commands = set()
with open(os.path.join(plugin, "assets", "modules.json"), encoding="utf-8") as handle:
    manifest = json.load(handle)
for module in manifest["modules"]:
    commands.update(module["owned"]["skills"])
# A plugin the manifest declares answers to a slash command of its own name.
commands.update(entry["name"] for entry in manifest.get("plugins", []))

FROZEN_DATA = (plugin + "/tests/fixtures/golden/", plugin + "/tests/capture_golden.py",
               # A `files:` case table reproducing a real, historical bug report verbatim — a
               # disposable probe command, reverted at the end of that repro, whose own comment
               # says so. Not a citation, a fixed
               # historical fact the parser is tested against; the file carries no other path this
               # half would otherwise need to measure.
               plugin + "/tests/test_specs_parse.py")

# Records of what shipped, under the names it shipped with: a CHANGELOG entry or a decision record
# that cites a pre-module `quenching:<front>:<verb>` is a true historical statement, not a route.
# Their PATH citations are still measured; only the command half skips them.
HISTORICAL = ("CHANGELOG.md", "changelog.d/", "docs/decisions/")

def is_frozen_eval_run(rel):
    parts = rel.split("/")
    return len(parts) > 2 and rel.startswith(plugin + "/assets/evals/") and "runs" in parts

for rel in sys.stdin.buffer.read().split(b"\x00"):
    rel = rel.decode("utf-8", "replace")
    # The pathspec of the full listing already drops the deployed payload; a named list does not.
    if not rel or rel.startswith(".agents/quenching/") or rel.endswith((".png", ".jpg", ".gif", ".ico")):
        continue
    if rel == plugin + "/assets/checks/citation-check.sh":
        continue
    if rel.startswith(FROZEN_DATA) or is_frozen_eval_run(rel):
        continue
    try:
        text = open(rel, encoding="utf-8", errors="replace").read()
    except FileNotFoundError:
        continue

    here = os.path.dirname(rel)
    # Two bundles live in this repo: the real one at docs/, and the skeleton the plugin SHIPS
    # at assets/knowledge/, whose `/docs/` links name the bundle of the repo that installs it
    # and therefore never resolve from here. `knowledge validate` governs both, and the repo gate
    # already runs it over each. Same test, both trees — which is only possible now that they
    # spell the root the same way.
    in_bundle = rel.startswith("docs/") or rel.startswith(SHIPPED)
    in_plugin = rel.startswith(plugin + "/")
    candidates = []
    # `.agents/quenching/<path>` names the payload a deploy installs: the source tree `quenching/`,
    # where the runtime (`bin/cq`) lives under `assets/`.
    # Only prose the source ships is read this way: a deployed mirror cites its own payload, and a
    # launcher (`bin/cq.cmd`) is generated, so neither is a file of this tree.
    if rel.endswith(".md") and not rel.startswith(MIRRORS):
        candidates += [(".agents/quenching/" + m,
                        [os.path.join(plugin, trim(m)), os.path.join(plugin, "assets", trim(m))])
                       for m in PLUGIN_ROOT_RE.findall(text) if trim(m) != "bin/cq.cmd"]
    if rel.endswith(".md") and not rel.startswith(MIRRORS):
        candidates += [(".agents/skills/" + m,
                        [os.path.join(plugin, "skills", trim(m)), os.path.join(".agents", "skills", trim(m))])
                       for m in SKILL_PATH_RE.findall(text)]
    candidates += [(m, [trim(m)]) for m in REPO_PATH_RE.findall(text)]
    if not in_bundle:
        candidates += [(m, [trim(m)]) for m in KNOWLEDGE_PATH_RE.findall(text)]
    # A citation is a claim that a file exists, not a claim about which base it is written from:
    # this repo writes links relative to the citing file AND relative to the repo root, and spells
    # the repo root with a leading slash as often as without. Trying every base and failing only
    # when NONE resolves is what keeps the finding list to real breakage — a check that reported
    # the other conventions as broken would be discarded long before the rename finished.
    # Markdown link syntax only means a citation inside markdown. In a .py or a .sh the same
    # `](…)` shape is a regex or a printf, and reading it as a path invents findings.
    if in_plugin and rel.endswith(".md") and not in_bundle:
        for m in MD_LINK_RE.findall(text):
            target = m.split("#", 1)[0]
            if unmeasurable(target):
                continue
            bare = target.lstrip("/")
            candidates.append((m, [os.path.normpath(os.path.join(here, target)), bare]))

    for cited, targets in candidates:
        if unmeasurable(cited):
            continue
        paths_checked += 1
        if not any(os.path.exists(t) for t in targets):
            path_findings.append((rel, cited, targets[-1]))

    if rel.startswith(HISTORICAL):
        continue
    for cited in CMD_RE.findall(text):
        cmds_checked += 1
        if cited not in commands:
            cmd_findings.append((rel, cited))

def report(kind, rows, checked, fmt):
    # Every distinct finding prints, up to a cap that exists only so a mid-rename run cannot bury
    # the terminal. A truncated tail says how much it dropped: a silent cap would read as coverage.
    seen, shown = set(), 0
    for row in rows:
        key = row
        if key in seen:
            continue
        seen.add(key)
        shown += 1
        if shown <= 200:
            print(fmt(row))
    if shown > 200:
        print("         … and %d more" % (shown - 200))
    if seen:
        print("  FAIL   %s: %d distinct, over %d checked" % (kind, len(seen), checked))
    else:
        print("  ok     %s: %d checked, all resolve" % (kind, checked))
    return len(seen)

bad = report("cited paths", path_findings, paths_checked,
             lambda r: "         %s: %s -> %s" % (r[0], r[1], r[2]))
bad += report("cited commands", cmd_findings, cmds_checked,
              lambda r: "         %s: %s is no skill of any module" % (r[0], r[1]))

# A run that extracted no candidates measured nothing. Half 2 passes vacuously over an empty
# corpus, which is the same failure mode the arming proof covers for half 1.
if not scoped and (paths_checked == 0 or cmds_checked == 0):
    print("  nothing could be measured — this is not a pass")
    sys.exit(2)
sys.exit(1 if bad else 0)
' "$SCOPED"
  status=$?
  if [ "$SCOPED" = 1 ]; then exit "$status"; fi
  case $status in
    0) ;;
    2) echo; echo "  half 2 could not be measured"; exit 2 ;;
    *) FAIL=$((FAIL+1)) ;;
  esac
  echo

  # Section addresses are claims too.  Keep this as a separate probe so the path and command
  # counters above remain comparable with the historical half-2 output.
  python3 - "$REPO" <<'PY'
import functools
import os
import posixpath
import re
import subprocess
import sys

repo = sys.argv[1]
plugin = os.path.join(repo, "quenching")
# Targets are git pathspecs, always `/`: `os.path.normpath` turns them into `\` on Windows, and
# then no heading-index key nor `startswith("quenching/")` ever matches them.
source_roots = ("quenching/skills/", "quenching/references/", "docs/standards/")
link_re = re.compile(r"\]\(([^)\s]+)\)")
labelled_link_re = re.compile(r"\[([^\[\]]*)(\]\()([^)\s]+)\)")
bare_path_re = re.compile(
    r"(?<![A-Za-z0-9_./-])/?(?:\.agents/quenching/)?"
    r"(?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+\.md(?:#[A-Za-z0-9_.-]+)?"
)
filename_re = re.compile(r"(?<![A-Za-z0-9_./-])([A-Za-z0-9_.-]+\.md(?:#[A-Za-z0-9_.-]+)?)")
section_re = re.compile(r"§")
GENERIC_FILENAMES = {"AGENTS.md", "README.md", "CLAUDE.md", "index.md", "SKILL.md"}


def tracked_files():
    result = subprocess.run(
        ["git", "ls-files", "-z", "--", ".", ":!.agents/quenching/"],
        cwd=repo, check=True, stdout=subprocess.PIPE
    )
    return [path.decode("utf-8", "replace") for path in result.stdout.split(b"\x00") if path]


def normalize(value):
    value = value.strip()
    value = re.sub(r"^#+", "", value)
    value = value.lstrip("§").strip()
    value = value.replace("`", "").replace("*", "")
    value = re.sub(r"['’]s\b", "", value)
    value = re.sub(r"\s+", " ", value)
    return value.casefold()


def heading_names(relative):
    names = []
    in_fence = False
    fence = None
    try:
        lines = open(os.path.join(repo, relative), encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return names
    with lines:
        for line in lines:
            fence_match = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
            if fence_match:
                marker = fence_match.group(1)[0]
                if not in_fence:
                    in_fence = True
                    fence = marker
                elif marker == fence:
                    in_fence = False
                continue
            if in_fence:
                continue
            heading = re.match(r"^ {0,3}#{1,6}\s+(.+?)\s*#*\s*$", line)
            if heading:
                names.append(normalize(heading.group(1)))
    return names


def relative_target(source, raw):
    target = raw.split("#", 1)[0].strip().rstrip(".,;:)")
    if not target:
        return None
    if target.startswith(("http:", "https:", "mailto:", "#")):
        return None
    if target.startswith(".agents/quenching/"):
        target = target[len(".agents/quenching/") :]
        if any(char in target for char in "*?<>${}|"):
            return None
        return posixpath.normpath(posixpath.join("quenching", target))
    if target.startswith(".agents/skills/"):
        target = target[len(".agents/skills/") :]
        if any(char in target for char in "*?<>${}|"):
            return None
        return posixpath.normpath(posixpath.join("quenching", "skills", target))
    if any(char in target for char in "*?<>${}|"):
        return None
    if target.startswith("quenching/"):
        return posixpath.normpath(target)
    if target.startswith("docs/"):
        return posixpath.normpath(target)
    if target.startswith("/"):
        return posixpath.normpath(target[1:])
    relative = posixpath.normpath(posixpath.join(posixpath.dirname(source), target))
    if os.path.isfile(os.path.join(repo, relative)):
        return relative
    # A path relative to the bundle (`naming/command-surface.md`, `standards/<subject>/<x>.md`)
    # names a standard under `/docs/`: resolve it there before falling back to the basename.
    for bundle in ("docs/standards/", "docs/"):
        rooted = posixpath.normpath(bundle + target)
        if os.path.isfile(os.path.join(repo, rooted)):
            return rooted
    basename = os.path.basename(target.split("#", 1)[0])
    for home in ("quenching/", "docs/"):
        matches = [path for path in same_named(basename) if path.startswith(home)]
        if len(matches) == 1:
            return matches[0]
    return relative


def targets_before(source, marker_start, line):
    """Every file the line names before the marker, nearest first, that exists in this checkout.

    A name every repository has (`AGENTS.md`, `README.md`) is no claim about one file here, and a
    path that resolves to nothing is no target: both fall through to the citing file, the file the
    previous lines named, and the one file whose heading answers the address.
    """
    candidates = []
    # A marker inside a link's text (`[README.md §Model policy](path)`) cites that link's file.
    for match in labelled_link_re.finditer(line):
        if match.start() < marker_start < match.start(2):
            candidates.append((marker_start, match.group(3)))
    for regex, group in ((link_re, 1), (bare_path_re, 0), (filename_re, 1)):
        for match in regex.finditer(line):
            if match.start() >= marker_start:
                continue
            raw = match.group(group)
            if regex is filename_re and raw.split("#", 1)[0] in GENERIC_FILENAMES:
                continue
            candidates.append((match.end(), raw))
    resolved = []
    for end, raw in candidates:
        target = relative_target(source, raw)
        if not target:
            continue
        if measurable(target):
            resolved.append((end, target))
            continue
        # A bare name two files share (`taxonomy.md`) names whichever of them holds the section.
        basename = os.path.basename(raw.split("#", 1)[0])
        resolved += [(end, path) for path in same_named(basename)]
    ordered = []
    for _, target in sorted(resolved, key=lambda item: -item[0]):
        if target not in ordered:
            ordered.append(target)
    return ordered


def same_named(basename):
    return [
        path
        for home in ("quenching/", "docs/")
        for path in files
        if path.startswith(home) and path.endswith(".md") and os.path.basename(path) == basename
    ]


def measurable(target):
    return target.startswith(("quenching/", "docs/")) and os.path.isfile(os.path.join(repo, target))


def targets_on_line(source, line):
    candidates = []
    for match in link_re.finditer(line):
        target = relative_target(source, match.group(1))
        if target:
            candidates.append((match.start(), target))
    for match in bare_path_re.finditer(line):
        target = relative_target(source, match.group(0))
        if target:
            candidates.append((match.start(), target))
    return candidates


def resolve_address(address, headings):
    address = re.sub(r"\s+", " ", address).strip()
    if not address or "<the cited file>" in address:
        return True
    if re.match(r"^[`\"']?[A-Za-z](?:[`\"'.,;:)]|$)", address):
        return True
    range_match = re.match(r"^(\d+)[–-](\d+)(?:[`\"'.,;:)]|\s|$)", address)
    if range_match and all(
        len(heading_matches(number, headings)) == 1
        for number in range_match.groups()
    ):
        return True
    tokens = address.split()
    for count in range(1, min(len(tokens), 32) + 1):
        raw_candidate = " ".join(tokens[:count])
        numeric_heading = re.match(r"^(\d+[a-z]?)\.[\]\[\),;:'\"`]*$", raw_candidate)
        candidate = (
            numeric_heading.group(1) + "."
            if numeric_heading
            else raw_candidate.rstrip(".,;:)]}\"'`")
        )
        key = normalize(candidate)
        if not key:
            continue
        if count == 1 and key in ("the", "a", "an", "what", "why", "how"):
            continue
        matches = heading_matches(key, headings)
        if len(matches) == 1:
            return True
    return False


_NUMBERED_RE = re.compile(r"^\d+[a-z]?\.\s+")


@functools.lru_cache(maxsize=None)
def heading_forms(heading):
    # The forms a heading answers to: itself and its title without the number. Derived once per
    # distinct heading, not once per candidate prefix tried against it.
    title = _NUMBERED_RE.sub("", heading)
    return (heading,) if title == heading else (heading, title)


def heading_matches(key, headings):
    exact = [heading for heading in headings if heading == key]
    if exact:
        return exact
    matches = []
    for heading in headings:
        if any(form == key or form.startswith(key) for form in heading_forms(heading)):
            matches.append(heading)
    return matches


def unique_global_target(address, heading_index):
    address = re.sub(r"\s+", " ", address).strip()
    if not address or "<the cited file>" in address:
        return None
    if re.match(r"^[`\"']?[A-Za-z](?:[`\"'.,;:)]|$)", address):
        return None
    tokens = address.split()
    for count in range(1, min(len(tokens), 32) + 1):
        raw_candidate = " ".join(tokens[:count])
        numeric_heading = re.match(r"^(\d+[a-z]?)\.[\]\[\),;:'\"`]*$", raw_candidate)
        candidate = (
            numeric_heading.group(1) + "."
            if numeric_heading
            else raw_candidate.rstrip(".,;:)]}\"'`")
        )
        key = normalize(candidate)
        if not key:
            continue
        if count == 1 and key in ("the", "a", "an", "what", "why", "how"):
            continue
        hits = [
            (target, heading)
            for target, headings in heading_index.items()
            for heading in heading_matches(key, headings)
        ]
        if len(hits) == 1:
            return hits[0][0]
    return None


files = tracked_files()
source_files = [
    path for path in files if path.startswith(source_roots) and path.endswith(".md")
]
heading_cache = {
    path: heading_names(path)
    for path in files
    if path.endswith(".md") and (path.startswith("quenching/") or path.startswith("docs/"))
}
heading_index = heading_cache
findings = []
checked = 0

for source in source_files:
    try:
        text = open(os.path.join(repo, source), encoding="utf-8", errors="replace").read()
    except FileNotFoundError:
        continue
    lines = text.splitlines()
    active_target = None
    for index, line in enumerate(lines):
        markers = list(section_re.finditer(line))
        if not markers:
            for _, target in targets_on_line(source, line):
                if target.startswith(("quenching/", "docs/")):
                    active_target = target
            continue
        for marker in markers:
            if (
                marker.start() > 0
                and line[marker.start() - 1] == "`"
                and marker.end() < len(line)
                and line[marker.end()] == "`"
            ):
                continue
            window = line[marker.end() :] + " " + " ".join(lines[index + 1 : index + 6])
            address = window.split("§", 1)[0]
            if any(
                match.start() < marker.start() < match.start(2)
                for match in labelled_link_re.finditer(line)
            ):
                address = address.split("](", 1)[0]
            # The files this line names before the marker are the claim, and only they are
            # tried: a section absent from every one of them is a finding, never a fallback to
            # the citing file. With no file named, the address is the citing file's own, or the
            # file the previous lines named, or the one file whose heading answers it.
            targets = targets_before(source, marker.start(), line)
            if not targets:
                targets = [source]
                if active_target and active_target != source:
                    targets.append(active_target)
                global_target = unique_global_target(address, heading_index)
                if global_target and global_target not in targets:
                    targets.append(global_target)
            target = next(
                (
                    candidate
                    for candidate in targets
                    if measurable(candidate)
                    and resolve_address(address, heading_names(candidate))
                ),
                targets[0],
            )
            if target not in heading_cache:
                heading_cache[target] = heading_names(target)
            checked += 1
            if not measurable(target) or not resolve_address(address, heading_cache[target]):
                findings.append((source, index + 1, target, "§" + address.strip()))
        for _, target in targets_on_line(source, line):
            if target.startswith(("quenching/", "docs/")):
                active_target = target

if findings:
    for source, line, target, address in findings[:200]:
        print("         %s:%d: %s -> %s" % (source, line, address, target))
    if len(findings) > 200:
        print("         … and %d more" % (len(findings) - 200))
    print("  FAIL   cited sections: %d distinct, over %d checked" % (len(set(findings)), checked))
else:
    print("  ok     cited sections: %d checked, all resolve" % checked)

if not checked:
    print("  no section addresses could be measured — this is not a pass")
    sys.exit(2)
sys.exit(1 if findings else 0)
PY
  case $? in
    0) ;;
    2) echo; echo "  section citation check could not be measured"; exit 2 ;;
    *) FAIL=$((FAIL+1)) ;;
  esac
  echo

  # A `cq <pillar> <verb>` the shipped prose tells its reader to run is a claim about the CLI, and
  # the CLI's own parsers are the base it is measured against: `cq_calls.check_cq_calls` reads the
  # pillar table from `assets/bin/cq` and walks each pillar's `build_parser()`, the same reading
  # `cq components lint` gives command bodies. References and skill files are read here because
  # the lint stops at the body — `cq specs backlog reindex` lived in a reference, green, until
  # spec 2246 removed it by hand.
  python3 - "$REPO" <<'PY'
import os
import subprocess
import sys

repo = sys.argv[1]
bin_dir = os.path.join(repo, "quenching", "assets", "bin")
sys.path.insert(0, bin_dir)
try:
    from quenching.components.cq_calls import check_cq_calls, extract_calls
except ImportError as error:
    print("  the cq parsers did not load from %s: %s" % (bin_dir, error))
    print("  nothing could be measured — this is not a pass")
    sys.exit(2)

listed = subprocess.run(
    ["git", "ls-files", "-z", "--", "quenching/references", "quenching/skills"],
    cwd=repo, check=True, stdout=subprocess.PIPE,
).stdout.split(b"\x00")
sources = [path.decode("utf-8", "replace") for path in listed if path.endswith(b".md")]

findings, calls = [], 0
for source in sources:
    with open(os.path.join(repo, source), encoding="utf-8", errors="replace") as handle:
        body = handle.read()
    calls += len(extract_calls(body, ("cq",)))
    findings += [(source, issue) for issue in check_cq_calls(body)]

for source, issue in findings[:200]:
    print("         %s:%d: `%s` — %s" % (source, issue.line, issue.call, issue.detail))
if len(findings) > 200:
    print("         … and %d more" % (len(findings) - 200))
# A sweep that read no file, or found no call in what it read, measured nothing.
if not sources or not calls:
    print("  no cq call could be measured in %d file(s) — this is not a pass" % len(sources))
    sys.exit(2)
if findings:
    print("  FAIL   cited cq calls: %d, over %d checked in %d file(s)" % (len(findings), calls, len(sources)))
    sys.exit(1)
print("  ok     cited cq calls: %d checked in %d file(s), all parse" % (calls, len(sources)))
PY
  case $? in
    0) ;;
    2) echo; echo "  cq call check could not be measured"; exit 2 ;;
    *) FAIL=$((FAIL+1)) ;;
  esac
  echo
fi

# --------------------------------------------------------------------------- #
# Half 3 — the shipped prose cites only what a target can have.
#
# Three assertions over what the plugin SHIPS: the prose (skills, references, agents) and every
# file `assets/` installs, of any type (all but `checks/`, `evals/` and the two READMEs):
#   - a markdown link to a `/docs/**.md` in the prose resolves against the published skeleton,
#     `quenching/assets/knowledge/`, or the design brand pack, `assets/design/brand-pack/docs/`;
#   - a bare `docs/standards/**.md` path names a standard a target can have: one the skeleton
#     carries, or `automation/<name>.md`, born from `assets/templates/automation/<name>-standard.md`.
#     Under `assets/` a link is read as such a path, since a template links what is born with it;
#   - a standard only this repository has is not cited short either: as `<folder>/x.md`,
#     `standards/<folder>/x.md`, or a file name that only `docs/standards/` carries. A short form
#     that is a file beside the citer, or under `quenching/references/` or `quenching/`, is that
#     file. A renamed or deleted standard is not known here.
#
# WHY THIS IS NOT A CORRECTION OF HALF 2. Half 2 is right that a shipped tree describes another
# repository — it exempts `assets/knowledge/` and `assets/templates/` for exactly that reason. It
# just never applied the same reading to `commands/**` and `assets/references/**`, which are shipped
# the same way and read inside the target with the target paths. So half 2 resolves those links
# against THIS checkout, where every standard exists, and reports a link that is dead in every other
# repository as fine. The two halves measure the same text against different bases and neither
# subsumes the other: half 2 catches a link to a standard that exists nowhere, half 3 a link to one
# that exists only here.
#
# THE TWO SPELLINGS HAVE TWO BASES. A link promises a destination, so only the skeleton answers
# it. A bare path may name a standard the target creates from a template. Neither may name a
# standard only this repository has: the reader of a target would follow it to nothing, so the text
# states the rule in few words instead. A path with a placeholder or a glob (`<area>`, `*`) is no
# claim about one file and is not read. There is no allowlist.
#
# Both spellings of the same promise are one claim: rooted at the repo (`/docs/...`) and
# written relative to the citing file (`../../../docs/...`) normalize to the same tail.
#
# The instrument does not measure itself: this file is under `assets/checks/`, which is not
# installed and so not swept.
# --------------------------------------------------------------------------- #
if want 3; then
  echo "3. the shipped prose cites only what a target can have"
  git ls-files -z -- 'quenching/skills' 'quenching/references' 'quenching/agents' \
                     'quenching/assets' | python3 -c '
import os, re, subprocess, sys

skeleton = "quenching/assets/knowledge"
brand_pack = "quenching/assets/design/brand-pack/docs"
templates = "quenching/assets/templates/automation"
# A markdown link whose target names a file in the bundle, in either spelling. The optional `#frag`
# is an address inside the page, never part of the claim that the page exists.
LINK_RE = re.compile(r"\]\(([^)\s#]*docs/[A-Za-z0-9_./-]+\.md)(?:#[^)\s]*)?\)")
BARE_RE = re.compile(r"docs/standards/[A-Za-z0-9_./-]+\.md")
# A `.md` token standing alone, so a placeholder or a glob before it claims nothing.
SHORT_RE = re.compile(r"(?<![A-Za-z0-9_./<>*{}-])[A-Za-z0-9_./-]+\.md(?![A-Za-z0-9_-]|\.[A-Za-z0-9])")
ASSETS = "quenching/assets/"
NOT_INSTALLED = (ASSETS + "checks/", ASSETS + "evals/", ASSETS + "README.md",
                 ASSETS + "templates/README.md")


def carried(tail):
    return any(os.path.exists(os.path.join(base, tail)) for base in (skeleton, brand_pack))


def born(tail):
    folder, name = os.path.split(tail)
    return (folder == "standards/automation"
            and os.path.exists(os.path.join(templates, name[:-3] + "-standard.md")))

def reachable(tail):
    return carried(tail) or born(tail)


shipped = [rel for rel in sys.stdin.buffer.read().decode("utf-8", "replace").split("\x00")
           if rel.startswith(ASSETS) and not rel.startswith(NOT_INSTALLED)
           or rel.endswith(".md") and not rel.startswith(ASSETS)]
listed = subprocess.run(["git", "ls-files", "-z", "--", "docs/standards"],
                        check=True, stdout=subprocess.PIPE).stdout.decode("utf-8", "replace")
# The standards of this repository, and the file names that only they carry.
standards = {rel[len("docs/"):] for rel in listed.split("\x00") if rel.endswith(".md")}
names = {os.path.basename(tail) for tail in standards}
names -= {os.path.basename(rel) for rel in shipped}
names -= {os.path.basename(tail) for tail in standards if reachable(tail)}
# Each counted alone: one citation count lets either side of the sweep hide an empty other.
for size, reason in ((len(standards), "no standard is tracked under docs/standards/"),
                     (sum(not rel.startswith(ASSETS) for rel in shipped), "no prose file was swept"),
                     (sum(rel.startswith(ASSETS) for rel in shipped), "no file under assets/ was swept")):
    if not size:
        print("  %s\n  nothing could be measured — this is not a pass" % reason)
        sys.exit(2)


def short_claim(rel, cited):
    # None: no standard is named. Otherwise whether a target finds what was cited.
    path = cited.lstrip("/")
    if "/" in path:
        tail = path if path.startswith("standards/") else "standards/" + path
        if tail not in standards:
            return None
    elif path in names:
        tail = None
    else:
        return None
    beside = (os.path.dirname(rel), "quenching/references", "quenching")
    return (any(os.path.exists(os.path.join(base, path)) for base in beside)
            or tail is not None and reachable(tail))


findings, checked = [], 0
for rel in shipped:
    linked = not rel.startswith(ASSETS)
    with open(rel, encoding="utf-8", errors="replace") as handle:
        for number, line in enumerate(handle, 1):
            if linked:
                for cited in LINK_RE.findall(line):
                    checked += 1
                    if not carried(cited.split("docs/", 1)[1]):
                        findings.append((rel, number, cited))
                # The link targets were judged above; what is left of the line holds the rest.
                line = LINK_RE.sub("]", line)
            for cited in BARE_RE.findall(line):
                checked += 1
                if not reachable(cited.split("docs/", 1)[1]):
                    findings.append((rel, number, cited))
            for cited in SHORT_RE.findall(BARE_RE.sub(" ", line)):
                found = short_claim(rel, cited)
                if found is None:
                    continue
                checked += 1
                if not found:
                    findings.append((rel, number, cited))

for rel, number, cited in findings[:200]:
    print("         %s:%d: %s" % (rel, number, cited))
if len(findings) > 200:
    print("         … and %d more" % (len(findings) - 200))

# A run that extracted no citation measured nothing, and would otherwise report the empty corpus as
# clean — the same arming proof halves 1 and 2 each carry in their own shape.
if checked == 0:
    print("  no citation was extracted — the corpus is empty or the pathspec excludes everything")
    print("  nothing could be measured — this is not a pass")
    sys.exit(2)
if findings:
    print("  FAIL   shipped bundle citations: %d of %d name a file a target cannot have"
          % (len(findings), checked))
    sys.exit(1)
print("  ok     shipped bundle citations: %d checked, a target can have every one" % checked)
'
  case $? in
    0) ;;
    2) echo; echo "  half 3 could not be measured"; exit 2 ;;
    *) FAIL=$((FAIL+1)) ;;
  esac
  echo
fi

if [ "$FAIL" -gt 0 ]; then
  echo "  $FAIL failing assertion(s)"
  exit 1
fi
echo "  every half selected is clean"
exit 0
