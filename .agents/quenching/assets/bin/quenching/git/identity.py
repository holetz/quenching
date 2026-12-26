"""`cq git identity` — judge the author and committer emails against the declared allowlist
(`shared.gitIdentity.allowedEmails`), and nothing else. The hooks `cq deploy` ships call it:
`--staged` from `pre-commit`, `--pre-push --remote <name>` from `pre-push` with git's ref lines on
stdin. Exit 0 clean or undeclared, 1 findings, 2 a malformed declaration (fail closed).

`cq git leak` — the leak scanner of `cq security leak` as those same hooks run it. It lives here
because the `security` package is optional in a target and this one is not. `shared.git.leakCheck`
decides: `warn` (the default) says what it found and exits 0, `block` exits 1. A check that cannot
run says so in one line and exits 0, so exit 1 always means "refuse"."""
from __future__ import annotations

import os
import subprocess
import sys

from quenching.common import identity, leak
from quenching.common.output import emit, refuse
from quenching.common.remote import without_credentials


def cmd_identity(args) -> int:
    root = os.getcwd()
    try:
        allow = identity.load_allowlist(root)
    except identity.AllowlistInvalid as invalid:
        return refuse(identity.refusal(invalid), args.json)
    mode = "pre-push" if args.pre_push else "staged"
    hook_input = sys.stdin.read() if args.pre_push else ""
    try:
        found = identity.findings(mode, root, allow, hook_input, args.remote)
    except subprocess.CalledProcessError as failed:
        return refuse({"code": "identity-git-failed",
                       "message": f"git failed while reading identities: "
                                  f"{without_credentials(failed.stderr or '').strip()}"}, args.json)
    payload = {"ok": not found, "mode": mode, "declared": allow is not None,
               "allowedEmails": allow or [], "findings": [f.as_dict() for f in found]}
    text = (f"identity gate ({mode}): no {identity.KEY} declared; nothing judged"
            if allow is None else identity.render("identity gate", mode, found))
    emit(args.json, payload, text)
    return 1 if found else 0


LEAKS_SHOWN = 20


def _one_line(failed: Exception) -> str:
    text = failed.stderr if isinstance(failed, subprocess.CalledProcessError) else str(failed)
    return " ".join(leak.shown_error(text or type(failed).__name__).split())[:300]


def cmd_leak(args) -> int:
    from quenching.common.governance import LEAK_KEY, leak_mode
    root = os.getcwd()
    mode = "pre-push" if args.pre_push else "staged"
    hook_input = sys.stdin.read() if args.pre_push else ""
    action, found, warnings, judged = "warn", [], [], True
    try:
        action, warnings = leak_mode(root)
        pats = leak.patterns(root, require_denylist=False)
        found = (leak.scan_push(root, hook_input, pats, args.remote) if args.pre_push
                 else leak.scan_staged(root, pats))
    except Exception as failed:     # the hook goes on: a check that broke never holds a commit
        judged = False
        warnings = [*warnings, f"leaks were not judged: {_one_line(failed)}"]
    refused = bool(found) and action == "block"
    lines = [f"leak check: warning: {text}" for text in warnings]
    if found:
        carrier = "push" if args.pre_push else "commit"
        lines.append(f"leak check: {'refused' if refused else 'warning'}: {len(found)} possible "
                     f"leak(s) in this {carrier}"
                     + ("" if refused else f"; it goes on, because {LEAK_KEY} is not `block`"))
        lines += [f"  {finding.render()}" for finding in found[:LEAKS_SHOWN]]
        if len(found) > LEAKS_SHOWN:
            lines.append(f"  … and {len(found) - LEAKS_SHOWN} more")
        lines.append("leak check: remove the content"
                     + (" from the commit that carries it" if args.pre_push else "")
                     + "; revoke a real credential, never only delete it")
    if args.json:
        emit(True, {"ok": not refused, "mode": mode, "leakCheck": action, "judged": judged,
                    "warnings": warnings, "findings": [f.as_dict() for f in found]}, "")
    elif lines:
        print("\n".join(lines), file=sys.stderr)
    return 1 if refused else 0
