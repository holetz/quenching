"""The one parser for git remote URLs: host, provider, cache key, GitHub `owner/name`, and the form
a message may show."""
from __future__ import annotations

import re
from urllib.parse import quote, unquote, urlsplit

_SLUG_RE = re.compile(r"/*([^/\s]+)/([^/\s]+?)(?:\.git)?/?")


# What stands before the host's `@`: the whole authority up to its last `@`, or, when a password
# carries a raw `/`, everything up to the next one (a numeric port is no password). And
# `user:password@host:`, the way ssh names the destination it was given in its own errors.
# Read by scanning, not by one pattern each: a pattern retried from every start is quadratic on a
# long run, and a length limit on it lets a longer credential through.
_SCHEME_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9+.-]{0,30})://")
_NAME_RE = re.compile(r"[^\s/@:\[]*")
_PORT_RE = re.compile(r"\d+(?:[/\s]|$)")
_AUTHORITY_END_RE = re.compile(r"[\s/]")
_PASSWORD_END_RE = re.compile(r"[\s@]")
_SSH_USER_RE = re.compile(r"(?<![^\s'\"(])([^\s/:@'\"(]+):")
_SSH_HOST_RE = re.compile(r"[\w.-]+:")
_SSH_SCHEMES = ("ssh", "git+ssh", "ssh+git")
# Only a text with one of these can hold a secret with no URL around it (`leak.secret_mask`).
_SECRET_HINT = re.compile(
    r"(?i)gh[pousr]_|github_pat_|akia|asia|sk-|k_live_|aiza|npm_|xox|glpat-|authorization|pat\b|token|password")


def _shown_login(userinfo: str) -> str:
    """The part of an SSH `user:password` a message keeps: the `git` every forge shares, or nothing."""
    return "git@" if re.split(r":|%3a", userinfo, maxsplit=1, flags=re.I)[0] == "git" else ""


def _next(pattern: re.Pattern[str], text: str):
    """The first match of the one-character `pattern` at or after a position, `len(text)` with none,
    for positions that only grow: the text between two of them is searched once."""
    found = -1

    def at(position: int) -> int:
        nonlocal found
        if found < position:
            match = pattern.search(text, position)
            found = match.start() if match else len(text)
        return found

    return at


def _url_logins(text: str):
    """The `(start, end)` a message leaves out of each `scheme://userinfo@`."""
    position, password_end = 0, _next(_PASSWORD_END_RE, text)
    while match := _SCHEME_RE.search(text, position):
        start = position = match.end()
        end = _AUTHORITY_END_RE.search(text, start)
        at = text.rfind("@", start, end.start() if end else len(text))
        if at < 0:
            colon = _NAME_RE.match(text, start).end()
            if not text.startswith(":", colon) or _PORT_RE.match(text, colon + 1):
                continue
            at = password_end(colon + 1)
            if not text.startswith("@", at):
                continue
        position = at + 1
        scheme, userinfo = match.group(1), text[start:at]
        if scheme.lower() not in _SSH_SCHEMES:
            yield start, position
        elif ":" in userinfo or "%3a" in userinfo.lower():
            kept = _shown_login(userinfo)       # `git@`: its `git` and the URL's own `@`
            yield (start + 3, at) if kept else (start, position)


def _ssh_logins(text: str):
    """The `(start, end)` a message leaves out of each `user:password@host:`."""
    position, segment_end = 0, _next(_AUTHORITY_END_RE, text)
    last_end, last_at = -1, -1
    while match := _SSH_USER_RE.search(text, position):
        start, colon, position = match.start(), match.end() - 1, match.end()
        end = segment_end(position)
        if end != last_end:             # the last `@` before a host is one per segment
            last_end, last_at = end, text.rfind("@", position, end)
            while last_at >= 0 and not _SSH_HOST_RE.match(text, last_at + 1):
                last_at = text.rfind("@", position, last_at)
        if last_at < colon + 2:
            continue
        position = last_at + 1
        kept = _shown_login(text[start:last_at])
        yield (start + 3, last_at) if kept else (start, position)


def _logins(text: str, hidden: bytearray) -> None:
    """Put a 1 in `hidden` at each position of `text` that holds a URL or SSH login."""
    for start, end in _url_logins(text):
        hidden[start:end] = b"\1" * (end - start)
    # ssh reads what the URLs left.
    left = [index for index in range(len(text)) if not hidden[index]]
    for start, end in _ssh_logins("".join(map(text.__getitem__, left))):
        for index in left[start:end]:
            hidden[index] = 1


_QUERY_TOKEN = re.compile(r"""([?&](?:access_token|private_token|auth_token|token)=)[^&#\s'"]+""")


def without_credentials(text: str) -> str:
    """`text`, a remote URL or a message that quotes one, with no embedded credential and no token a
    tool or a server echoed. Host, port and path stay. An SSH user with no password stays too: it is the login the command needs.

    For what is shown or written to a file only: a command, a comparison or the choice of a provider
    reads the real URL."""
    text = _QUERY_TOKEN.sub(r"\1***", text)
    # A login is read on the text as it came, where the mask has not taken its `@` yet, and on the
    # filled one. What either reading or the mask hides stays hidden.
    filled, masked = text, bytearray(len(text))
    if _SECRET_HINT.search(text):
        from quenching.common.leak import secret_mask    # deferred: most texts hold none
        filled, masked = secret_mask(text)
    login = bytearray(len(text))
    if "@" in text:
        _logins(text, login)
        if filled != text:
            other = bytearray(len(text))
            _logins(filled, other)
            login = bytearray(a | b for a, b in zip(login, other))
    if 1 not in login and 1 not in masked:
        return text
    out, masking = [], False
    for char, gone, secret in zip(text, login, masked):
        if gone:
            continue
        if not secret:
            out.append(char)
        elif not masking:
            out.append("***")
        masking = bool(secret)
    return "".join(out)


# The hosts that are GitHub itself. Any other name, `work.github.com` included, may be an SSH alias.
_GITHUB_HOSTS = ("github.com", "ssh.github.com", "www.github.com")
_SCHEME_NAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*")
_HOST_RE = re.compile(r"[\w.-]+")


def _host_and_path(remote: str) -> tuple[str, str]:
    """The host (lower-cased, no user or port) and the path of a remote, the host read in its authority
    alone, so that no `@` or name after it can pass for one. No host where git could read another one."""
    value = remote.strip()
    # git takes `@[host]` for the host wherever it stands, the path and an ssh URL's `%40%5B` included.
    if "@[" in unquote(value):
        return "", ""
    scheme, separator, rest = value.partition("://")
    if separator:
        authority = rest.split("/", 1)[0]
        path = rest[len(authority):]
        # HTTP ends the authority at `?` and `#`, ssh only at `/`; git decodes an ssh URL before it splits
        # it, and a `transport::` prefix runs a helper.
        if (not _SCHEME_NAME_RE.fullmatch(scheme) or re.search(r"[?#\\]", authority)
                or (scheme.lower() in _SSH_SCHEMES and "%" in authority)):
            return "", ""
        host, _, port = authority.rsplit("@", 1)[-1].partition(":")
        if port and not port.isdecimal():
            return "", ""
    else:
        authority = re.split(r"[:/]", value, maxsplit=1)[0]
        path = value[len(authority):].removeprefix(":")
        host = authority.rsplit("@", 1)[-1]
    if not _HOST_RE.fullmatch(host):
        return "", ""
    return host.lower(), path


def remote_host(remote: str) -> str:
    """Return the lower-cased host of an SSH/scp/HTTPS remote, without user or port, or "" where doubtful."""
    return _host_and_path(remote)[0]


def host_provider(host: str) -> str | None:
    """The provider a host names by itself: `github`, `azure-boards`, or None."""
    if host == "github.com" or host.endswith(".github.com"):
        return "github"
    if (host == "dev.azure.com" or host.endswith(".dev.azure.com")
            or host == "visualstudio.com" or host.endswith(".visualstudio.com")):
        return "azure-boards"
    return None


# Forges whose own host says the repository is on neither supported provider.
_OTHER_FORGES = ("gitlab.com", "bitbucket.org", "codeberg.org")
_AZURE_SSH_PATH_RE = re.compile(r"v3/([\w.-]+)/([^/]+)/([^/]+)")
_GITHUB_PATH_RE = re.compile(r"[\w.-]+/[\w.-]+")


def _alias_path(remote: str) -> str | None:
    """The path of an SSH remote whose host may be an alias of `~/.ssh/config`, or None."""
    value = remote.strip()
    if "://" in value:
        parsed = urlsplit(value)
        if parsed.scheme not in ("ssh", "git+ssh"):
            return None
        path = parsed.path
    else:
        left, separator, path = value.partition(":")
        # A slash before the colon is a local path, and a one-letter host a Windows drive.
        if not separator or "/" in left or "\\" in left or len(left) < 2:
            return None
    host = remote_host(value)
    if not host or host_provider(host) or host in _OTHER_FORGES:
        return None
    return path.strip("/")


def alias_provider(remote: str) -> str | None:
    """The provider whose path shape an unrecognized SSH host carries: `v3/<org>/<project>/<repo>`
    is Azure, `<owner>/<repo>` fits GitHub. A shape is not proof: it only bounds a declaration."""
    path = _alias_path(remote)
    if path is None:
        return None
    if _AZURE_SSH_PATH_RE.fullmatch(path):
        return "azure-boards"
    return "github" if _GITHUB_PATH_RE.fullmatch(path) else None


def other_forge(remote: str) -> bool:
    """Whether the host of `remote` is by its own name neither GitHub nor Azure DevOps. Any other
    unrecognized host may be an SSH alias or a GitHub Enterprise server."""
    return remote_host(remote) in _OTHER_FORGES


# An SSH or HTTP address: `scheme://host/`, or `[user@]host:path`. A path, a drive letter and the
# `helper::address` of a remote helper are none.
_NETWORK_RE = re.compile(r"(?i)(?:https?|ssh|git\+ssh|ssh\+git)://[^/\s]+/|(?:[^\s/@:\\]+@)?[\w.-]{2,}:(?!:|//)")
# The hosts whose own name says which forge they are, so whether they have a tracker cq reads.
_FORGE_HOSTS = (*_GITHUB_HOSTS, "dev.azure.com", "ssh.dev.azure.com", "gitlab.com", "bitbucket.org")


def is_network(remote: str) -> bool:
    """Whether `remote` is by its form an SSH or HTTP address."""
    return bool(_NETWORK_RE.match(remote.strip()))


def names_its_forge(remote: str) -> bool:
    """Whether the host of `remote` is a forge by its own name. Any other may be an SSH alias or a
    server that nobody can tell from here."""
    host = remote_host(remote)
    return host in _FORGE_HOSTS or host.endswith(".visualstudio.com")


def declared_provider(remote: str, declared: object) -> str | None:
    """`declared` when the host of `remote` may be an SSH alias and its path has that provider's
    shape. The alias is never resolved: `ssh -G` runs the `Match exec` of the person's config."""
    shape = alias_provider(remote) if declared else None
    return shape if shape == declared else None


def azure_target(remote: str) -> tuple[str, str, str] | None:
    """`(organization URL, project, repository)` an Azure remote names, in every URL form Azure
    hands out and behind an SSH alias, or None when `remote` is not Azure or names no repository."""
    value = remote.strip()
    host = remote_host(value)
    if host_provider(host) != "azure-boards" and alias_provider(value) != "azure-boards":
        return None
    path = urlsplit(value).path if "://" in value else value.partition(":")[2]
    parts = [unquote(part) for part in path.split("/") if part]
    if parts[:1] == ["v3"]:
        org, rest = (parts[1], parts[2:]) if len(parts) == 4 else ("", [])
    else:
        if host.endswith(".visualstudio.com"):
            user = value.split("://", 1)[-1].partition("@")[0]
            org = user if host == "vs-ssh.visualstudio.com" else host.split(".", 1)[0]
            if parts and parts[0].lower() == "defaultcollection":
                parts = parts[1:]
        else:
            org, parts = (parts[0], parts[1:]) if parts else ("", [])
        marker = next((i for i, part in enumerate(parts) if part in ("_git", "_ssh")), None)
        if marker is None:
            return None
        named = [part for part in parts[marker + 1:] if part not in ("_optimized", "_full")]
        # A repository named after its project is offered without the project segment.
        rest = (parts[:marker] or named) + named
    if not re.fullmatch(r"[\w.-]+", org) or len(rest) != 2:
        return None
    return f"https://dev.azure.com/{org}", rest[0], rest[1]


# What a name in a commit page address may hold. GitHub's is a list of what is allowed; an Azure project or
# repository takes spaces and letters of any script, so its list is of what neither takes.
_GITHUB_NAME_RE = re.compile(r"[A-Za-z0-9_.-]+")
_AZURE_ORG_RE = re.compile(r"[A-Za-z0-9_.-]+")
_AZURE_NOT_IN_NAME_RE = re.compile(r"""[\x00-\x1f\x7f@:/\\?#%*"'<>;|$,+={}\[\]]""")


def _login_could_spill(remote: str) -> bool:
    """Whether an `@` stands where the host or the path is read. A password with a raw `/` puts one there, and so
    does a remote of any other shape than `scheme://authority/path` or `[user@]host:path`."""
    value = remote.strip()
    if "://" in value:
        after = value.split("://", 1)[1]
        return "/" in after and "@" in after[after.index("/"):]
    left, separator, path = value.partition(":")
    return not separator or "/" in left or "@" in path


def commit_base(remote: str) -> str:
    """The `https` address a commit sha is appended to for its page, or "" where `remote` is not by its own host
    GitHub or Azure DevOps. It is rebuilt from the names alone, read in what `without_credentials` leaves, and
    where part of a login could be taken for a name there is none."""
    if _login_could_spill(remote):
        return ""
    shown = without_credentials(remote.strip())
    if is_github(shown):
        slug = github_slug(shown)
        names = slug.split("/")
        if len(names) != 2 or not all(_GITHUB_NAME_RE.fullmatch(n) and n not in (".", "..") for n in names):
            return ""
        return f"https://github.com/{slug}/commit/"
    target = azure_target(shown) if host_provider(remote_host(shown)) == "azure-boards" else None
    if not target:
        return ""
    org, project, repository = target
    if not _AZURE_ORG_RE.fullmatch(org.rsplit("/", 1)[-1]) or any(
            name in (".", "..") or _AZURE_NOT_IN_NAME_RE.search(name) for name in (project, repository)):
        return ""
    return f"{org}/{quote(project, safe='')}/_git/{quote(repository, safe='')}/commit/"


def azure_org(value: str) -> str:
    """The organization URL `value` names, as `azure_target` writes it: `dev.azure.com/<org>`,
    `<org>.visualstudio.com` and a bare name are one organization. Any other URL stays as given."""
    value = unquote(value.strip()).rstrip("/")
    authority, _, path = value.split("://", 1)[-1].partition("/")
    host = authority.rsplit("@", 1)[-1]
    if host.lower() == "dev.azure.com" and path:
        name = path.split("/", 1)[0]
    elif host.lower().endswith(".visualstudio.com"):
        name = host.split(".", 1)[0]
    elif value and re.fullmatch(r"[\w-]+", value):
        name = value
    else:
        return value
    return f"https://dev.azure.com/{name}"


def azure_undetected(remote: str) -> tuple[str, str, str] | None:
    """`azure_target` where `az --detect` does not recognize the host and would answer from the
    machine's default organization."""
    host = remote_host(remote)
    if host in ("dev.azure.com", "ssh.dev.azure.com") or host.endswith(".visualstudio.com"):
        return None
    return azure_target(remote)


def normalize_remote(remote: str) -> str:
    """Normalize SSH/scp and HTTPS remotes to one case-insensitive cache key."""
    value = remote.strip()
    if not value:
        return ""
    if "://" in value:
        parsed = urlsplit(value)
        host = parsed.hostname or ""
        path = parsed.path
    else:
        left, separator, path = value.partition(":")
        host = left.rsplit("@", 1)[-1] if separator else ""
    if not host or not path:
        return ""
    path = path.split("?", 1)[0].split("#", 1)[0].strip("/")
    if path.lower().endswith(".git"):
        path = path[:-4]
    return f"https://{host.lower()}/{path.lower()}"


def is_github(remote: str) -> bool:
    """Whether the host of `remote`, compared whole, is GitHub itself and needs no proof."""
    return remote_host(remote) in _GITHUB_HOSTS


def github_slug(remote: str) -> str:
    """Return `owner/name` for a github.com remote, or an empty string."""
    host, path = _host_and_path(remote)
    match = _SLUG_RE.fullmatch(path) if host in _GITHUB_HOSTS else None
    return f"{match.group(1)}/{match.group(2)}" if match else ""


def _repository(remote: str) -> str:
    """The one name of the repository `remote` addresses on a forge that names itself, else ""."""
    if not names_its_forge(remote):
        return ""
    if is_github(remote):       # one repository under `github.com`, `ssh.` and `www.`
        return github_slug(remote).casefold()
    return normalize_remote(remote)


def same_repository(one: str, other: str) -> bool:
    """Whether two addresses are one, or name one repository of a forge by its own name. On any other
    server nobody can tell whether the SSH and the HTTP path lead to the same place."""
    return one == other or bool(_repository(one)) and _repository(one) == _repository(other)
