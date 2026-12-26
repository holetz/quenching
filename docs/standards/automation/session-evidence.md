---
type: standard
title: Session evidence
description: How a session transcript is read as evidence for the command that drove it — where transcripts live, the two entry forms, the JSONL-first arm ladder with the arm declared in the output, and the rule that a counted claim comes from code, never from a model recalling its own run
resource: quenching/assets/bin/quenching/session/**, quenching/skills/quenching-components/references/command-retro.md
tags: [automation, transcript, evidence, session, retro]
timestamp: 2026-08-25
audience: both
authority: background
source: improve-command-from-session plan — the go/no-go this standard's gate restates was answered PASS at task 1.3, against a real /quenching-specs develop session (94120e96) that conducted /specs:isolate as a stage
maintainer: quenching
---

# Session evidence

<!-- rules -->

A command body is normally revised from taste alone — nobody reads back the session the command
actually drove. This standard is the contract for the one tool that does:
`quenching/assets/bin/quenching/session/` (driven by `/quenching-components command-retro`,
`quenching/skills/quenching-components/references/command-retro.md`) turns a session transcript into evidence about the
command that ran in it, so a finding can carry a count and a quoted turn instead of an impression.

## Where a transcript lives

One JSONL file per session, at `~/.claude/projects/<folder>/<session-id>.jsonl` — the same tree
`/quenching-knowledge import-memory` already drains `memory/` from. `resolve_transcript`
(`session/transcript.py`) takes an explicit path, a bare session id, or resolves the newest file for the
current `cwd` by the folder name below. The file is readable while its own session is still running; only the in-flight
turn — the one the human is already looking at — is missing.

### The folder name has one rule

- **`claude_project_name` (`common/paths.py`) is the only place that spells it.** Every character
  outside `[A-Za-z0-9]` becomes `-`, counted in UTF-16 units: `meu_app` is `meu-app`, `com espaço` is
  `com-espa-o`, an emoji is `--`. Up to 200 characters the name is whole; a longer one is cut at 200
  and gets `-` and a 32-bit hash of the path in base 36. Measured on Claude Code 2.1.347 on Linux.
- **The older spelling** (only `\`, `/`, `:` and `.` replaced) is read together with the current one
  (`claude_project_names`). When both folders exist, the session readers join the sessions of this
  repository from the two, the most recent wins, and an id present in both counts once, from its
  most recent copy (`own_sessions`). Each transcript is tested on its own: a proven folder proves
  nothing about the other.
- **The leak guard accuses both spellings** of the home directory, without the cut: the home is only
  the start of the name (`common/leak.py`).
- **No flow text spells the folder.** A flow that needs the project memory calls
  `cq components session memory`.

### The project memory is deleted only from a proven folder

`session memory` (`session/commands/memory.py`) looks at the `cwd`, up to the checkout's root, then
at the main checkout, and never above. The rule joins paths (`a_b`, `a-b` and `a/b` share one
folder), so the folder is proven only when at least one session in it recorded a directory of this
repository and none recorded another. Otherwise the verb exits 1 with `se-memory-unconfirmed`, and
nothing is deleted before a person confirms the path. Memory that another project left there with no
session to show it is not detected.

Between the two spellings of one directory, the verb answers with the folder that holds memories, the
proven one first. When both spellings of
the directory hold memories, `other` carries the second folder with its own proof and its own
`se-memory-unconfirmed`, and the flow treats it after the first.

## Which session is read when nobody names one

- **The automatic choice never leaves the current repository.** It looks at the `cwd`, climbs to the
  checkout's root and, for a worktree inside the main checkout, ends at that one
  (`repository_dirs`, `session/transcript.py`). Above it there is no transcript: the refusal says to
  pass the session id. Outside a repository only the exact directory counts.
- **The folder name does not prove the repository; the transcript's `cwd` does.** `a.b`, `a_b` and `a/b` share one
  folder, so a transcript counts only when the first `cwd` it records is of the current repository
  (`ran_here`, `session/transcript.py`): a subdirectory, a linked worktree and a symbolic link of it
  are. One that records no `cwd` is not confirmed and is never the default. A reader that lists the
  folder itself (`cost`, `cache`, `components status`) applies the same test.
- **The OpenCode and Copilot stores obey it downwards too:** a session of another repository nested
  under the `cwd` is never the default (`same_repository`, `session/worktrees.py`).
- **An explicit id or path reads any session**, of any project.
- **The list of live sessions is whole; the text is not.** `session live` without `--cwd` shows every
  live session, but the pending question of one outside the current repository (`same_repository`)
  comes as `null` with `questionOmitted: true` (`session/commands/live.py`). `--cwd` and the
  portal narrow the list to the folders of one repository's worktrees and apply the same test against
  the directory named, the `--cwd` or the portal's root (`read_live`, `session/live.py`). Any other
  repository found in those folders stays in the list with its question omitted: one nested there, a
  submodule, or one created where a registered worktree used to be. Only a `--cwd` outside any
  repository shows the text of every session under it.
- **What git's files do not confirm is another repository.** `.git` and `commondir` are read as
  bytes and decoded as the system spells paths, so a path that is not UTF-8 compares like any other;
  an unreadable or invalid one omits the question and never takes the list down
  (`session/worktrees.py`). A session file that recorded such a path with U+FFFD in place of the
  byte no longer names the directory, and is not matched back to it.
- **A flow always passes the id.** The MCP server does not inherit the harness's variable, so a flow
  that calls `session_digest`, `session_cost`, `session_context` or `session_list` about its own run passes
  `transcript=` with `$OPENCODE_SESSION_ID`, else `$CLAUDE_CODE_SESSION_ID`, read from the shell.
  With neither set it skips the read and says so: inside one repository the newest session may still
  be another conversation. `quenching/tests/test_session_id_in_flows.py` holds the flows to it.

## The two entry forms

A command is reached two ways, and each leaves a different mark, both read
(`session/parse.py` reads both; `Command.invocations`, `session/model.py:21`, keeps them distinct):

- **Typed**, a literal `/` invocation: a `<command-name>` block in a user turn
  (`COMMAND_NAME_RE`, `session/parse.py:74`).
- **Conducted**, a stage a conductor reached by name: a `tool_use` named `Skill`, carrying no
  `<command-name>` at all.

Detecting only the typed form makes every conducted stage invisible — the exact failure this
standard exists to prevent, since a conductor's own stages are ordinary, frequent work.

## A round of questions has two forms

A question round put to the human is one of two marks, and both are read:

- **Menu**: a `tool_use` named `AskUserQuestion`, used only when the human asks for a menu.
- **Decision sheet**: an assistant text turn that ends the turn — an opening reply-format line
  (`D1 A · D2 B …`) and one or more `### D<n> — <title>` headings — followed by the human's reply
  as the next turn. Each sheet is one round; an ambiguous reply is answered by a new sheet.

The sheet is recognised by its structure (`D<n>` and the `###` headings), never by label words:
the labels follow the declared language, so `(recommended)` and `(recomendada)` are the same
sheet. A count of rounds that reads only `AskUserQuestion` calls misses every sheet and makes a
session with several sheets look as if it never asked. The sheet has no `tool_use` of its own, so
the parser does not register it: the count is read from the assistant's text, an estimate stated as
such ([parse-honesty.md](../quality/parse-honesty.md)).

## What a command's run cost — and what that claim is worth

`attributionSkill` marks the command each turn belongs to, covering both entry forms — but it is
a **pointer, not a span**: set on entry, never reliably cleared on return. Measured across all 43
Skill-invoked stages in an 86-transcript corpus, attribution reverts to the conductor after the
stage returns exactly **once**; it never returns 36 times, and jumps to a third command 6 times.
Reporting every command's counts as exact off this pointer alone over-credits a conducted stage
with its conductor's own later work — concretely, `/specs:isolate` was once credited with 5
question rounds (then `AskUserQuestion` calls; today often decision sheets) that were `/quenching-specs develop`'s own composition questions (recorded in
`improve-command-from-session`'s old `## Discoveries`, session 94120e96).

<!-- rationale -->

There is no end marker in the transcript that would let a tool fix this by construction —
inventing one manufactures findings instead of reporting them. `close_attribution`
(`session/parse.py:107`) does the other thing: for every conducted invocation, it checks whether the
conductor reappears later in the attribution timeline. It does not → the stage is `closed: false`
and every count on it is an **upper bound** that may include the conductor's own turns
(`mayIncludeTurnsFrom` names it), reported as the `se-attribution-unclosed` anomaly. It does →
the stage's run is tightened to end just before the conductor resumes, which is the one claim the
transcript actually supports, and the stage is `closed: true`. This is
[parse-honesty.md](../quality/parse-honesty.md) applied to a pointer instead of a parser: name the
misread, never invent the consequence.

## The evidence ladder, and the declared arm

The transcript JSONL is the **primary** source; in-context reflection is the declared
**fallback** when a transcript cannot be reached (a sandbox, another harness). A report states
which arm produced it — never lets one silently stand in for the other. Compaction destroys
tool-call detail before it destroys anything else, so the countable half of a report — the whole
point of reading code instead of recalling a run — is unmeasurable from reflection alone; the
fallback exists so a run degrades and says so rather than refusing outright.

## The rule a counted claim must obey

**Every counted claim comes from code reading the transcript, never from a model recalling its
own session**, and is reported with its count and the quoted turn that evidences it
(`digest_command`, `session/evidence.py:46`). Two measured failures make this non-optional:

- Counting `Edit`/`Write` calls against a file as if they were `Read` calls reported 51 edits to
  one file as "redundant read x72" — confident, plausible, and entirely wrong. Reads and writes
  are counted separately (`cmd.reads` vs `cmd.touches`, `Command.__init__`, `session/model.py:18`).
- A human turn arriving as a `text` **block** inside a list `message.content`, rather than the
  bare content string, was silently unread — a session with several visible corrections digested
  to zero. `classify_user_turn` (`session/parse.py:81`) is applied to both content shapes.

Anything the digest did not count is offered as an observation in plain words, never dressed
as a figure.

## `cq` calls: the shell against the MCP server

<!-- rules -->

`session digest` counts, per command and for the whole session, the `cq` calls that ran through a
`Bash` (`cqShell`) and the calls made to a `quenching` MCP tool (`cqMcp`), read from the transcript by
`session/cqcalls.py` and never recalled. A shell call is reduced to its verb path, the one the
catalog coverage scan uses; a bare `cq specs` in prose is none.

- **Connected** is the one fact the transcript proves: the session made at least one MCP call to the
  server. `connected: false` says no MCP call was seen, never that the server was absent.
- `fellToShell` lists the verbs that have a tool and ran as `cq` anyway, only when connected;
  `cliByDesign` lists the rest (gate, CI, hooks, `checks/*.sh`, `scripts/` and the `EXCEPTIONS` of
  `mcp/coverage.py`), which stay on the CLI by decision and are no regression.
- `shellRatio` is `cqShell / (cqShell + cqMcp)`; the autopilot's final report prints it for the
  conductor's own session.
- A subagent's measure is the digest of its own transcript; the per-command counts carry the same
  upper-bound honesty as every other count of an unclosed stage.

## Skill use: which skill and flow a session invoked

<!-- rules -->

`session list` carries a `skills` tally, read from the transcript by `session/cqcalls.py`
(`record_skill_use`) and never recalled: every typed `/skill` and every `Skill` tool call (Claude
Code) or `skill` tool call (OpenCode) counts one use of the skill, and of its flow when the arguments
open with a word a flow is written as (`quenching-specs` with `execute 12` is one use of the skill and
one of `execute`). Each entry keeps its count and the last time it was seen.

- A route a spec retired counts for the route that replaced it (`RETIRED_ROUTES`), so the history
  survives a rename.
- The count is a lower bound: an agent that reads a skill by path invokes nothing by name. That is why
  `cq components status` reads it only as a signal — `sk-unused` also requires that no body cites the
  skill — and never as a verdict.
- `cq components status` totals the tally over the project's Claude Code transcripts and the OpenCode
  sessions that ran in it, and names how many sessions of each it read.

## Silence is a refusal, never a clean report

A non-empty transcript that yields zero commands exits **2**, distinguishing `se-empty-transcript`
(nothing to read) from `se-no-command-parsed` (read, nothing found) — `silence_refusal`
(`session/parse.py:278`). A session that proved nothing is never reported as a session with nothing to
improve.

## The graduation gate

Born `authority: background`: the rules above are a contract this repo has stated, not yet proven
across repeated independent use. It graduates to `current` on the same criterion
`improve-command-from-session`'s own `## Validation` states — a run must surface **at least one
counted finding no participant stated during the session**, checked against a real conducted
session and not merely a rereading of the same transcript. That criterion has been met **once**
(task 1.3, session 94120e96, its old `## Discoveries`); graduation is a separate, later judgment for
whether `/quenching-components command-retro` keeps clearing that bar in independent use, not an automatic consequence of
this one internal test.
