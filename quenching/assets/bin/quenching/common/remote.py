"""The one parser for git remote URLs: host, provider, cache key and GitHub `owner/name`."""
from __future__ import annotations

import re
from urllib.parse import unquote, urlsplit

_GITHUB_REMOTE_RE = re.compile(r"github\.com[:/]+([^/\s]+)/([^/\s]+?)(?:\.git)?/?$")


def remote_host(remote: str) -> str:
    """Return the lower-cased host of an SSH/scp/HTTPS remote, without user or port."""
    host = remote.strip().split("#", 1)[0]
    if "://" in host:
        host = host.split("://", 1)[1]
    host = host.rsplit("@", 1)[-1]
    return host.split("/", 1)[0].split(":", 1)[0].lower()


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


def declared_provider(remote: str, declared: object) -> str | None:
    """`declared` when the host of `remote` may be an SSH alias and its path has that provider's
    shape. The alias is never resolved: `ssh -G` runs the `Match exec` of the person's config."""
    shape = alias_provider(remote) if declared else None
    return shape if shape == declared else None


def azure_alias(remote: str) -> tuple[str, str, str] | None:
    """`(organization URL, project, repository)` of an Azure SSH remote behind an alias."""
    match = _AZURE_SSH_PATH_RE.fullmatch(_alias_path(remote) or "")
    if not match:
        return None
    org, project, repo = match.groups()
    return f"https://dev.azure.com/{org}", unquote(project), unquote(repo)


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


def github_slug(remote: str) -> str:
    """Return `owner/name` for a github.com remote, or an empty string."""
    match = _GITHUB_REMOTE_RE.search(remote) if remote else None
    return f"{match.group(1)}/{match.group(2)}" if match else ""
