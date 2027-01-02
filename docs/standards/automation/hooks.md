---
type: standard
title: Scoped hooks
description: Where a hook may be installed, what each scope and handler costs, and the policy defaults every hook obeys
resource: .claude/settings.json, integrations/opencode-guard/**, quenching/assets/githooks/**, quenching/assets/hooks/protect-branches.py, scripts/githooks/**, quenching/skills/**, quenching/assets/bin/quenching/components/**, quenching/tests/test_hook_prefix.py
tags: [automation, hooks, performance, budget]
timestamp: 2027-01-01
audience: both
authority: current
source: 2026-07-27, 2026-08-03, enxugar-create-e-eliminar-o-rung-hooks, 2026-08-06; the SessionStart adoption hook, spec 458 (2026-11-25); spec 2588 (when a prohibition becomes a mechanism); spec 3159 (branch creation in the primary checkout); lineage in ADR 0004
maintainer: quenching
---

# Scoped hooks

<!-- rules -->

A hook charges **other people's operations**: it fires on events the command that installed
it does not own, so a session-wide hook taxes every iteration in the repo — including every
one it never helps. This repo therefore installs every hook at the **narrowest scope that
still catches what it exists to catch**, minted by `/quenching-components hook-new` under one plan → one
OK, inventoried (report-only) by `/quenching-align components`.

## The scope ladder — narrowest first

1. **Skill-scoped** — `hooks:` in the owning command's frontmatter; fires only while that
   command runs. The default home for a check tied to one workflow.
2. **Operation-scoped** — a `settings.json` hook with an event + `matcher` (+ `if` gate);
   fires only on matched tool calls.
3. **Gated wide event** — a `Stop`/`UserPromptSubmit` hook made cheap by construction:
   dirty-gated by a marker file (an untouched turn costs one stat) or `once: true`. No live
   example in this repo today — the plugin's own dirty-gated `Stop` hook, once the standing
   example, was retired along with the capability it checked (§What this repo's own surface
   does under it).
4. **Unmatched session-wide** — a finding (`sk-hook-unmatched`) unless the reason nothing
   narrower suffices is stated where the hook is wired.

## The handler ladder — cheapest first

1. **`command`** — deterministic script; prints `{}` on no-match, so a non-firing turn costs
   process time and **zero tokens**.
2. **`prompt`** — one cheap-model judgment per firing.
3. **`agent`** — a full-model inference per firing; on a per-tool-call event this is
   `sk-hook-llm-frequent` and demands a stated reason.

Climb only when the rung below cannot express the check; a fast `command` rung deciding the
deterministic 95% may share a matcher with a `prompt` rung for the judgment tail.

## Policy defaults

- **Warn by default; block by consent** — a blocking hook is chosen by the human at mint,
  per rule.
- **Intrusive rules are born disabled**, their body saying when to enable them.
- **Fail open on infrastructure, fail closed on scope** — a crashed script never blocks the
  session; an unclassifiable event matches nothing.
- **Every hook carries a `timeout`** sized to its event's frequency.
- **`Stop` hooks honor `stop_hook_active`** — the re-fire loop guard.
- **Hooks are independent** — matching hooks run in parallel and never see each other's
  output; two hooks that need an order are one hook. quenching's own hooks of one matcher share
  one process instead (§What this repo's own surface does under it), in declaration order.
- **Every hook states its cost claim** at mint: event × frequency × handler cost × fast-path
  cost on no-match.
- **A handler whose script may not be installed guards its own absence.** `python3 <missing-file>`
  exits **2**, and on `PostToolUse` exit 2 feeds stderr back as an error — so a hook pointing at
  an optionally-installed checker turns every matched tool call into a reported failure in exactly
  the repos that never installed it. Lead with the guard, and keep the checker's own exit code:
  `test -f "<path>" || exit 0; python3 "<path>"`. A missing handler must be a **no-op**, never a
  finding about the handler.
- **The wired path starts at `$CLAUDE_PROJECT_DIR`, in both halves of the guard and inside double
  quotes.** A hook runs in the session's current directory: from a subfolder a `./` path makes the
  guard skip the check in silence, and without the guard it exits 2 and blocks the tool on
  `PreToolUse`. The proof of a wiring runs the wired command from the root **and** from a subfolder;
  running the script alone does not exercise the path. `quenching/tests/test_hook_mold.py` holds the
  shipped mold to this rule.

## When a prohibition becomes a mechanism

A rule leaves the prose for code when code can decide it with no exception and no judgement. The
preferred form is the first that fits:

1. **A refusal inside `cq`.** It reaches every client.
2. **A lint error in the repository gate.** It reaches every client, after the edit.
3. **A hook.** It stops the act at once, only in the clients that run it, and it fails open.

**The prose leaves only when every supported client is covered**: Claude Code, OpenCode and Copilot.
A hook alone does not cover them while Copilot has no live proof, and a hook with a known open
failure covers none. In both cases one mention stays, in the step where the act happens.

**A mechanism covers the moment it reads.** A hook or a lint over a source file stops the edit, not
the choice a model makes while running that file, so a line addressed to the running model stays.

**The refusal teaches the right path.** Its message says what to do instead and why, in one
sentence: the reader no longer has the prose.

| Rule | Mechanism |
| --- | --- |
| no `context: fork` in a command with a human gate | `sk-fork-gate` (lint error) and `guard-edits` |
| no `haiku` pin in the import-memory sources | `sk-import-memory-model` (lint error) and `guard-edits` |

## A stable prompt prefix

<!-- rules -->

**A hook's answer is a pure function of the event.** The same input must produce the same bytes
from any directory of the project, under any `PYTHONHASHSEED`, timezone or repetition. A hook
fires inside the prompt prefix, and a prefix that changes between two identical calls throws away
the provider's cache for every token after it; the saving is invisible until it is gone, so the
invariant is a check, not a habit. Clock readings, absolute paths, pids, uuids, call ids and ANSI
escapes therefore stay out of `systemMessage` and `additionalContext`: a body that needs one of
them to describe a finding writes it into the artifact or the report, never into the answer.

The root the deployed line resolves is part of the function, not of the caller's directory. It
takes `CLAUDE_PROJECT_DIR`, then `COPILOT_PROJECT_DIR`, then walks up from the working directory to
the first ancestor carrying `.git` — the worktree root — and searches that chain for the
dispatcher; with no `.git` above the cwd the absence guard answers `{}`, never a `.agents` outside
the project. The same event therefore answers the same bytes from the project root, from a
subdirectory and from another worktree of the project.

**The check is `quenching/tests/test_hook_prefix.py`** (`test_hook_prefix` to the gate). It starts
the real installed line against a throwaway target, demands identical bytes from two directories
under two hash seeds, two timezones and repetition, refuses the volatile shapes above, and fails
before the root walk existed. `/quenching-components hook-new` mints under this rule; a new
volatile shape is added to that check before any hook may emit it.

## The `commit-msg` githook

<!-- rules -->

**The subject is judged where every commit passes.** A harness guard reads a command's text, so
`git commit -F <file>` and a commit written in the editor slip past it; git's own `commit-msg` hook
reads the message itself. `cq deploy` ships it as `.agents/quenching/assets/githooks/commit-msg`,
with its body `assets/hooks/commit-msg.py` and the co-authorship guard the body borrows from, for
every harness, inert until a clone points `core.hooksPath` at the githooks. This repository points
it at `scripts/githooks/`, whose `commit-msg` runs the source body.

It judges only where `shared.git.subjectPatterns` is declared
([plugin-configuration.md](../workflows/plugin-configuration.md)); absent, nothing is judged,
co-authorship included. Declared, it:

- refuses a subject (first non-blank, non-comment line) matching none of the patterns;
- refuses a `plan/` subject whose prefix is not the checked-out `plan/<id>-<handle>` branch, read
  from `HEAD` without a process, and, on any spec's branch (`plan/` or typed), a subject prefixed with
  the branch of another spec; a message with the `cherry-pick -x` trailer, any other branch and a detached
  `HEAD` are not judged;
- refuses an AI coding agent's co-authorship anywhere in the message, with the one identity list
  and the opt-outs of `deny-claude-coauthor`;
- only warns on a subject above 72 characters.

Comment lines and everything past the scissors line are not the message, so the diff of
`git commit --verbose` is never judged. The body runs under `python3 -I` and imports nothing of
`cq`. It fails open: an invalid pattern or value skips the pattern check with a warning, and an
unreadable configuration or an interpreter that cannot run it lets the commit through.

## The test-beside-code check

<!-- rules -->

**A task commit that changes code carries a test, where the repository opted in.** Nothing else
asks it at the moment of the commit: `develop` only checks that a task has a `verify:` line and the
verifier audits afterwards. Only a githook reaches every client, so `cq deploy` ships the check as
`assets/hooks/test-required.py`, run by the shipped `commit-msg` after `commit-msg.py` (only that
hook has the subject and the staged files together). This repository's `scripts/githooks/commit-msg`
runs the source body.

It judges only where `shared.git.testRequired` is declared
([plugin-configuration.md](../workflows/plugin-configuration.md)); absent, nothing is judged. Then:

- a commit is a task's when `HEAD` is a `plan/<id>-…` or a semantic `<type>/<id>-…` branch and the
  subject is that branch, or on the latter `<type>(<scope>)`, a colon and a task id (`1.2`); `record`, `conclude` and `merge` subjects, any other branch and a detached
  `HEAD` are not judged;
- a staged set (`git diff --cached`) touching a `code` glob and no `tests` glob is warned about
  (`mode: warn`, the default, exit 0) or refused (`mode: block`, exit 1), the message naming the
  `tests` globs that would satisfy it;
- a staged file matching `tests` counts as a test even when it also matches `code`.

It runs no test and judges no coverage or quality. A malformed value warns and judges nothing, and
the hook fails open like its neighbours.

## The test reminder and the wide-run warning

<!-- rules -->

**Where a repository declares `proof.cost.scopes`, its sessions are reminded of them; nothing is
blocked.** The same `assets/hooks/test-required.py` answers the dispatcher through `decide`, and
`opencode-guard` applies the same rules (`testRun` in `judge.ts`). Both read the `tests.scopes`
block `cq deploy` writes into [`rules.json`](#the-declarative-rules) from the repository's own
configuration, so a changed scope takes effect at the next `cq deploy --write` and `--check` reports
the difference. `modules.json` declares the three hooks with `"when": "testScopes"`: a target
with no scope gets none. On a shell call the body reads the command only when it names `proof` or
the last plain word of a scope (quotes and backslashes set aside).

- **A test run** is a shell segment that runs a declared scope (assignments, wrappers, `bash`, `sh`,
  `./` and the interpreter's version set aside; the slot takes one argument that is not an option, or
  `--affected`, `--lf`, `--last-failed`), or `cq proof run <task|close|ci>`. Quoted text and
  `bash -n` are not runs. A scope that starts with the slot is not written to `rules.json`.
- **A wide run** is a `close` or `ci` run, or `cq proof run close|ci`, while a different `task` scope
  is declared. It is warned, never denied, and the text says the run is right at the close.
- **The reminder.** An edit of a code file leaves `quenching-test-pending` in the worktree's git dir,
  a test run removes it, and `Stop` removes it and tells the agent once through
  `additionalContext`, never `decision: block`. Code is what `shared.git.testRequired.code` or
  `.tests` matches where declared, else anything but `.md`, `.mdx`, `.txt`, `.rst`, `.git/` and
  `.quenching/`.
- **In OpenCode** there is no end-of-turn event: both are instruction entries, the reminder
  (`quenching.pending`) cleared by a test run and the warning (`quenching.wide-run`) by the next run
  that fits one task.

It does not see an edit made through the shell, it is not wired to `SubagentStop`, and a red run
counts as a run.

## The leak check of the shipped githooks

<!-- rules -->

**What is being committed or pushed is searched for leaked secrets.** The shipped `pre-commit` and
`pre-push` look for leaks after the identity check. It judges the staged version of each staged
file, or the added lines, messages and emails of the commits the push publishes, and never the whole
tree. With `shared.git.leakCheck` at `warn`, the default, a finding is printed and the operation goes
on; at `block` it is refused. The hook refuses on exit 10 alone: a check that is missing, fails or
passes 60 seconds is one line on stderr, under `block` too.

**A configuration that cannot be read counts as `block`**, because it may declare it: the file is
there and unreadable, or `shared` or `shared.git` is not an object. The warning and the refusal name
that file as the cause, and `cq doctor` reports no `leakCheck` control for it. The scan still refuses
on a finding alone. In the shipped hooks the identity check reads the same file first and stops the
hook with its own one line, so the leak check says nothing there; `cq git leak` called by a
repository's own hooks is where the `block` shows.

**A lost configuration file goes on judging.** With no file in the working tree, the version `HEAD`
tracks still answers: its `shared.gitIdentity.allowedEmails` judges the emails and its `leakCheck:
block` still refuses, each with a warning naming the `git restore` that brings the file back. Neither
refuses on the loss alone, so the commit that deletes the file on purpose passes with an allowed
email, and once it is committed nothing is declared. A list `HEAD` holds malformed refuses while the
file is only missing from the working tree; with the deletion staged it declares nothing, so that
commit passes. The file is looked for from the asked folder up to the git top.

**`pre-commit` starts `cq` once for both.** `cq git identity --staged --leak` judges the identity
first and, when it is clean, runs `cq git leak --staged`: 0 goes on, 1 or 2 is the identity refusal and
10 the leak one. Any other code is no answer (a `cq` without the flag, a killed process), and the hook
makes the two calls one at a time: the identity refuses when it cannot run, the leak check does not.
`pre-push` keeps the two calls. What counts as a leak is owned by
[security-pillar.md](../architecture/security-pillar.md) §The leak gate.

## The branch protection githooks

<!-- rules -->

**A long-lived branch is guarded where every client writes it.** `/quenching-git push` refuses one,
but a plain `git push` or a local commit never passes through it. `cq deploy` ships the guard as
`assets/hooks/protect-branches.py`, run by the shipped `pre-commit` and `pre-push` after the
identity and leak checks. This repository points `core.hooksPath` at `scripts/githooks/`, whose two hooks run
the shipped ones, `pre-push` after its own leak scan.

It judges only where `shared.git.protectBranches` is `true`
([plugin-configuration.md](../workflows/plugin-configuration.md)). Then:

- `pre-commit` refuses a commit while `HEAD` is the integration branch, the release branch or the
  spec store branch `quenching`; a detached `HEAD` is not judged;
- `pre-push` refuses a ref line that updates or deletes `refs/heads/<integration>`,
  `refs/heads/<release>` or `refs/heads/<store>` (the spec store branch `quenching`, which no
  release exemption opens); tags and every other ref pass;
- `QUENCHING_RELEASE=1` lets the release branch through, and no other. `cq specs release` exports it
  to its commit and tag, and `cq git release push` to its one push of the primary;
- `cq`'s own store writes use `commit-tree` and `push --no-verify`, so they reach no hook and need
  no exemption.

The release branch is `shared.git.releaseBranch`, else `origin/HEAD`, else `main`. It and `HEAD` are
read from the git directory's files and the configuration from the repository file, with no process
and no import of `cq`. It fails open: a value that is not a boolean, an unreadable configuration or
an interpreter that cannot run it lets the operation through. It is a local boundary, not the
host's branch protection: `--no-verify` and a clone without `core.hooksPath` pass it.

## `if`, `args` and `mcp_tool` on the two harnesses

Surveyed on 2026-12-03. Claude Code was measured on CLI 2.1.334 (Linux); Copilot is documentary
only — no usable Copilot CLI or VS Code was on the machine, and its pages were read as search
excerpts, so a field they do not mention is **inconclusive**, never "ignored".

| Field | Claude Code | GitHub Copilot (CLI and VS Code) |
| --- | --- | --- |
| `if` | **honoured** — [hooks reference](https://code.claude.com/docs/en/hooks): a permission rule on one handler, for tool events; measured below | **inconclusive** — no excerpt of the [hooks reference](https://docs.github.com/en/copilot/reference/hooks-reference) or the [VS Code page](https://code.visualstudio.com/docs/agent-customization/hooks) names it |
| `args` (exec form) | **honoured** — measured: `a b` and `$HOME;x` arrived as literal argv | **honoured in Copilot's own format** (`exec` plus `args`, per its hooks reference); `command` plus `args` inside `.claude/settings.json` is **inconclusive** |
| `type: mcp_tool` | **honoured** — measured: the tool was called with `${tool_input.command}` substituted | **inconclusive** — the reference excerpts document `command` and `http` handlers and say nothing about `mcp_tool` |

**What a wrong guess costs on Copilot.** Its reference makes a `preToolUse` command hook
**fail-closed**: a crash or any non-zero exit other than a timeout denies the tool call, and
[copilot-cli#4001](https://github.com/github/copilot-cli/issues/4001) reports exactly that for a
`.claude/settings.json` command its shell could not parse. Whether an unknown field or handler type
counts as such an error is **inconclusive**. VS Code also reads `.claude/settings.json`, and its
Local harness gates the Claude files behind `chat.useClaudeHooks`. So neither `args` nor `mcp_tool`
enters the deployed entry on the strength of this survey: each needs a run on a real Copilot first.
**`if` is the exception** (owner, 2026-12-03, spec 2291): it is published in `.claude/settings.json`
before a Copilot run is measured. **Protection never depends on a runtime honouring it** (2026-12-13,
spec 2316): every shipped body refilters on its own (`test_hook_rules_cost.py`), and since spec 3245
the deploy writes no `if` for a shipped shell body. **Residual risk:** a runtime that refuses the
whole hooks file because of an `if` field would switch every hook off; nothing detects that today.

**Measured on Claude Code** (CLI 2.1.334 and 2.1.336, Linux, a throwaway project whose handlers
appended to a marker, `claude -p` with `--debug-file`): a handler whose `if` does not match starts no
process (the log reads `Skipping hook due to if condition … not matching`), on `PreToolUse` and on
`PostToolUse`; `PostToolUse` fires only when the command succeeded. A rule that names more than the
program also starts its handler on a command holding `$(…)`, a backtick or `$VAR`, and one handler
takes one rule, so a list of rules is a list of processes (spec 3245, below).

## What this repo's own surface does under it

**The source declares its hooks in `modules.json`; deploy installs them.** A module lists its hooks
in `owned.hooks` (`name`, `event`, `matcher`, `timeout`, optional `if`; the body is the Python file
`assets/hooks/<name>.py`), and `cq deploy` merges them into the target's `.claude/settings.json`.
The owner of a hook is the module that declares it.

**Two harnesses read that file, so the command is one polyglot line.** Claude Code runs a hook
command through bash (Git Bash on Windows); the GitHub Copilot harness — the VS Code Agents window
and the Copilot CLI — reads the same `.claude/settings.json` and, on Windows, runs the command
through PowerShell or cmd, where a bash line fails and a failed `preToolUse` command **denies the
tool call**. The deployed command is therefore `<python prefix> -I -c "<code>" <name> <name>…`,
where `<code>` holds no `$`, no backtick, no `%`, no `!` and no inner double quote, and each `<name>`
matches `[A-Za-z0-9_-]+` or is a repository body's relative `.py` path (the repository bodies below; the
deploy refuses any other), so bash, PowerShell and cmd all hand it to Python unchanged. The first
argument is `--deadline=<seconds>` (the deadline below). **The prefix stays literal here, never an
environment variable**: `${QUENCHING_PYTHON:-python3}` is read that way only by bash, while Claude
Code on Windows without Git Bash runs the hook in PowerShell (the per-hook `shell` field defaults
to `powershell` there) and Copilot runs PowerShell or cmd, where the form is an error and the
denies would switch off in silence. The per-machine interpreter is the MCP server's
(`QUENCHING_PYTHON`, [deploy-mode.md](../architecture/deploy-mode.md#mcp-registration)); under Git
Bash the hook's `python3` follows the shell's `PATH`, which finds an extensionless uv script too. The code resolves the project root in one order: `CLAUDE_PROJECT_DIR` (both
harnesses export it), then `COPILOT_PROJECT_DIR` (Copilot's own), then a walk up from the working
directory to the first ancestor carrying `.git` — the worktree root. It prints `{}` when the
dispatcher is not installed — the absence guard, inside Python — and otherwise runs
`assets/hooks/dispatch.py` as `__main__` with the body names as its arguments. With no `.git` above
the cwd the walk has nowhere to go, so the guard answers `{}` rather than a `.agents` outside the
project.

**One process per shell call, whatever the command.** Claude Code starts every matching handler in
parallel, so the deploy writes one group per `(event, matcher)` pair of `owned.hooks` and, for a
shell pair (matcher of `Bash`, `PowerShell`, `bash`, `powershell` only, on `PreToolUse` or
`PostToolUse`), **one handler with no `if`** over every body. A narrower shell matcher of the same
event joins the wider one. Two cases keep `if`: a pair whose bodies all declare the same single rule
(it starts nothing on other calls, and one process on those), and a pair that is not a shell's, which
gets one handler per rule as before. `dispatch.py` reads stdin once, calls each body's
`decide(raw) -> dict` and combines the answers in declaration order: the first
`permissionDecision: deny` wins and every deny reason is kept; `systemMessage` joins with `"; "`,
`additionalContext` with `" "`; a `{"decision": "block", "reason": …}` (`Stop`, `SubagentStop`,
`PostToolUse`) blocks and the reasons join. A body that is not installed, has no `decide`, raises or
calls `sys.exit` is skipped; an error of the dispatcher itself prints `{}`; it always exits 0. A body
stays runnable alone as `__main__`. An older layout (one handler per body, or per rule) is still
recognised as quenching's by its marker path, so `cq deploy --check` reports `settings` drift and one
`--write` replaces it in place; a key the user added to any handler it replaces stays (`async`,
`asyncRewake` and `once` only where all of them had it).

**No pattern may backtrack over a long run.** A hook past the harness timeout lets the call through,
so the patterns the dispatcher and the shell bodies read a command with, `guard-shell`'s `FAST`
among them, are timed on 20,000 hostile characters (`test_hook_dispatch.py`). `guard-shell`'s own
parsing reads each nested text and judges each token list once per command, in Python and in
`judge.ts`; a hostile command of many thousand characters can still take it past the deadline.

**A body is loaded only if it may have something to say.** Compiling and running `guard-shell.py`
costs about 10 ms, the other bodies under 1 ms each, so the dispatcher loads `guard-shell` only when
its own `FAST` pattern matches the command, and `test-required` reaches the shell tokenizer only when
a word of a scope is there. Every shipped body refilters on its own (`test_hook_rules_cost.py`).

**Repository bodies with `if`.** A body of `shared.dispatch.bodies` may not refilter, so its rules
still hold: the deploy writes them to `rules.json` (`dispatch`), with the shells of a narrower
matcher, and the dispatcher skips the body only when it reads the command as matching none. The reading is
meant to start at least where Claude Code does: a body is skipped only for a command of plain shape
(programs written plainly, words, quoted strings, `$(…)` of plain words, joined by operators) that
holds none of a rule's literal words. It runs whenever the answer is not sure: a shell keyword,
braces, a subshell, a trailing operator or redirection, a redirection to a variable, `$[`, `$"`, a
program that is a variable, a substitution or variable on a rule that names more than the program, a
command of more than 4,000 characters, a heredoc, a PowerShell alias, no `CLAUDE_CODE_ENTRYPOINT`,
a tool other than `Bash` and `PowerShell`. A harness that ignores `if` keeps running it.

**A repository body is meant not to cancel a denial of quenching's own.** The dispatcher runs
quenching's bodies first and, when one denies, writes the answer without reading the repository
bodies' rules or loading one (its own denial would only add a reason; a body that records refused
calls does not see that one). stdout is the dispatcher's: before any body loads, fd 1 and
`sys.stdout` point at stderr, and the answer goes
to a copy of the original, so a `print`, a closed or swapped `sys.stdout` and a child process change
nothing. What a repository body can still take away, by ending the process or by holding the
interpreter lock past the deadline, is an `ask`, a warning or another repository body's denial. It
also runs after quenching's bodies, on what they left of the deadline.

**What one start costs, and why one.** Measured on 2026-12-27 (CLI 2.1.358, Linux, Python 3.12.3, 12
cores, loaded). With a handler per rule, a command holding `$(…)`, a backtick or `$VAR` started every
rule that names more than the program: 20 handlers here, 148 ms wall and 1,057 ms of CPU, against
52 ms and 51 ms for one process that runs every body. Every round that closed a gap of the filter
added rules. In a sample of one machine's shell commands, 73% would have started no
hook, 16% one and 10% sixteen or more (they hold `$` or a backtick). **One start on every call is a
trade, not a saving on both counts:** the average CPU per call falls from about 110 ms to about
47 ms, and the average wall time grows by about 20 ms, because a plain command now pays 30 to 48 ms
and only one command in ten saves about 110. Wall time would break even with `$` or a backtick in
one command in five to one in three; CPU breaks even at about one in twenty-five.
The entry imports the dispatcher, so its cached bytecode is used (29 ms
against 38 ms through `runpy`). `-S` is not used: it saves about 2 ms and takes site-packages from
repository bodies.

**A loose entry of `PATH`, `PYTHONPATH` or `LD_LIBRARY_PATH` means the folder where the process
started.** An event names its own folder and a body may start a program there, where an empty or
relative entry would be read, by the shell's search, by Python or, on Linux, by the loader. So, before
any body loads, `dispatch.py` makes each such entry absolute from the folder the hook process started
in, and `cq` does the same at its start for all that it starts. A command the repository declares gets
the three variables as the person had them (`common/tools.py` `anchor_loose_entries`, `declared_env`).
An entry of `LD_LIBRARY_PATH` that begins with the loader's token `$ORIGIN` or `${ORIGIN}` stays as it
is; `$LIB`, `$PLATFORM` and a name such as `$ORIGINAL` are relative entries like any other. A variable that is written names each folder once; where it would still pass the size the
system takes for one variable, its loose entries are dropped, and where the values as given cannot be
kept, a declared command gets the entries written in full. With no loose entry nothing is written and
no file is read. `dispatch.py` holds its own copy of the rewrite, because a deploy with no `cq` package
(hosted, uvx) carries no `tools.py`; `test_loose_entries.py` holds the two equal.

**The deadline.** The harness kills a hook at its `timeout`, but on Windows that kills the shell and
leaves the Python child blocked on its stdin read: 62 dispatchers measured alive two days after
their parent died. So the dispatcher bounds itself: stdin and every body run on a worker thread,
and the main thread waits `--deadline=<seconds>` — the entry's `timeout` minus 5 s, at least 1 —
then prints what is in (`{}` when nothing is) and ends the process with `os._exit(0)`. **The deadline fails open**, exactly like
the harness timeout it precedes: a body that would have denied but had not answered yet is cut, and
the call goes through. In a shared shell handler each body runs in a thread of its own and the
deadline prints the answers already in, so a slow body takes no other's denial. `PreToolUse` waits **30 s** (`modules.json`), sized to a Windows machine
under an on-access antivirus where the chain takes 10–30 s; the repository changes it with
`shared.dispatch.timeout` (integer ≥ 6), and `SessionStart` keeps its own 300 s.

**Repository bodies.** A target that keeps hook bodies of its own declares them in
`shared.dispatch.bodies` — `[{path, event, matcher, timeout?, if?}]`, read from the repository
document only — and shares the interpreter start of its handler instead of paying one chain per hook. `path` is a
`.py` relative to the repository root in letters, digits, `_`, `.`, `-` and `/`, with no `..`
segment; `event` is `PreToolUse`, `PostToolUse`, `SessionStart`, `Stop` or `SubagentStop`; anything else refuses the deploy
(`ct-deploy-dispatch`) before a file is written, and a missing file only warns. The body exposes
the same `decide(raw) -> dict`, joins the handler of its `(event, matcher)` after quenching's bodies — a
pair quenching does not declare gets a group of its own — and the
dispatcher resolves it against the root four levels above `.agents/quenching/assets/hooks/`,
skipping a path that resolves outside it (a symlink included). It runs with the same trust as a
hook the repository writes into its own `.claude/settings.json`: the declaration is versioned and
reviewed like that file, so no new grant is involved. The repository's own older entries stay
its own; removing them is its change. On Windows a body, like a git hook that `cq` sets off, finds no
program of the current folder by a bare name: write `.\gradlew`, not `gradlew`.

**End-of-turn reminders.** `PostToolUse`, `Stop` and `SubagentStop` carry three kinds of body.
`test-required` is the shipped one ([above](#the-test-reminder-and-the-wide-run-warning)). In this
repository `scripts/hooks/pending.py` (declared in `shared.dispatch.bodies`) writes the empty marker
`.quenching/hooks/deploy-pending` (a source under `quenching/skills|references|assets` was edited;
of the runtime in `assets/bin/`, which is not copied here, only `common/leak_patterns.py` and
`deploy/`, which writes files, count, and OpenCode's guard reminds for the same)
on `PostToolUse` of Edit/Write, clears it when the shell finishes a `cq deploy … --write`
(`PostToolUse` of the shell fires only on success, so no exit code is read), and `Stop` blocks
**once**: it deletes the marker as it blocks and answers `{}` under `stop_hook_active`, so the turn
after the reminder is never blocked again. The quiet path costs one `os.path.exists`. Its
`PostToolUse` is declared twice: Edit/Write and PowerShell with no `if`, and Bash with the one rule
`Bash(*cq*deploy*--write*)` — the one rule of its pair, so it stays on the handler and any other
`Bash` call starts no process. It names every launcher and spacing the body's `DEPLOYED` accepts
(`test_pending_hook.py`), and `--write` keeps `cq deploy --check` out. The rule only saves cost:
the body still matches the command itself, so a harness that ignores `if` gets the same result, and
the PowerShell tool, never measured, keeps the unfiltered handler. Shipped with `quenching-specs`: `spec-pointer` shares the
`SessionStart` pair of `adopt-worktree` and, on `source: compact` only, reads `.git/HEAD` and answers
a constant pointer to `cq specs status <id>` for a `plan/<id>-…` or semantic `<type>/<id>-…` branch (`{}` elsewhere);
`report-check` runs on `SubagentStop` of the spec runner and verifier and, when the event carries
`last_assistant_message`, blocks once asking to redo a report that lacks lines of the fixed format
— without the field it answers `{}` and the check is not delivered.

**The prefix is a direct interpreter, never `uv`.** It is the one that starts the MCP server — the
repository's `shared.mcp.command` when declared, else the one the last deploy recorded, else the
first of `python3`, `python` and `py -3` that runs a Python 3.11 or later on the deploying machine
(no version is pinned), else `python3` — **except** when that prefix starts with `uv` or `uvx`:
`uv run` resolves the project on every call and exits **2** on failure, which Claude Code reads as a
block of the tool call, so one broken environment would block every shell call of the session.
There the hooks and the MCP server take the prefix the last deploy recorded for the hooks
(`claudeSettings.command` in the manifest), else the first of those three candidates that runs, and
the deploy says so in a warning: the server would otherwise resolve the project before answering
the harness. A Windows target is found without a
declaration, and `python3` as only the Store alias there is skipped. The marker path
`.agents/quenching/assets/hooks/<name>.py` stays a literal substring of the command, which is how the merge
finds its own entry — an older `<name>.sh` entry is recognised too and rewritten in place.

**A deploy starts no program a repository names.** Before it runs a prefix (the probe, the bytecode,
`cq bootstrap` over `.mcp.json`) it asks one question, `mcpfiles.startable`: is it a plain Python
(`python`, `python3`, `python3.<n>`, or `py` with a `-3` version), found in an absolute folder of
`PATH` outside the repository? That program runs by its full path, from the home, with no folder of
the repository in `PATH` (`tools.apart_from`), so neither a version manager's pin nor a `.venv` there
chooses it. Any other prefix is still written in the files as it is, and reported as not checked.

**A body reads both input shapes.** Claude Code, and Copilot's `PreToolUse` alias, send
`tool_input.command`; Copilot's native `preToolUse` sends `toolArgs`, an object or JSON text. The
output stays `hookSpecificOutput.permissionDecision`, which both accept. The matcher names both
shell tools (`Bash|PowerShell|bash|powershell`), so a Windows session's PowerShell calls are guarded
too.

**A separate `.github/hooks/` file is not shipped.** It is Copilot's own format, but Copilot also
reads `.claude/settings.json`, so a second file would run every hook twice there.

**No `WorktreeCreate` hook is generated.** The worktree belongs to the quenching flow, which takes a
slot with `cq git worktree acquire`. A harness hook that cut its own worktree would hand a session a
tree with no slot lock, no `worktreeSetup` and no `branch:` record. **A `SessionStart` hook is not a
`WorktreeCreate`**: it cuts nothing and takes no slot; it adopts a checkout that already exists
(`adopt-worktree` below).

**`deny-claude-coauthor`.** `quenching-specs` declares one rung-2 `PreToolUse` hook matched to
the shell tools, running `assets/hooks/deny-claude-coauthor.py` (30-second timeout, absence-guarded). It denies a
message-writing command (`git commit`/`merge`/`tag`/`notes`, `gh pr`, `cq git`) that carries the
co-authorship of an AI coding agent — a `Co-Authored-By:` trailer naming Claude/Anthropic, Copilot,
Codex/OpenAI or OpenCode, the `noreply@anthropic.com`/`noreply@openai.com` addresses even under
another display name, or a `Generated with`/`Generated by` line naming one of them — a block chosen
by the owner on 2026-10-18 and widened on 2026-11-25 from Claude alone to every identity the plugin
names. The identities are one constant (`AGENTS`), never a branch per client: a new agent enters by
one entry and one test case. A `Co-Authored-By:` naming a person passes. The body's name is
historical — the declaration, the matcher and the settings entry stay stable while the scope widens.
Rung 1 does not suffice: a skill-scoped hook misses every commit made outside
`/quenching-git commit`. Cost claim: every shell call × one regex over the raw input inside the
shared dispatcher process, zero tokens on no-match; the JSON is parsed only when that regex names a
co-author. It reads `gh` also as `gh.exe`, by path and with `-R`/`--repo` before `pr`. It denies rather than
rewrites, because `updatedInput` applies only paired with `allow`, which would auto-approve the
whole command. Opt-out: `QUENCHING_ALLOW_AGENT_COAUTHOR=1`; the historical
`QUENCHING_ALLOW_CLAUDE_COAUTHOR=1` stays accepted.

**`warn-git-add-all`.** `quenching-git` declares a rung-2 `PreToolUse` hook on the shell tools that warns
(never blocks) on two things: `git add -A`, `--all` and `.`, citing `/quenching-git commit`; and a
command that skips the git hooks — `--no-verify`, `git commit -n`, `git -c core.hooksPath=` — since
the leak and identity gates only exist while those hooks run. Both rules share one body, so a shell
call runs them in one body; the file keeps its first rule's name because the dispatcher is handed
it by name. Cost claim: every shell call × one
pass over the raw input per rule inside the shared dispatcher process — each rule's fast path is
`git` then the rest, searched from the first `git` of each stretch the rule reads (between
separators for staging, between newlines for the bypass), since read as one regex it rescanned the
text once per `git` and took 45 s on 10,000 lines, past the dispatcher's deadline — zero tokens on
no-match; a fast-path hit is confirmed on the tokenized
command, so a quoted commit message or an `echo` that only mentions a flag stays silent, and so
does the source a `python3` or `node` here-document with a quoted delimiter holds (only where its
opening is outside quotes, comments and other here-documents). It reads the command text only — a hook path
set by `git config` beforehand, a variable or an alias goes unseen — so it is a reminder, not a
boundary. A skill-scoped rung 1 does not exist for it: the skill bridge is a byte copy and carries
no frontmatter hook.

**`guard-shell`.** `quenching-git` declares a rung-2 `PreToolUse` hook on the shell tools, running
`assets/hooks/guard-shell.py`. It **denies** a forced push — `git push --force`/`-f`, also beside
`--force-with-lease` (git lets the force win), `--mirror` (git force-updates every ref it pushes), or
a refspec starting with `+`, each also as an abbreviation git may resolve to it (`--for`/`--forc`
for `--force`, `--m` up to `--mirro` for `--mirror`) — while a branch deletion (`--delete`, a `:x` refspec) and
`--force-with-lease` alone pass; the creation of a push-mirrored remote, which makes a plain `git push` force every
ref (`git remote add --mirror` or `--mirror=push`, `git config remote.<x>.mirror true`; `--mirror=fetch`,
`git clone --mirror` and `mirror false` pass), without reading any configuration at `git push` — a mirrored
remote that already exists in `.git/config` goes unseen; `gh pr merge --admin`, also as `--admin=<value>` unless the
value is one gh reads as false; `az repos pr update|create --bypass-policy` (bare, `=<value>` or its unambiguous
abbreviation, unless the value is one `az` reads as false: `false`, `f`, `no`, `n`, `0`; the call is `az repos pr` when ANY position after `az` holds `repos` followed by `pr`, a `\`+newline continuation is joined in both runtimes, in the verdict and in the `FAST` pre-check; a CR has two readings, which the guard judges both in both runtimes whenever the command holds one, keeping the strictest verdict (`deny` > `warn` > allow): every CR removed before the command is read, as in a Cygwin `igncr` shell (`\`+CRLF stays a continuation), and every CR a literal character of the word, as in bash on Linux, whether raw, glued to a word, after `\` with or without an LF (never whitespace: `--force\`+CRLF+`-with-lease` is no `--force` and `cp .env /tmp/x \`+CRLF+`./backup/` has no `./backup/` destination), where an LF after it still ends the command, so the next line runs as a command of its own and is judged as one. A heredoc's delimiter has three readings, summed like the others in both runtimes: the regex of the base reading (`<<`, an optional `-`, `\`, a quote, an identifier), which never changes and always runs; bash's word after its quote removal, which runs to the next unquoted metacharacter (blank, LF, `;`, `&`, `|`, `<`, `>`, `(`, `)`), keeps `'…'` literal, lets `\` escape only `\`, `$`, `` ` ``, `"` and the newline inside `"…"`, expands the escapes of `$'…'` and reads `$"…"` as `"…"`, so `<<END-NOTES` closes on `END-NOTES`, `<<"E\\F"` on `E\F` and `<<$'EOF'` on `EOF`; and the word with its quotes only dropped, the reading before that quote removal. A word that starts with a digit opens nothing (`$((1<<2))` stays arithmetic); each takes the CR glued to it in the same reading as the line that closes it (in the Linux reading both carry the marker and the comparison is exact, as bash does with `EOF\r`; in the `igncr` reading both lose it). The regex reads `<<END-DOC` as `END`, which never closes, so a body that only mentions a forced push under a hyphenated delimiter is denied: a cost kept on the safe side. **The base reading runs first and the others only add to it; time is a failure too.** The base reading (the first reading with the regex, every CR reading) always runs, with no budget. The extra readings — the first reading with the other readings of the delimiter, then the in-place, deferred, `EOF)` and ANSI-C readings, each with the regex and with every other reading of the delimiter that reads some `<<` otherwise — run after it in that fixed order and stop at the first denial; in the hook they also stop when an internal budget of 10 s from the start of the judgment runs out, well under the dispatcher's `--deadline=25`, so an overrun drops only extra readings and the verdict is never looser than the base reading's. A budget that fails runs every extra reading, as before it existed. In the plugin, which starts no process and has no deadline, the budget is the same and optional: a divergence between the runtimes that only happens when it runs out is accepted. Each question the hook asks `git` (`merge-base --is-ancestor HEAD @{u}`) runs once per (directory, arguments) in one judgment, however many readings ask it, and a memory that fails leaves the question to `git`; the search for the line that closes a heredoc jumps between the occurrences of its delimiter instead of reading the body line by line. Every reading that tightens is a reading of its own, added by the strictest verdict, and one that raises is discarded alone, in both runtimes: a heredoc that never closes swallows the rest of the command, as bash reads it, and the swallowed lines are judged apart as a command of their own (the worst case); a command holding `$'` also gets an ANSI-C reading, where `\'` does not close the quote; and a reading that does not tokenize (an unpaired quote, in a heredoc body or anywhere else) is read once more line by line, its quotes and `\` as plain characters, and only that tolerant reading's denials count, so a command that tokenizes in every reading keeps its verdict and one that does not can no longer let a `git push --force` before it through. No denial hangs on a single part: the reading that does not tokenize also counts the denials of the tokens read before the word it fails on (its prefix, apart from the tolerant reading); the swallowed lines are also read in place, the heredoc that never closes left in the text (backing up the reading apart); a reading starts the heredoc bodies at the first newline outside quotes, as bash does when a quote opened on the `<<` line runs past it (`cat <<END && it's`); and a reading closes a body on the delimiter followed by `)`, as bash 5.2 closes `$(cat <<EOF … EOF)`. Commands inside a double-quoted `"$(…)"` are still read as one word by every reading (a residual). A `cd` fails in bash, so the working directory stays the previous one and the guard does not change it (the next command is judged where it would run without the `cd`), when it carries that literal CR in any of its words (glued to the target, or as an argument of its own) or has more than one operand (`too many arguments`); a dangling `\` at the end of the command is dropped, so it cannot fail the reading and hide what precedes it; the plugin and the hook agree that a path leaves the checkout only when it is `..`, starts with `../` or is absolute elsewhere, so a name such as `..cache` is inside. The `FAST` pre-check also tests the command with every CR removed (the `igncr` reading), so `gi`+CR+`t push --force` reaches the full judgment in both runtimes; it, whose `az…repos` pattern crosses a line break in both and which reads the command field and never the event's JSON (so text that is not executed, as a `description`, cannot change the verdict), and the az guard protects against a mistake, not against deliberate evasion: the real block is the server's branch policy); and, in the integration flow,
`gh pr edit --base <release>` from every checkout and under every `promotion`, because the command does not say which head the
open PR has, and `gh pr create --base <release>` (or its alias `gh pr new`) and `az repos pr create --target-branch <release>`
(with or without `refs/heads/`, or abbreviated from `--ta` on) from any branch but the integration one. The base is read in every
form gh accepts (`--base x`, `--base=x`, `-B x`, `-Bx`, the end of a group such as `-dB x`, any of them also before the subcommand: `gh pr -B x create`), by more than one reading of the
options, and one reading that names the release is enough; `az repos pr update` has no target option. The rule for a new PR covers a hotfix cut from the primary too: under `shared.git.promotion: merge` (the
default) neither guard judges the head, and a hotfix opens its PR with `cq git pr create`, which no hook sees. Under
`promotion: selective` the head judged is the one the command
declares (`--head`/`-H`, `--source-branch`/`-s`, their `=` forms), whatever the checkout, else the checked-out branch: the
hook lets it through when every `git merge-base --all` of it (the local branch and its `origin` copy) with
`origin/<integration>`, and with the local integration branch where it exists, is in `origin/<release>` (git calls of 5 s,
only for such a PR; a head that does not resolve,
as a fork's `owner:branch` or a variable, and git that does not answer deny), while the OpenCode guard, which runs no git, keeps denying and points at `cq git pr create`
([branching.md](../git/branching.md) §The selective promotion). Under `selective` the hook also denies, because it judges the text before the command runs: the
integration branch as the head, declared from any checkout or checked out with none declared; a detached checkout with no declared
head, which names none; the integration branch as the upstream of a checked-out branch when no head is declared,
even when the local refs say the release already has it (they may be stale); a PR preceded in the same command by anything but a plain
`git push` (`-u`, `-q`, `-v`, `--progress`, `--force-with-lease`, `--no-verify`, a remote and one name; no `src:dst` refspec, prefix
or global option), `cd` included, or run in a loop, after a `GIT_*`, `GH_REPO` or `GH_HOST` assignment, or inside `"$(…)"`; and a command
holding, outside single quotes, a `$`, a backtick, a heredoc, a process substitution, a glob, a brace (`--{title,head}=develop`), or a CR or an unclosed
quote anywhere. Inside double quotes only the `$` and the backtick count. A long text goes in `--body-file <file>`. A `-R` that is
the value of another option (`--title -R --head develop`) hides neither the head nor the base.
**What this rule does not see**: under `merge`, the declared head of a PR opened from the integration branch or from a detached checkout; refs that are all stale, since it never fetches; a `cd` in an
earlier command to a directory the event does not carry; the repository named by `-R`/`--repo` or `--repository`, whose head is
judged by the local refs; a base that is a variable, is not declared or, in `gh pr edit`, hides in a brace expansion; a `git push` whose configuration (`remote.<x>.push`) or `pre-push` hook does more than send the branch;
what runs after or beside the PR in the same command; an alias, a script or `gh api` that opens the PR; a PR opened
clean whose branch receives integration commits later; and, in the OpenCode guard, a base hidden by a brace expansion or by a `-R` that is an option's value. The server's branch policy is the block for those. **A flow that cannot be read.** With an `integrationBranch` or
`releaseBranch` that is not text, or a `promotion` other than `merge` and `selective` (`null` and blank are the default),
both guards replace the rules above by one: they deny `gh pr create`, `gh pr new`, `az repos pr create` and
`gh pr edit --base` when the PR goes into a primary, from any head, naming the key. A primary is the branch
`origin/HEAD` points at (`main` and `master` when the clone does not say), except the declared `integrationBranch`,
and the declared `releaseBranch` (`main` when that is not a name), compared without `refs/heads/` on either side; a new PR naming no base goes into the default
branch and is denied too. A PR into any other branch, a commit and a push pass, and the denial lifts once the key is
corrected and `cq deploy --write` rewrites `rules.json`. **A padded name.** An `integrationBranch`, `releaseBranch`
or `promotion` with blanks around it is judged twice by the PR rules, as written and trimmed (as `cq` reads it), and one
refusal is enough: until the key is corrected, a PR only one of the two readings refuses is refused. The denial names the configuration file the deploy reads,
the legacy `.claude/quenching.json` while it exists. In the hook, a brace expansion among the words of a new PR is
also denied while the flow cannot be read. It **warns** on a raw `gh pr merge`, a raw `az repos pr update --status completed`
or `--auto-complete true`, a branch created outside
`shared.git.branchPattern`, `--amend`/`rebase` over a `HEAD` already in its upstream (one
`git merge-base` process, only when the text matches), a `git commit -m` subject matching none of
`shared.git.subjectPatterns`, and a loop left in the background (`nohup`, a final `&`, `while`/`until`
with `sleep` and no `timeout`). **The pool rule**: a raw `git worktree add` (also after `cd` or
`git -C`) whose destination is not a `<repo>-slot-N` slot (a sibling of the primary checkout or in its `.worktrees/`), and any
`--detach`/`-d`, are **denied** when `shared.git.worktreeGuard` is `true` and **warned** otherwise,
pointing at `/quenching-git branch` (the one exemption is the base worktree `<checkout>/.quenching/red`, where a regression test's RED proof is measured); the primary is read from `.git` and `commondir` without a
process, the slot rule is a copy of `common/slot_paths.slot_number` that a conformance test ties to it, and a
destination the text does not fix (`$`, a backtick) passes. **The wrapper reading**: every rule reads the command run by `env`, `sudo`, `nohup`, `time`, `command`, `timeout`, `nice`, `ionice`, `setsid` or `stdbuf` (the last four with the options they are known to take), called by name, by path (`/usr/bin/env`) or as `.exe`, as the command itself; a shell keyword and `exec` count only as written. Two by-path forms never loosen a verdict: a `cd` they run does not move the directory the next command is judged in, and a `timeout` called so does not lift the loop warning. The options of `env` are read too (`env -i`, `env -u X`, `env -C dir`, in the directory `-C` moves to), except by the background rule; the push and the branch deletion rules read `env -S` only when the command after it is written as separate unquoted words (`env -S git push -f`): written as one quoted word (`env -S "git push -f"`, `--split-string="…"`) it goes unread; the clean rule refuses an `env -S` naming that clean in either form. A program behind an option of `sudo` is read only by the push, the branch deletion and the clean rules. **The clean rule**: a `git clean` with `-f` twice and no `-n`, run in a primary checkout that holds slots in `.worktrees/`, is **denied**: it deletes them, locked or not. The same command run by `env`, `sudo`, `xargs`, `nice` and their like, called by name or by path (`/usr/bin/env`), or inside `sh -c`, `eval`, `pwsh -Command` and `cmd /c`, is read from the directory it moves to (`env -C`, `sudo -D`, a `cd` in the text), and denied in any repository when that directory or the text cannot be read (a variable, `xargs -I`, `env -S`, an unclosed quote, nesting past four). `--git-dir`, `--work-tree` and `GIT_DIR` are not followed (the branch-switch rule reads them, below). For the clean and pool rules the primary is recognised by the path as written or with its links followed, or by a `.git` file whose git directory has no `commondir` and is not under another one's `modules/` (`git init --separate-git-dir`; a submodule is not a primary), a `.worktrees/` that cannot be listed counts as holding slots. Known limit of the primary protection: where `.worktrees/` is a symlink out of the primary, a session in a slot can edit its neighbours' files there. **The secret rule**: `cp`, `ln`, `rsync`,
`install` or `mv` of a `.env*` file (not an `.example`, `.defaults`, `.sample`, `.template` or `.dist`) to a place
outside the current checkout is only **warned**, naming `shared.sharedPaths` and `worktreeSetup`; a
copy by variable, alias or script goes unseen. **The print rule**: a command that prints a `.env` or
`.env.<x>` file (the same models apart) is **denied**, on by default with no key: `cat`, `head`, `tail`, `less`,
`grep`, `rg`, `sed`, `awk`, `cut` and the other text readers, `Get-Content`/`type`, as an operand or a `<`, also
inside `sh -c`, `eval`, `pwsh` and `cmd /c`. What shows no value passes: `ls`, `stat`, `chmod`, `wc`, `source`,
`grep -q`/`-c`/`-l`, `cut -d= -f1`, `sed -i`, a write and output sent to a file. It reads the name, never the file.
A command the rule would refuse passes only when **all of it**, first character to last, is one of four closed shapes, a
known program with known options and literal operands: the **key listing** of one file, the refusal's `awk`
script word for word (the name that starts each declaration, no line of a quoted value or `-----BEGIN` block,
nothing unescaped inside single quotes); the
key listing of two files,
`diff <(cut -s -d= -f1 <path>) <(cut -s -d= -f1 <path>)`, each with `| sort` or `| sort -u` or not; `diff -q`/`--brief`
of two paths; and `rg` with plain flags and numeric options (`-j 4`) for a text in named places, none a `.env`.
Anything beside the shape, a quote in the middle of a word, a glob, a variable, a pipe, a second command or an
option that selects files (`--glob`, `--type`, `--exclude-from`), keeps the refusal. A search in a folder called
`.env/` has no shape, because that folder may hold a `.env`: the OpenCode guard alone refuses it. Widen
a shape only with an option that can neither select a file nor print one.
It does not see the reading tools, a credential file of another name, a recursive search or a glob such as `*env`,
a reader behind `xargs`, `find -exec` or a wrapper with options, a script, a variable, `git show`, or a Windows
path with backslashes; it does refuse a read whose output is only captured (`$(…)`) or piped on. Cost claim: every shell call × one regex (the
dispatcher's copy of the body's `FAST`, so the body is not even compiled) and, on a hit, a tokenize
inside the shared dispatcher process; zero tokens on no-match. It
reads the command text, so an alias or a variable goes unseen: a guard, not a boundary.

**The branch of the primary checkout.** Under `shared.git.worktreeGuard: true` only, `guard-shell`
**denies** a `git switch` or `git checkout` that moves the primary checkout (git directory equal to the
common one, `cd`, `git -C` and `env -C`/`--chdir` followed; a directory `env` is given or a `cd` goes to that the text does not fix, as a variable, a substitution or a glob, counts as the primary; so does a call given `--git-dir`, `--work-tree`, `GIT_DIR` or `GIT_WORK_TREE`, whatever directory it runs in) off what it has checked out, because every session working
there shares it, and points at `/quenching-git branch` (`cq git worktree acquire`). Free: the branch
already checked out, the one `origin/HEAD` names, `integrationBranch`, `releaseBranch` (`main` and
`master` when neither `origin/HEAD` nor `releaseBranch` says the default), every file restore and everything in a linked worktree or a
submodule. `-B`, `-C`
and `--force-create` over an existing local branch other than the free ones are denied, since they
switch to it and rewrite it; `--force` creates nothing. `git switch` takes no path, so every other target is denied, `-` included; `git checkout` is
denied only when the files name a commit (a local or remote branch, a tag, a sha that is no path, an
ancestor, `-`) or with `--detach`. A directory or ref the guard cannot read passes, refs in the
reftable format included, and so do `gh pr checkout`, `git bisect` and `git stash branch`.

**Creating and entering a branch.** Under the same key, the same primary checkout is also refused a
call that creates a branch and moves onto it: `checkout -b`/`--orphan`/`-t`/`--track`, `switch
-c`/`--create`/`--orphan`/`-t`/`--track`, and `-B`, `-C`, `--force-create` with a name no local
branch has. It applies only where the repository uses slots: a `<repo>-slot-N` worktree is registered
in `<git directory>/worktrees/*/gitdir`, read from the files; no slot, or a list that cannot be read,
passes. `git branch <name>` moves nothing and stays free, as do the free branches above. Two passes:
a name starting with `back-merge/` (the recipe `cq git back-merge` prints on a conflict), and a call
prefixed `QUENCHING_PRIMARY_BRANCH=1`, the person's request for a plain branch, which lifts this
refusal alone, never the switch to an existing branch. The prefix is written by the flow text
([isolation.md](../../../quenching/references/git/isolation.md)) and never by the refusal; anything
that writes a command can write it, and PowerShell has no such prefix form.

**A creation is refused only where the folder is read.** Unlike the switch to an existing branch,
which takes an unreadable folder for the primary checkout, a creation passes when the folder of the
call cannot be read: a `cd`, `git -C` or `env -C` to a variable, a substitution or a directory that
does not exist yet, or a `GIT_DIR`/`--git-dir` that cannot be read. It guards against accidents, not
intent, so `eval`, `xargs`, `find -exec`, `sudo -u`, `git symbolic-ref` and a folder hidden in a
variable pass. A slot deleted but not pruned still counts as registered.

**Where the switch runs.** A `cd` inside `( )` or `$( )` ends with them (where a parenthesis is
quoted on its own, or a `case` or an unbalanced one makes the grouping unsure, the leaked `cd` is
judged too). After a `cd` to a directory that does not exist, a switch joined by anything but `&&`
is also judged where the shell stayed. A `~user` is that user's home; the OpenCode guard finds it in
`/etc/passwd` and also judges the text with the name left as written, so it may refuse a switch the
hook lets pass. A constant text given to `sh -c` or `bash -c` is judged as a
command, from the directory of its segment, its denials only. The body of a here-document whose
group is piped to a shell is that shell's input. Known limits, both bodies: a script written and run
in the same call; a `"$( )"` or a backtick is read where the call starts, not after its `cd`; a
branch named by a substitution (`git checkout $(…)`); `eval`, `xargs`, `coproc`, `find -exec`,
`env -S`, a process substitution. A guard against accidents, not against a way around.

**Text bodies.** The search for substitutions inside double quotes skips the body of a closed
here-document with a quoted delimiter only where its reader is known not to run it: it is written to a
file (`cat > f`, `tee f`, at the top level, not piped on, with no process substitution, backtick,
group or `exec` in the call), or it is the text of a message (a `"$(cat <<'E' … )"` that is an
argument, after the subcommand, of `git commit`, `git tag`, `git notes`, `gh pr`, `gh issue` or
`gh release`). Everywhere else the body is judged: no list of readers that run it is kept. A call with
`$'`, a CR or more than 16 such bodies keeps them all judged. Limits: what a later command does with
the file or the message is not followed, so a script or hook written and run in the same call passes;
nor is a redefined `cat`, `git` or `gh`, or a shell set as the editor, so those calls pass too.
In OpenCode, a permission request that lists the `cat` of a message substitution as a resource of its
own would have it judged alone and refused; whether it does was not measured.

**`cd` with options.** A `cd` with `--`, `-P`, `-L` or `-e` is followed in a walk of its own that only
adds denials. One shape lifts a refusal: a command starting `cd [options] <target> && git …`, the
target an existing directory, its `cd` with one of those options or its target under
`$HOME`/`${HOME}`, has that switch judged in the folder the `cd` lands in, links resolved. `&&` keeps
a failed `cd` from moving anything; every other shape, a `;` included, keeps its refusal.

<a id="the-declarative-rules"></a>
**The declarative rules.** The rules the hook bodies judge by live in one generated file, never in
a body: `cq deploy` writes `rules.json` beside the dispatcher, in the payload's `assets/hooks/`
(`version`, `constants`, `edits`, `git`, `generated`). `constants` holds what the bodies used to carry — the
agents whose co-authorship is refused, their `noreply` domains, the opt-out variables, the `plan/`
branch pattern, the work branch pattern (`workBranch`, the semantic commit types included), the subject length limit, the spec-store branch and the release opt-out variable;
`git` holds the `shared.git` keys `subjectPatterns`, `branchPattern`, `protectBranches`,
`integrationBranch`, `releaseBranch`, `worktreeGuard`, `testRequired` and `promotion`, resolved from the repository's configuration (the legacy
`.claude/quenching.json` wins while it exists); `generated` is the surface `guard-edits` protects; `edits` carries what `guard-edits` refuses by
content — the `.specs/` directory and the configuration files that declare the backend, the skill
sources, the import-memory sources, `FORK_ALLOWED`, the `context: fork` and `haiku` expressions and
the generic leak patterns of `quenching/common/leak_patterns.py` with their sample paths and example marks, each
expression as `{source, flags}` in JavaScript's flag letters. `guard-edits.py` keeps the same values
as its own constants, so it judges without the file, and `test_deploy_hook_rules.py` holds the two
equal.
The Python bodies read it through `hooks/_rules.py` and the TypeScript plugin reads the same file, so
the two engines cannot diverge. Two consequences: a change to `shared.git` takes effect at the next
`cq deploy --write`, and `cq deploy --check` reports the divergence until then; without `rules.json`
(or with one that does not parse) a body fails open and prints `{}`, and the git hooks judge nothing.

The conformance corpus is `quenching/tests/fixtures/hooks/cases.json`: each case names a body, an
input event, the `rules.json` it runs under and the expected decision (`allow`, `warn` or `deny`,
with a fragment of the message). The Python tests run every case through the body's `decide`; the
TypeScript engine runs the same file. **Cost.** The reader loads the file at most once per process and
only when a decision needs a rule, so a call that matches nothing reads no file and starts no process;
`test_hook_rules_cost.py` asserts it.

**Known limits, kept.** None of these changes a verdict; each was weighed and left. The `awk` key listing still
prints a piece of a value of several lines that opens with no quote and no `-----BEGIN` (a `\` continuation,
`$'…'`, `$(…)`, a quote in its middle, bare braces), under a name it does not read (`A: '…'`), or read by a
loader that takes `\'` as an escape inside single quotes; the `cut` and `diff` key listings, which still pass,
print a piece of any such value. The print rule passes a file
named by a command substitution (``cat $(ls .env)``), `tee` writing a `.env` to `/dev/stderr`, `/dev/tty` or
`/dev/fd/2` with its output hidden, and a `.env` after a `#` that follows an escaped blank (`cat x\ #y .env`, read
as a comment). A search in a folder called `.env/` is refused by the OpenCode guard and passed by the hook. The two
edit guards split the lines of a patch differently on a lone CR, VT, FF, NEL or U+2028. On Windows, a trailing dot
or a stream suffix may spell a user configuration file that does not exist yet past the edit guards. Claude Code's
native worktree tools (`EnterWorktree`, a subagent with worktree isolation) are no shell call, so the worktree
guard does not see them.

**`guard-edits`.** `quenching-specs` declares a rung-2 `PreToolUse` hook on the editing tools
(`Edit|Write|MultiEdit|NotebookEdit` and Copilot's own names), running `assets/hooks/guard-edits.py`
(30-second timeout). It **blocks** a write to: a path on the generated surface, naming the source
and `cq deploy --write`; a path under `.specs/` when the repository has a configuration file that
names no other store than `git` (no `backend` key counts as git; with no file, `.specs/` may belong to another tool);
`context: fork` introduced in a `quenching/skills/**/*.md` source (the frontmatter of a whole
result, or a line of its own in a fragment) outside the `FORK_ALLOWED` constant; and a `haiku` model
introduced in the import-memory sources; and content that introduces a match of a generic leak
pattern (`quenching/common/leak_patterns.py`, the same set `cq security leak` scans). Under test and
fixture paths (`tests/`, `fixtures/`, `testdata/`) the path is no longer exempt: only a match marked as an
example is let through, by `fake`, `dummy`, `example` or `placeholder` in the value (the `EXAMPLE`
suffix of AWS's documentation keys included) or `leak-ok` on its line. The value ends at whitespace,
quotes and the punctuation `= , : ; ? & / @ ( ) [ ] { } < >`, so a mark on the variable name
(`FAKE_KEY=<key>`), on another CSV column or on a URL host glued to the key does not exempt it, and a
real secret pasted into a test is still refused; the marks are honoured only there. The cost is paid only by a write whose text
matches a pattern. The hook loads that module by path, never
importing the `cq` package, and the reason names the pattern label and never the matched text.
"Introduced" is more occurrences in the resulting text than
in the current one. The root judged is the **edited file's** (first ancestor carrying `.git`), so a
session in the primary checkout that edits a sibling slot is judged by that slot, and the reason
cites only the root-relative path.

The generated surface is not recomputed per call: `cq deploy` writes it as the `generated` key of
[`rules.json`](#the-declarative-rules) beside the hook body, from the tree it generates — the payload
and each generated or bridged skill folder as prefixes, every other generated file by exact path. A
hand-written skill, agent or rule, the seeds, the bootstrap files and the merged
`.claude/settings.json` are not listed; with no `rules.json` nothing on the surface is denied.
Every listed entry lives under a dot directory (`.agents/`, `.claude/`, `.github/`, `.opencode/`),
so the body reads `rules.json` only for a root-relative path whose first segment starts with a dot;
`test_deploy_hook_rules.py` holds the deploy to that and `test_hook_rules_cost.py` proves an edit
elsewhere opens no `rules.json`.

It declares **no `if`**: two of its checks depend on the session, not on the path — the denial of
an edit that escapes into the primary checkout and the ephemeral-write warning — and the leak,
`context: fork` and `haiku` checks judge content outside the generated surface, so a path filter
would hide them. Cost claim: every edit × one dispatcher process, the leak patterns and the edited
file; `rules.json` only for a dot-directory path; in a worktree, one marker file; for a path inside
a primary checkout and an event that carries a session id, one listing of `worktrees/` and one read
per locked slot; zero tokens on no-match. Like any hook, it is not a boundary: a
shell redirect writes the same file unseen.

**The primary-checkout guard.** `adopt-worktree` writes the primary checkout's path into
the file `quenching-primary` in the git dir of a linked worktree. When that marker exists, `guard-edits` denies an
Edit/Write whose resolved path is inside the primary and outside the session's worktree; without the
marker nothing changes. The same denial covers a **session that holds a slot** even when it started
in the primary and never left it: the lock of a slot (`quenching: <holder> · <session> · <host> ·
<date>`, written by `cq git worktree acquire`) names the session, and an edit inside the primary by
the session whose id (the hook payload's `session_id`; the `sessionID` of the call in the OpenCode
plugin, decided per session, never once per plugin instance) is in a lock of this host is denied
with the same reason. A session that holds no slot (the human's own, `/release`, the knowledge and
tighten skills, the no-worktree mode) edits the primary as before. A lock that names no session
(`-`, when the `cq` that took the slot received no session id) covers nothing. The reason cites no
absolute path. A deliberate write to the primary uses `git -C`, which the guard does not read.

**The ephemeral-write warning.** A `Write` outside the session's root, outside any repository and
outside a `scratchpad` directory is **warned, never blocked**, with a constant message citing
[ephemeral-writes.md](../agents/ephemeral-writes.md).

**`warn-hooks-inactive`.** A second `SessionStart` body of `quenching-specs`, same sources and timeout.
It reads `core.hooksPath` from the text of the common `.git/config` (no process) and, when the
repository ships `.agents/quenching/assets/githooks` and the key is absent, returns a constant
`additionalContext` with the activation command (`git config core.hooksPath
.agents/quenching/assets/githooks`); otherwise `{}`. It reads only the local config, so a key set
globally still warns. It forces nothing: the key is a per-machine choice.

**`warn-surface-version`.** A `SessionStart` body of `quenching-specs`, same sources, 30-second timeout.
A worktree cut before an upgrade keeps the old hooks, commands and `cq` until it is rebased, so the
body compares `.agents/quenching/VERSION` of the checkout with the same file of the remote base ref
(`origin/<shared.git.integrationBranch>`, else the `origin/HEAD` branch, else `origin/main`), read with
`git show` from the local object database: no `fetch`, each git process capped at 5 seconds. Different
versions → a constant `additionalContext` with both and `git merge <ref>` / `git rebase <ref>`; equal,
absent, unreadable, or a source repository whose `quenching/VERSION` equals the deployed one → `{}`.
`cq doctor` prints the same comparison in one `surface:` line and never changes its exit code for it.
It updates nothing: the worktree is the human's to rebase.

**`warn-deploy-health`.** A `SessionStart` body of `quenching-specs`, same sources, 30-second timeout.
It asks whether *this install* is whole and whether the user's machine can run `cq`, with no `cq`
process and no `fetch`. **Bootstrap:** `shutil.which("cq")` on the session's `PATH`; absent → the
bootstrap did not run, and the message says that the person runs
`.agents/quenching/bin/cq bootstrap --write` (`cq.cmd` on Windows) when that launcher exists, else it
carries the deploy command. **Deploy lockstep**, the file-level equivalent of
`cq deploy --check`: it reads `.agents/.quenching-deploy.json` and reports drift when the manifest
`version` differs from `.agents/quenching/VERSION`, a recorded file is missing, a recorded sha256
matches neither the raw bytes nor the bytes with CRLF folded to LF (the two the deploy accepts), or,
in the source repository (whose manifest records `source` instead of hashes), `quenching/VERSION`
differs from the deployed one. Up to five paths are named, with the command that fixes it
(`python3 quenching/assets/bin/cq deploy --target . --write` in the source repository,
`python3 <quenching checkout>/quenching/assets/bin/cq deploy --target . --write` in a target). A
repository with no manifest, a whole one or any failure → `{}`. It only warns: it never blocks the
session, refuses a commit or writes. It does not compare a target with the payload tree (not on
disk there); that stays `cq deploy --check`'s job. The shared corpus holds its cases for the Python
runner only (a case may patch `env`, notably `PATH`).

**`adopt-worktree`.** `quenching-specs` declares one **rung-4** `SessionStart` hook over the four
sources (`startup|resume|clear|compact`), running `assets/hooks/adopt-worktree.py` with a 300-second
timeout. Rung 4 because the condition is the session's own cwd — a linked worktree the harness cut —
which no tool matcher expresses, and it must run before the first tool call; nothing narrower sees
the event. The body runs `cq git worktree adopt` in the session's checkout: on the primary or a slot
the verb refuses and the body prints `{}`, so a session that was never isolated costs one Python
start and one `git rev-parse` (about 30 ms) and zero tokens. Inside a linked worktree it links the
declared `sharedPaths`, symlinks the declared `shared.regenerablePaths` directories the primary
holds, runs the declared `worktreeSetup` once per worktree (marker in the worktree's git dir) and
returns the context that says the session is already isolated, with a warning naming the path and
`/quenching-git branch` when the worktree is **outside the pool** — a linked worktree that is neither
a `<repo>-slot-N` slot nor under `<repo>.worktrees/` (`/tmp`, a harness scratchpad, OpenCode's data
directory); adoption still happens and nothing is blocked, and the warning reuses the payload's
`outsidePool`, so no new process starts. `cq git stale` marks the same worktrees `outside-pool`
without changing their eligibility. **The side effects are the
contract**: the VS Code agent host runs a `SessionStart` command for its effects and discards the
answer, and the runner and the orchestrator detect the worktree from git, so adoption never depends
on the message.

**`guard-test-scope`.** This repository's own body, `scripts/hooks/guard-test-scope.py`, declared in
`shared.dispatch.bodies` and never shipped: a rung-2 `PreToolUse` warn (never a block) on `pytest`
with no target, which no declared scope expresses; the `verify_repo.sh` runs are the shipped
`test-required`'s. It declares `if` `*pytest*` for `Bash` and `PowerShell`, which the dispatcher of
the shared handler applies. It reads the command
through the tokenizer of `quenching/assets/hooks/guard-shell.py`, so a quoted mention stays silent.
Cost claim: every shell call matching the rule × one regex and, on a hit, one tokenize inside the
dispatcher process; zero tokens on no-match; on any other call the body is not loaded.

**Before it, this repo wired no hook of its own.** It once wired the OKF checker itself, at rungs 2 and
3, via a `hooks.json` shipped under this plugin's own `hooks/` — a `PostToolUse` hook matched to `Write|Edit` and a
`stopScan: "dirty"`-gated `Stop` sweep, both invoking `cq knowledge hook` — for every repo that had
the plugin installed. The capability was discontinued outright (`descontinuar-hooks-do-plugin`
spec), not merely rescoped: nothing in this repo answers a hook event any more, and
`/quenching-components hook-new` is how a hook — a future one of this repo's own, or a target's —
gets minted, under the two ladders above.

**The three bundle-writing commands hold no rung, and rely on their own Self-check.**
`/quenching-knowledge add`, `/quenching-knowledge learn` and `/quenching-knowledge define` each
carried a rung-1 frontmatter block running `cq knowledge validate` on its own `Write`/`Edit`. All
three were removed on 2026-08-03 (`enxugar-create-e-eliminar-o-rung-hooks` spec) as redundant with
the wiring above — which was then discontinued along with it. **Nothing replaced them**: each
command's own *Self-check against the conformance core* step, run against
`quenching/references/knowledge-align/conformance.md`, is the whole of the
conformance check at the moment of the write, and it is a step the body executes rather than an
event anything answers. Restoring the rung would be a **mint, not a revert** — through
`/quenching-components hook-new`, under the two ladders above and behind the missing-handler guard
this standard requires, since `cq` may not be installed in the target being written into. Stated
here because the claim is otherwise re-derived from the removal's own rationale, which the
discontinuation invalidated: the plugin manual asserted the three blocks as live for two releases
after they were gone.

**The lesson the old wiring left behind, still worth keeping.** A target that once accepted an
older install offer could carry a frozen, dead copy of the checker alongside the live one — this
repo carried exactly that until 2026-08-06, a copy frozen at `4.4.5` against a shipped `4.13.0`,
still resolving its bundle root from a retired `docsDir` config key. The dead copy reported
`bundle root is not a directory` on every sweep, against a bundle the current checker passed
clean: a frozen duplicate does not merely go redundant, because the contract it was frozen against
can move underneath it, and it then reports **failures of its own staleness as findings about your
repo**. `/quenching-align knowledge` removes that class of debris on sight.

The full pricing doctrine lives once, in
`quenching/references/components-command-new/capabilities.md` §Hooks;
this standard is the repo-side projection of it. An unparseable `settings*.json` is
`sk-hook-unparseable` — every hook wired in it is dead.

## Git outside a flow asks

**`git push` and deleting a branch wait for a person** (the owner's authorization, 2026-12-23, spec 2872). A warning arrived after the command and changed nothing (measured in spec 2851), so these two are decided before it runs. The flows call git through `cq` (`git_external`, a subprocess), which no hook reads.

| Call | Answer names |
| --- | --- |
| `git push` that publishes; a dry run (`-n`, `--dry-run`) and a help call pass | `/quenching-git push` (`/quenching-git pr-create` to open a PR) |
| with `--force-with-lease` | `/quenching-git push` |
| with a version tag refspec, `--tags` or `--follow-tags` | `/quenching-git release` |
| `git push --delete`, `-d` or `origin :branch`; `git branch -d`, `-D`, `--delete` (grouped or abbreviated) | `/quenching-git cleanup` |

The denial names the flow to load and no `cq` call: a model that reads the call runs it and skips the rules the flow carries (measured in spec 2872). So a rule a flow states is also in its verb.

Both are also read inside `sh -c`, `pwsh -Command`, `cmd /c`, `eval`, `env`, `xargs`, `sudo`, `nice`, `stdbuf` and `timeout`, where a forced push is denied. The clean rule reads inside them too, within the limit stated in it; the other rules do not. A forced push and the other denials keep their answer, and `git commit -a` takes none.

**What the two read besides the plain call:** backticks as `$(…)`; literal text handed to a shell (`bash <<< '…'`, `bash <<EOF`, `echo`/`printf`/`cat <<EOF` piped into `sh`); `git update-ref -d refs/heads/…` as a branch deletion and `git send-pack` as a push. `find -exec`, `ssh`, `flock`, `gh api -X DELETE`, `git subtree push`, an unquoted heredoc's expansions and a script taken from a variable or a file are **not** covered: this guard prevents mistakes, not intent.

**`ask` only where a person can answer.** The hook asks when the input's `permission_mode` is `default` or `acceptEdits`, it carries no `agent_id` and `CLAUDE_CODE_ENTRYPOINT` is `cli`. Everything else is **denied**, with the same reason plus that a person can run the command in their own terminal: bypass, auto, don't-ask and plan modes, a subagent, a headless run, an SDK or IDE host, Copilot. No flag or variable lifts it, `QUENCHING_RELEASE=1` included. Measured on Claude Code 2.1.356: headless blocked an `ask` in every mode, and the interactive terminal prompted in default, acceptEdits, auto, don't-ask and bypass. The three last ones still deny, by the owner's rule, because other versions are reported to approve them in silence.

**OpenCode always denies.** The permission event carries no mode, and `--auto` approves every permission that is not denied.

`dispatch.py` forwards an `ask`: a `deny` of any body beats it, and it beats a notice. The deploy writes `guard-shell` no `if` (above), so a wrapped command reaches it. The verdicts are identical in `guard-shell.py` and in `judge.ts`; the shared corpus `quenching/tests/fixtures/hooks/cases.json` pins both.

No shipped flow types either command (`quenching/tests/test_surface_typed_git.py` walks the texts). `cq git push` refuses the base and the primary, as `/quenching-git push` does, unless the repository declares `shared.git.protectBranches: false` or the remote has no such branch yet; the flows publish only work, promotion, back-merge and revert branches with it, and the primary leaves by `cq git release push`. `cq git push --lease` takes only the checked-out branch, never the primary, the integration or the store branch, over the full sha the remote still holds. `cq git release push` takes only the clean primary with the entry, an annotated tag on HEAD, the versions in lockstep and a fast-forward, and pushes both `--atomic`. `cq git release push` also asks a person when the caller is an agent (`is_agent_run`): over MCP through `elicitation`, pushing only on an accept; declined, unaskable or from the CLI, nothing is pushed and the answer names the command for the person's terminal. Neither `autonomous` nor the flow's sheet answers it. The one exception is the repository's own `shared.git.agentRelease: true` on the remote's default branch ([versioning-release.md](../ci-cd/versioning-release.md)): the push then asks nobody. The lease push asks nothing on its own: its confirmation is the flow's decision sheet.

## OpenCode: the `quenching-guard` plugin

OpenCode does not run the hooks of `.claude/settings.json`, so `integrations/opencode-guard/`
applies the same rules in process through the V2 plugin API, and nothing in a target's hook wiring
changes. It judges by the `rules.json` the deploy writes beside the bodies (the same file the Python
bodies read), never by a copy of the values.

- **The shell rules run on `tool.hook("execute.before")`, over the raw command** (`guard-shell`, the
  pool and secret rules included, and `deny-claude-coauthor`): `input.command` as the model wrote it,
  in `input.workdir` or the session's directory, and a refusal is thrown with the rule's message. The
  hook sees the model's calls, a subagent's and those made through Code Mode (OpenCode 2.6.7, proved
  live on 2026-12-26). `shell.hook("create.before")` sees them too and also the command a person types
  with `!`, where a throw answers 500, so nothing is refused there. **Never judge a text rebuilt from
  the permission's `resources`**: they are one per command, without the `cd`, the pipe and the
  grouping, and joining them hid a guarded command behind any other (spec 3103). A shell permission
  that `execute.before` did not judge has each resource judged as a command of its own.
- **The path rules of `guard-edits`** (the generated surface, the primary checkout) deny through
  `permission.hook("evaluate")` (`effect: "deny"` with a `message`).
- **The content rules of `guard-edits` run on `tool.hook("execute.before")`**, the only hook that
  hands over an edit tool's `input`: a write under `.specs/` in a git store, `context: fork` or a
  `haiku` model introduced in the skill sources, and a leak pattern introduced (in tests and
  fixtures, only one marked as an example passes). The edit tools are matched with or without a namespace prefix, their arguments read as
  `guard-edits.py` reads them (`filePath`, `content`, `oldString`/`newString`, `edits`, the
  `*** Begin Patch` text in `patchText`), and a refusal throws with the Python body's reason. The
  values come from the `edits` section of `rules.json`. The backend configuration is read only for
  a path under `.specs/`; the edited file is read for a path under the skill sources, for a whole-file
  write whose new text matches a leak pattern, and for **every replacement** (`oldString`/`newString`,
  `edits`): a secret formed by the junction of the new text with its neighbours is invisible in the
  new text alone, and the plugin compares the file before and after as `guard-edits.py` does, so
  the two bodies agree (spec 2339; the limit spec 2332 had documented is gone). **Cost claim:**
  every replacement on a path inside a repository that ships the leak rule × one file read × the
  leak patterns over the result (the "before" scan runs only when the "after" one matches); measured
  on 2026-12-13 with a 138 kB file (2 000 lines), median 0.3–0.5 ms and max 2.2 ms per edit,
  against a model call that takes seconds (`cost.test.ts`, `edit-cost`). It trades the
  `shared.guidance.autopilot` cost caution for parity, by the owner's delegated decision. The
  ephemeral-write warning stays in the Python body only: it judges the session's directory, not
  the content.
- **The native `worktree_create` is refused on `tool.hook("execute.before")`**, because that tool has
  no permission step and the permission hook never sees it: the trigger carries `codemode`, so a
  direct call and `tools.opencode.worktree_create` reach it alike, and a throw fails the call with the
  slot flow's message. With `shared.git.worktreeGuard` it refuses; without, it only warns. The id is
  matched with or without a namespace prefix.
  Only the plugin refuses it. On OpenCode v2.4.4 (live proof of 2026-12-04, the server restarted
  after each change) neither `permission.worktree_create: "deny"`, nor `tools.worktree_create:
  false`, nor a `permissions[]` deny stopped a Code Mode call, so the deploy writes no permission
  key for it, and the first deploy after that change takes out the deny an earlier deploy recorded
  (a user's own value, never recorded, stays). Without the plugin nothing refuses the tool: the
  path is to detect and collect the worktree it cut, never to refuse. `cq git worktree slots`
  names a worktree under `<data>/opencode/worktree/` as `kind: "opencode"` with its `migrate` hint
  (commit on a branch there, detach, `cq git worktree acquire`), and `cq git stale` marks it
  `harness: "opencode"`, so the cleanup collects it once clean and merged. The slot flow
  never calls that tool: it cuts through `cq git worktree acquire`.
- **The shell hook** (`shell.hook("create.before")`) caps `timeout`. It sets no `GIT_CONFIG_*`: the
  shipped githooks run the open repository's launcher, so only a `core.hooksPath` the clone itself
  declared activates them.
- **Session surfaces**: no session permission rule is written — one is read after the agent's and the
  last match wins, so an `allow` for the work area would override a declared `edit: ask` or `deny`;
  the permission hook denies the primary checkout on each edit. `session.instructions.entry.put` carries the spec pointer, the deploy and
  test pendings, the wide-run warning and the held warnings; the `compaction` hook writes the pointer again.
- **A held warning is delivered in `quenching.warning`** (the notices of `guard-shell` and of the
  native `worktree_create` without `worktreeGuard`). The calls of one message add up, without repeats;
  the first call that passes in a later message removes the entry or replaces it with its own. The
  entry is written only when its value changes, so the same warning in calls in a row is announced
  once, and again after it was removed; a failed write is retried by the next call and never refuses
  one. A call with no message id only adds. Delivery was read from the OpenCode sources and is tested
  on a fake host, not seen in a real client.
- **The deploy installs the plugin.** With the `opencode` harness, `cq deploy` copies the package
  (`package.json`, `README.md`, `src/`; never `node_modules` or tests) into the target's
  `.opencode/plugins/quenching-guard/`, the folder OpenCode loads on its own, so the user's
  `opencode.json` gets no `plugins` entry; the copy is rewritten on every deploy, listed in the
  manifest (`--check` reports drift, `--remove` takes it out), and the deploy warns of the absence
  only when its own source carries no plugin, and then does not tell to run `cq deploy --write`. The
  package is read from the copy the payload carries for a target-local deploy, else from
  `integrations/opencode-guard/`. The wheel (`uvx --from …#subdirectory=quenching`) carries
  `package.json`, `README.md` and `src/` under `assets/opencode-guard/` by `force-include`, from
  outside its own folder, so only the direct wheel is supported: one built from the sdist fails.
  A source without the plugin never removes it in silence: with the `opencode` harness selected and
  the plugin in the target's manifest, the deploy and `--check` refuse `ct-deploy-guard-missing`
  (exit 2) and write nothing; dropping the harness or `--remove` still takes it out.
- **The plugin may be missing, and that is reported, never fixed.** With the `opencode` harness
  deployed, `cq doctor` reads the project and the global OpenCode configuration (`plugins` or
  `plugin`) and the plugin directories OpenCode loads (`.opencode/plugins/`,
  `$XDG_CONFIG_HOME/opencode/plugins/` — `~/.config/opencode/plugins/` by default — and
  `$OPENCODE_CONFIG_DIR/plugins/`). A configuration entry counts by the package it names, never by
  containing the name: a package name counts only as the exact quenching-guard, with or without
  `@<version>`; a path (absolute, `./`, `../`, `~` or `file://`, resolved from the declaring file's
  directory) counts only when it exists and is the directory whose `package.json` `name` is
  `quenching-guard`, or a `.ts`/`.js` file inside that package — a moved clone or a look-alike such
  as `opencode-guardrails` counts as nothing. In the plugin directories only what OpenCode loads counts (the
  "Discover" part of [opencode.ai/docs/plugins](https://opencode.ai/docs/plugins/)): a direct
  `.ts` or `.js` file named for the guard, or a guard package directory with a `package.json`
  carrying `name` and `exports`, or else a root `server` or `index` (`.ts`, `.tsx`, `.js`); a
  directory or a file that OpenCode would not load counts as nothing — an empty directory, a
  `quenching-guard.ts.disabled`, a package with only a `tui` part. It adds `opencodeGuard` to its
  payload with one line: where
  the plugin is configured or, absent, the guards an OpenCode session then refuses nothing of and
  whether the githooks still judge. The githooks count as active only when `core.hooksPath`,
  resolved from the working tree root, exists and holds at least one shipped hook (`commit-msg`,
  `pre-commit`, `pre-push`) as an executable file, so a wrapper directory whose hooks call the
  shipped ones counts (this repository's `scripts/githooks`) and a missing or empty path does not;
  `warn-hooks-inactive.py` and the plugin keep the cheaper criterion of the key being set. The
  activation command appears only when the key is absent, and the line never tells to overwrite a
  core.hooksPath already set, active or not — it names the path and the shipped directory that
  path's hooks must call. `cq deploy` adds a one-line warning in the same case. Nothing
  installs the plugin, and no per-session instruction carries the gap.
- **The cost rule holds here as in every hook**: no `cq` or `git` process and no large read on a path
  that matches no rule; a quiet command is let through before it is tokenized. The plugin's tests assert it.
- **One conformance corpus.** `quenching/tests/fixtures/hooks/cases.json` runs through the Python
  bodies (`test_hook_conformance.py`) and through the plugin's engine (`npm test` under vitest), so the
  two cannot diverge.
