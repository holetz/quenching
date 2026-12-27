---
type: standard
title: Reading past sessions
description: What quenching may read of a person's past sessions with an agent, who reads it, what may leave the conversation as a finding, and what the reading cannot see
resource: quenching/references/align/sessions.md
tags: [agents, sessions, privacy, findings, align]
timestamp: 2026-12-26
audience: both
authority: current
source: spec 3126 — align looks in past sessions for what keeps coming back and registers it as findings
maintainer: quenching
---

# Reading past sessions

<!-- rules -->

`/quenching-align` can look in what a person wrote in past sessions for what keeps coming back, and
register it as a finding. The steps are in
[align/sessions.md](/quenching/references/align/sessions.md). This standard says what holds for any code or
text that touches a conversation.

## The rules

- **Nobody's conversation is read without that person's OK**, given in the running conversation to a plan
  that shows the amount and the model it goes to. A run with nobody to answer does not read.
- **The main session never opens the extract.** One explorer reads it, and holds `Read` alone: a text in a
  conversation may try to give orders, and an agent with a shell or the network could obey.
- **What the explorer answers is data.** It goes whole to `cq components session check` before anything
  acts on it.
- **The check refuses, it never cleans.** The refusal names the rule, never the text.
- **The person reads each text before it is registered.** The store may be public.
- **No conversation text is kept.** The extract is in git's common directory, mode 0600, and is removed at
  the end of the run. A refused pattern keeps its rule and the session and time of its turns.
- **Tests use invented conversations.** No fixture, spec, finding, commit or pull request carries a real
  one, and a measure of real sessions reports numbers.

## What is read

The last 30 days of this repository, on Claude Code and OpenCode: each turn the person typed (at most
1,500 characters, with pasted blocks removed) and the last 400 characters of the answer before it.
Secrets that match a known pattern, e-mails and runs of nine digits or more are replaced by
`[redacted]` first. A run takes at most 30,000 tokens, oldest first; the rest waits. The mark moves only
after the person answered, so a run that dies reads the same turns again.

Left out, and counted: subagents, sessions started by another program or session, another repository's
sessions, the running session, and any session written in the last 10 minutes.

## What it reads that is not a person

**An `opencode run` started by a script is stored like a person's session, and is read as one.** OpenCode
keeps nothing that tells them apart. A prompt a script repeats may come back as a pattern: the person
declines it, once. A declined pattern is remembered on the machine for 90 days.

## What it cannot see

- **A Claude Code session whose folder was moved or removed.** The report cannot count what it did not
  find.
- **A paste with no mark** reads as typing.
- **What the check lets through**: a paraphrase that still identifies someone, the name of a customer or of
  a person the machine does not know, a quotation of fewer than six words, an encoded secret, a password
  made of letters alone.
- **In Claude Code the explorer's `Read` is not limited by path.** It could be led to read another local
  file. In OpenCode its map allows the extract alone
  ([agents.md](../automation/agents.md) §The scouts in OpenCode).

## What was not measured

These came from the code and from invented data; no real transcript was opened to confirm them.

- A prompt typed while Claude Code works is read from an `attachment` record of type `queued_command`.
  This shape was never seen in a real transcript here. If it differs, those prompts are not read, and
  nothing reports it.
- The `claude-vscode` entry point is accepted, and was not seen here.
- How OpenCode stores the first message of a scheduled job is unknown. Stored as a person's, it is read as
  one, like the script above.
- The tokens an explorer spends on a real reading, and the quality of the patterns it finds.
