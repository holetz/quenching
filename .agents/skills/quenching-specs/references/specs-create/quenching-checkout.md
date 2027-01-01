# /quenching-specs create — a report about quenching, made in another repository

The request is about quenching itself, and this repository is a target: the spec goes to quenching's
store through the checkout this person declared, never to this repository's store. Never clone, search
the disk or improvise a path.

## 1. Find the checkout

```text
.agents/quenching/bin/cq config checkout
```

- Exit 0: `path` is `<checkout>`.
- `cq-config-checkout-undeclared`: ask once for the path of their quenching checkout, and record their
  answer with the refusal's `remedy` (`--layer local`, or `user` for every repository of theirs).
- Any other refusal: show its `message` and `remedy`, and stop. With nobody to ask, stop with
  `needs-human:`.

## 2. Draft, and let the person see it

Every command from here runs the `cq` of the checkout, from the checkout:
`cd "<checkout>" && python3 quenching/assets/bin/cq specs …` (`py` on Windows).

- `specs list --json` first: an open spec that already covers it is named, and nothing is created.
- Draft the title and `## Problem` in quenching's own terms. **What may leave this repository: only
  counts, and quenching's own codes and versions.** No name, path, text or copied fixture of it;
  invent any example.
- Show the title and the whole text, and wait for the person's yes. With nobody to ask, return them
  under `needs-human:` and write nothing.

## 3. Capture and publish

```bash
cd "<checkout>" && python3 quenching/assets/bin/cq specs new "<title>" --complexity medium --json <<'EOF'  # cli: flag
## Problem

<the text the person saw>
EOF
cd "<checkout>" && python3 quenching/assets/bin/cq specs push --json  # cli: flag
```

A refusal of the leak check is fixed in the text, shown again, and never bypassed. Report the spec id.
Building it, only when asked, follows the checkout's own rules in a worktree of it: tell the person to
open a session there with `/quenching-specs <id>`.

**Done when:** the spec is published in quenching's store and its id reported, or the run stopped with
its reason and wrote nothing there.
