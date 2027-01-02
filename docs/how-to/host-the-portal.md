---
type: how-to
title: Host the portal for a team
description: Serve the project portal to people on a network from a program of your own — prove who is calling, log in to the Postgres store, open the writes you want by name and check what each person may do.
resource: quenching/assets/bin/quenching/portal/host.py
tags:
  - how-to
  - portal
  - postgres
  - security
timestamp: 2027-01-01
audience: human
authority: current
source: spec 3380 — the hosted portal over a Postgres store; spec 3366 — the request
maintainer: quenching
---

# Host the portal for a team

*Audience: whoever writes and runs the program that serves the portal · For yourself on your machine, `cq portal serve`
is enough*

You end with a portal that a team opens in the browser, where each person writes as themselves, and with no clone of the
repository on the server.

## Before you start

- The specs are in Postgres ([Keep the specs in Postgres](keep-specs-in-postgres.md)). Over the `quenching` branch the
  same program serves the portal to read, and refuses to start if it opens a write.
- `specs.people` lists the people, each with a role. Under a host, who is not there or has no role writes nothing.
- The server has Python 3.11 or later and `psql` 16 or later. It needs no git.
- **Have a person review the security of your program before people reach it.** The core trusts what you say of the
  caller.

## 1. Put the project on the server

Copy the `.agents/` folder of the repository, and nothing else. It holds the portal and says where the database is, with
no secret in it. Copy it again after an upgrade of quenching.

## 2. Give the program a login of its own

Create a role in Postgres for the program and prepare the database for it, from a clone:

```bash
.agents/quenching/bin/cq specs database prepare --grant portal_app --write
```

It reads and writes the rows and cannot change the shape. **It reaches every repository of that database**, whatever the
portal shows: give a database of its own to a repository that others must not reach.

## 3. Write the host

```python
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = "/srv/project"                                  # the folder that has .agents/
sys.path.insert(0, f"{ROOT}/.agents/quenching/assets/bin")
from quenching.portal import host

PEOPLE = {"ana@example.com": "ana", "bruno@example.com": "bruno"}      # login -> id in specs.people
OPEN = ("capture", "triage")


def caller(request):
    login = who_is_calling(request)                    # yours: see the next step
    person = PEOPLE.get(login)
    return host.Caller(login, person=person, writes=OPEN) if person else None


def database():
    return {"user": "portal_app", "password": os.environ["PORTAL_DB_PASSWORD"], "host": "db.example.com"}


portal = host.embed(ROOT, caller, database=database, writes=OPEN, origin="https://portal.example.com")


class Handler(host.StrictHeaders, BaseHTTPRequestHandler):
    def _answer(self):
        host.respond(self, self.command, portal.handle)

    do_GET = do_HEAD = do_POST = _answer


ThreadingHTTPServer(("127.0.0.1", 8080), Handler).serve_forever()
```

`database` is called at each new login, so it may answer a token that expires. Without `host` in its answer the password
goes to this machine alone.

Stand it behind a proxy that ends TLS. `origin` is the address the browser shows, and a write from any other page is
refused.

## 4. Prove who is calling

`caller` is asked on every request. Answer `None` for whoever may not enter. What you have to guarantee:

- **The identity comes from something the browser cannot write**: a signed session you check, or a header that your proxy
  sets. If it is a header, the proxy removes the one the browser sent, and nobody reaches the program but through the
  proxy.
- **Keep `host.StrictHeaders` first in the bases of `Handler`.** It refuses a header line that a bare LF or CR ends
  (`400 sp-portal-bad-header`): such a line hides the name that the proxy adds after it. Without it the
  program does not see a bare LF, so **with a write open every write is refused** (`403 sp-portal-unchecked-headers`)
  unless `host.respond` answers the request in such a handler. `class Handler(BaseHTTPRequestHandler,
  host.StrictHeaders)` is the wrong order, and the check never runs. A server of another kind, or one that calls
  `portal.handle` itself, reads and does not write. With no write open, refuse such lines in the proxy.
- **The login maps to one id of `specs.people`**, exactly. Do not pass on a name the person typed.
- **Each person gets only the names they should have** in `writes`. The role policy only takes away from them.

## 5. Choose what opens

| Name | What a person may then do |
| --- | --- |
| `capture` | create a story, a note, a question |
| `prioritize` | dates, milestones, objectives |
| `approve` | approve a spec: **agents may then build it** |
| `plan` | link specs to epics, milestones and projects; edit projects |
| `scope` | owner and team |
| `assign` | effort and contribution |
| `triage` | accept, ask about or abandon a request |
| `request` | send a request, and nothing else |

`request` is for the people who only ask for work. It takes any role in `specs.people`, so list them there with one:
who is not listed or has no role cannot ask. The requester is the `person` you return. The portal limits no one to a
number of requests, so limit that in front of it, and read what arrives as text from outside until somebody accepts it.

Accepting a request names the team it goes to, and `triage` is enough for that. It can also set its owner, which takes
`scope` too, and its milestone, which takes `plan` too. To change the team of an item already accepted takes `scope`.

Start with none (leave `writes` out), look at the portal, then open one at a time. There is no name for all.

If the project turns on the card of a tracker, a write can also move the card, with the `gh` or `az` login of the server.
Leave those logins out of the server, or know what they reach.

## 6. Check it

1. Open the portal as a person with a role. The top bar does not say "read-only", and "New story" is there.
2. Create one, and read it back from a clone: `cq specs list`. `cq specs activity --since 1d` shows the person you said,
   with `via: host`.
3. Open it as somebody who is not in `specs.people`: nothing offers a write.
4. Send a write with another `Origin`. The answer is `403`:

   ```bash
   curl -i -X POST https://portal.example.com/api/panels/tarefas/capture \
     -H 'Content-Type: application/json' -H 'Origin: https://elsewhere.example' -d '{}'
   ```

## When something is refused

| Refusal | What to do |
| --- | --- |
| `sp-portal-writes-store` at the start | the store is the branch: declare Postgres, or leave `writes` out |
| `sp-portal-origin` at the start | give `origin`, as `https://host` with no path |
| `sp-portal-bad-origin` | the page is served from another address than `origin` |
| `sp-portal-unchecked-headers` | answer with `host.respond`, and put `host.StrictHeaders` before `BaseHTTPRequestHandler` |
| `sp-portal-bad-header` | a header line cannot be read, or a bare LF or CR ends it: look at the proxy or the client |
| `sp-portal-no-caller` | `caller` answered `None` |
| `sp-portal-not-opened` | the write needs a name that is not in `embed(writes=…)` |
| `sp-portal-not-allowed` | the person does not have that name in `Caller.writes` |
| `sp-role-no-person`, `sp-role-forbidden` | give the person a role that takes the action, in `specs.people` |
| `sp-credential-host` | the `host` that `database` answers is not the one the project declares |

What the portal guarantees and what it leaves to you is in
[specs-portal](../standards/architecture/specs-portal.md) §A host that answers for other people.
