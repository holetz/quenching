"""The journal of Azure Boards creations that have not finished yet.

A work item is born in two calls, the create and the PATCH that carries the document. Whatever
stops the program between them leaves an item no listing shows. One file per creation, written
before the create and removed once the item is complete, holds what is needed to finish it:
the document, the phase, the parent and a random token the item's first description repeats.

The directory sits under the user cache, outside the repository, but a file here is not
disposable the way a cache entry is: until the creation finishes it is the only copy of the
document. Files are readable by their owner alone."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone

from quenching.common.cache import cache_path
from quenching.common.io import write_text

TOKEN_RE = re.compile(r"\bqp-[0-9a-f]{12}\b")


def directory(org: str, project: str) -> str:
    import hashlib
    key = hashlib.sha256(f"{org}\n{project}".encode()).hexdigest()[:16]
    return cache_path("azure-create", key)


def placeholder(token: str) -> str:
    """The description an item is born with. Plain text: it has to survive an html field."""
    return (f"Quenching spec not finished yet. On the machine that created it, run: "
            f"cq specs new --resume {token}")


def token_of(description: str) -> str | None:
    """The token of an item still holding the placeholder, or None."""
    found = TOKEN_RE.search(description or "")
    return found.group(0) if found else None


def save(entry: dict) -> None:
    """Write the entry to its own path by atomic rename. Raises `OSError`."""
    os.makedirs(os.path.dirname(entry["path"]), mode=0o700, exist_ok=True)
    write_text(entry["path"], json.dumps({k: v for k, v in entry.items() if k != "path"},
                                         ensure_ascii=False))
    os.chmod(entry["path"], 0o600)


def start(org: str, project: str, *, phase: str, title: str, text: str,
          parent: int | None) -> dict:
    token = "qp-" + os.urandom(6).hex()
    entry = {"token": token, "id": None, "phase": phase, "title": title, "text": text,
             "parent": parent, "startedAt": datetime.now(timezone.utc).isoformat(),
             "path": os.path.join(directory(org, project), f"{token}.json")}
    save(entry)
    return entry


def finish(entry: dict) -> None:
    """Drop the entry. One that cannot be removed is harmless: resuming it finds the item
    complete and tries again."""
    try:
        os.unlink(entry["path"])
    except OSError:
        pass


def entries(org: str, project: str) -> list[dict]:
    """Every readable entry, oldest first."""
    folder = directory(org, project)
    try:
        names = sorted(n for n in os.listdir(folder) if TOKEN_RE.fullmatch(n[:-5] or "")
                       and n.endswith(".json"))
    except OSError:
        return []
    out = []
    for name in names:
        path = os.path.join(folder, name)
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("token") and "text" in data:
            out.append({**data, "path": path})
    return sorted(out, key=lambda e: str(e.get("startedAt")))


def find(org: str, project: str, ref: str) -> dict | None:
    """The entry whose token or work item id is `ref`."""
    return next((e for e in entries(org, project)
                 if ref == e["token"] or (e.get("id") and ref == str(e["id"]))), None)


def command(entry: dict) -> str:
    """The command that finishes this creation, by id when it is known."""
    return f"cq specs new --resume {entry.get('id') or entry['token']}"
