"""Where the spec store lives (the repository's to declare) and where its credential comes
from (the person's to name).

The repository layer, `.agents/quenching.json`, may say WHICH organisation, project, repository
or database: `specs.store.azure.{organization, project}`, `specs.store.github.repository`,
`specs.store.postgres.{host, port, database, repository, endpoint, idleSeconds}`. It may never carry anything that
authenticates. The user layer, `~/.config/quenching/config.json`, may say WHERE the credential
comes from, `specs.credential.<azure|github|postgres>`, and never which store; a program that hosts the
portal answers for its Postgres login itself (`host_login`). The Postgres entry
also says which `host` it may be sent to, because the repository names the host: a clone could name
one of its own. Its source is `env`, a password in a variable, or `databricks`, a token of the Databricks
CLI for the declared `endpoint` (`databricks_login`).

The secret travels only in the environment of the one `az`/`gh`/`psql` subprocess that needs it. It is
not placed in argv, a refusal, a cache or a file; nothing here writes anywhere."""
from __future__ import annotations

import ipaddress
import json
import os
import re
from collections.abc import Callable, Mapping
from typing import NamedTuple

from quenching.common.config import _load_user_layer, config_name, find_repo_root, repository_document
from quenching.common.output import shell_line
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.pg_transport import Address

STORE_KEYS = {"azure": ("organization", "project"), "github": ("repository",),
              "postgres": ("host", "port", "database", "repository", "endpoint", "idleSeconds")}
SOURCES = ("login", "env")
# tool -> (variable that holds the token, variable that points at the CLI's own config directory)
TOOL_ENV = {"azure": ("AZURE_DEVOPS_EXT_PAT", "AZURE_CONFIG_DIR"),
            "github": ("GH_TOKEN", "GH_CONFIG_DIR")}
_SECRET_KEY = re.compile(r"token|pat|passw|secret|key|credential", re.IGNORECASE)
_ORG_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_REPO = re.compile(r"^[\w.-]+/[\w.-]+$")
_VAR = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
# One host: a comma would name several to libpq, and the password would go to each.
_HOST = re.compile(r"^(?:[A-Za-z0-9._:-]+|/[^,\x00-\x1f]*)$")
_ENV = "env:"
_URI = ("postgres://", "postgresql://")
PG_PORT = 5432
#: With the credential `databricks` an idle connection is closed after this, so the database can suspend.
LAKEBASE_IDLE_S = 60
LONGEST_IDLE_S = 86400      # a day, well inside what a thread can wait, on Windows too


def _refusal(code: str, message: str, **extra) -> dict:
    return {"code": code, "exit": 2, "message": message, **extra}


def _repository_specs(cwd: str) -> tuple[dict, str]:
    """The repository file's `specs` block, read raw, and that file's name: the merged envelope
    no longer knows which layer a key came from, and that is exactly what a secret check needs
    to know."""
    obj, info, _refusal = repository_document(cwd)
    block = obj.get("specs") if isinstance(obj, dict) else None
    return block if isinstance(block, dict) else {}, config_name(info["path"])


def _secret_paths(value, prefix: str):
    if isinstance(value, dict):
        for key, sub in value.items():
            path = f"{prefix}.{key}"
            if _SECRET_KEY.search(str(key)):
                yield path
            yield from _secret_paths(sub, path)


def declared_store(cwd: str) -> tuple[dict, dict]:
    """`({"azure": {organization, project}, "github": {repository}, "postgres": {…}}, refusal)`:
    only the tools the repository declares are present, and nothing declared is `({}, {})`. The
    `postgres` values are as written: `postgres_address` reads their `env:<NAME>`."""
    specs, name = _repository_specs(cwd)
    if "credential" in specs:
        return {}, _refusal(
            "sp-store-secret",
            f"{name} declares `specs.credential`; a credential source belongs to the "
            "user layer (~/.config/quenching/config.json), never to the repository. No spec "
            "was read or written", key="specs.credential")
    raw = specs.get("store")
    if raw is None:
        return {}, {}
    if not isinstance(raw, dict):
        return {}, _refusal("sp-store-invalid",
                            f"{name} `specs.store` must be an object. No spec was read "
                            "or written")
    for path in _secret_paths(raw, "specs.store"):
        return {}, _refusal(
            "sp-store-secret",
            f"{name} declares `{path}`, whose name says it carries a secret; the "
            "repository states only where the store is, and the credential is resolved from "
            "the user layer. No spec was read or written", key=path)
    out: dict = {}
    for tool, block in raw.items():
        if tool not in STORE_KEYS or not isinstance(block, dict):
            return {}, _refusal(
                "sp-store-unknown-key",
                f"{name} `specs.store.{tool}` is not recognised; the tools are "
                f"{', '.join(STORE_KEYS)}, each an object. No spec was read or written",
                key=f"specs.store.{tool}")
        for key in block:
            if key not in STORE_KEYS[tool]:
                return {}, _refusal(
                    "sp-store-unknown-key",
                    f"{name} `specs.store.{tool}.{key}` is not recognised; the keys "
                    f"are {', '.join(STORE_KEYS[tool])}. No spec was read or written",
                    key=f"specs.store.{tool}.{key}")
        if tool == "postgres":
            out[tool], refusal = _postgres_block(block, name)
            if refusal:
                return {}, refusal
            continue
        values = {}
        for key in STORE_KEYS[tool]:
            value = block.get(key)
            if not isinstance(value, str) or not value.strip():
                return {}, _refusal(
                    "sp-store-invalid",
                    f"{name} `specs.store.{tool}.{key}` must be a non-empty string. "
                    "No spec was read or written", key=f"specs.store.{tool}.{key}")
            values[key] = value.strip()
        if tool == "azure":
            org = values["organization"].rstrip("/")
            if _ORG_NAME.match(org):
                org = f"https://dev.azure.com/{org}"
            elif not re.match(r"^https://\S+$", org):
                return {}, _refusal(
                    "sp-store-invalid",
                    f"{name} `specs.store.azure.organization` must be an organisation "
                    "name or an https URL. No spec was read or written")
            values["organization"] = org
        elif not _REPO.match(values["repository"]):
            return {}, _refusal(
                "sp-store-invalid",
                f"{name} `specs.store.github.repository` must be `<owner>/<name>`. "
                "No spec was read or written")
        out[tool] = values
    return out, {}


def _postgres_block(block: dict, name: str) -> tuple[dict, dict]:
    """The shape of `specs.store.postgres`: `host`, `database` and `repository` are needed, `port`
    may be left out, `endpoint` is there for the credential `databricks` alone, `repository` is written,
    never a variable, and `idleSeconds` may be left out."""
    values: dict = {}
    for key in STORE_KEYS["postgres"]:
        if key in ("endpoint", "idleSeconds") and key not in block:
            continue
        if key == "idleSeconds":
            if type(block[key]) is not int or not 0 <= block[key] <= LONGEST_IDLE_S:
                return {}, _refusal(
                    "sp-store-invalid",
                    f"{name} `specs.store.postgres.{key}` must be a whole number of seconds from 0, which keeps the "
                    f"connection open, to {LONGEST_IDLE_S}. No spec was read or written",
                    key=f"specs.store.postgres.{key}")
            values[key] = block[key]
            continue
        value = block.get(key, PG_PORT if key == "port" else None)
        if key == "port" and type(value) is int:
            value = str(value)
        if not isinstance(value, str) or not value.strip():
            return {}, _refusal(
                "sp-store-invalid",
                f"{name} `specs.store.postgres.{key}` must be a non-empty string. No spec was read "
                "or written", key=f"specs.store.postgres.{key}")
        if "\0" in value:
            return {}, _refusal(
                "sp-store-invalid", f"{name} `specs.store.postgres.{key}` holds a NUL character. No spec was "
                "read or written", key=f"specs.store.postgres.{key}")
        values[key] = value.strip()
    if not _REPO.match(values["repository"]):
        return {}, _refusal(
            "sp-store-invalid",
            f"{name} `specs.store.postgres.repository` must be `<owner>/<name>`, written in the "
            "file. No spec was read or written", key="specs.store.postgres.repository")
    return values, {}


def _resolved(value: str, key: str) -> tuple[str, dict]:
    """`value`, or what the variable of `env:<NAME>` holds."""
    if not value.startswith(_ENV):
        return value, {}
    variable = value[len(_ENV):]
    if not _VAR.match(variable):
        return "", _refusal("sp-store-invalid", f"`{key}` is `env:` followed by no variable name. "
                            "No spec was read or written", key=key)
    found = os.environ.get(variable, "").strip()
    if not found:
        return "", _refusal("sp-store-env-missing", f"`{key}` is read from ${variable}, which is not "
                            "set. No spec was read or written", key=key, variable=variable)
    try:
        found.encode("utf-8")       # later an encoding error would quote a character of it
    except UnicodeEncodeError:
        return "", _refusal("sp-store-invalid", f"`{key}` is read from ${variable}, which does not hold "
                            "UTF-8 text. No spec was read or written", key=key, variable=variable)
    return found, {}


def is_this_machine(host: str) -> bool:
    """Whether a connection to `host` stays on this machine: a socket folder or a loopback address."""
    if host.startswith("/") or host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _named_host(host: str) -> str:
    """`host` as two spellings of one name compare: no case and no final dot. A socket folder is a
    path, and is compared as written. Nothing is resolved, so an address is not its name."""
    return host if host.startswith("/") else host.removesuffix(".").lower()


def _serves(host: str, hosts: list | None) -> bool:
    """Whether a credential written for `hosts` may be sent to `host`; one written for none serves this machine."""
    return is_this_machine(host) if hosts is None else _named_host(host) in {_named_host(h) for h, _ in hosts}


def _foreign_host(host: str, login: dict, declared: str) -> dict:
    """The refusal of a `host` the person did not write beside the credential, or {}. Without a
    `host` there the credential serves this machine alone. `declared` is the host as the repository
    wrote it: what its variable holds is never shown."""
    written = login["hosts"]
    if _serves(host, written):
        return {}
    password = login.get("password")
    shown = declared if declared.startswith(_ENV) else host.replace(password, "***") if password else host
    sent = "this password" if password else "a token of yours"
    served = "this machine alone" if written is None else \
        ", ".join(f"`{raw}`" for _, raw in written) or "no host"       # a name added from a refusal is the repository's
    command = shell_line(["cq", "config", "set", "--layer", "user", "specs.credential.postgres.host",
                          json.dumps([*(raw for _, raw in written or ()), shown])])
    return _refusal(
        "sp-credential-host",
        f"the repository names the host `{shown}`, and your Postgres credential serves {served}; "
        f"nothing was sent, and no spec was read or written. If you trust `{shown}` with {sent}, "
        f"run `{command}` yourself", host=shown, remedy=command)


def _written_hosts(entry: dict) -> tuple[list | None, dict]:
    """`([(host, as written)], refusal)` of the `host` of the credential; None when it has none."""
    value = entry.get("host")
    if value is None:
        return None, {}
    listed = [value] if isinstance(value, str) else value
    if not isinstance(listed, list) or not all(isinstance(h, str) and h.strip() for h in listed):
        return None, _refusal(
            "sp-credential-source", "user layer `specs.credential.postgres.host` must be a host name "
            "or a list of them. No spec was read or written")
    hosts = []
    for raw in listed:
        host, refusal = _resolved(raw.strip(), "specs.credential.postgres.host")
        if refusal:
            return None, refusal
        hosts.append((host, raw.strip()))
    return hosts, {}


def _is_connection_text(value: str) -> bool:
    """Whether libpq could read `value`, given as a name, as a whole connection of its own."""
    return "=" in value or value.lower().startswith(_URI)


def _postgres_login() -> tuple[dict, dict]:
    """`({source, user, userWritten, password, rootCert, hosts, profile}, refusal)` of
    `specs.credential.postgres` in the user layer. With `databricks` there is no password, `user` may be left
    out, and a host has to be written, this machine included."""
    layer = _load_user_layer()["namespaces"].get("specs")
    block = (layer or {}).get("credential") if isinstance(layer, dict) else None
    entry = block.get("postgres") if isinstance(block, dict) else None
    wanted = ('declare `{"specs": {"credential": {"postgres": {"source": "env", "user": "<role>", '
              '"env": "<VARIABLE_NAME>"}}}}` in ~/.config/quenching/config.json')

    def bad(why: str) -> tuple[dict, dict]:
        return {}, _refusal("sp-credential-source", f"{why}; {wanted}. No spec was read or written")

    if not isinstance(entry, dict):
        return bad("nothing says how to log in to the Postgres store")
    source = entry.get("source")
    if source not in ("env", "databricks"):
        return bad(f"user layer `specs.credential.postgres.source` is {source!r}; the password is read from "
                   "`env`, and `databricks` takes a token of the Databricks CLI")
    token = source == "databricks"
    variable, user, root_cert = entry.get("env"), entry.get("user"), entry.get("rootCert")
    if not token and (not isinstance(variable, str) or not _VAR.match(variable)):
        return bad("user layer `specs.credential.postgres.env` must name an environment variable")
    profile = entry.get("profile")
    if token and (not isinstance(profile, str) or not profile.strip()):
        return bad("user layer `specs.credential.postgres.profile` must name a profile of the Databricks CLI")
    if (not token or user is not None) and (not isinstance(user, str) or not user.strip()):
        return bad("user layer `specs.credential.postgres.user` must name a role")
    if root_cert is not None and (not isinstance(root_cert, str) or not root_cert.strip()):
        return bad("user layer `specs.credential.postgres.rootCert` must be the path of a certificate")
    written = user.strip() if user is not None else None
    if written is not None:
        user, refusal = _resolved(written, "specs.credential.postgres.user")
        if refusal:
            return {}, refusal
        if _is_connection_text(user):
            return bad("user layer `specs.credential.postgres.user` is a connection string, not a role")
    hosts, refusal = _written_hosts(entry)
    if refusal:
        return {}, refusal
    root_cert = _root_cert(root_cert) if root_cert else None
    if root_cert == "":
        return bad("user layer `specs.credential.postgres.rootCert` must be an absolute path, or one from `~`")
    if token:
        return {"source": source, "user": user, "userWritten": written, "password": None, "hosts": hosts or [],
                "rootCert": root_cert, "profile": profile.strip()}, {}
    password = os.environ.get(variable)
    if not password:
        return {}, _refusal(
            "sp-credential-env-missing",
            f"user layer `specs.credential.postgres` takes the password from ${variable}, which is "
            "not set. No spec was read or written", variable=variable)
    return {"source": source, "user": user, "userWritten": written, "password": password, "hosts": hosts,
            "rootCert": root_cert}, {}


# -- the login a host answers for -------------------------------------------------- #
#: Repository root -> the login of the program that serves it (`host_login`).
_HOST_LOGINS: dict[str, Callable[[], Mapping]] = {}
_ANSWERED = ("host", "password", "rootCert", "user")


def host_login(root: str, credential: Callable[[], Mapping]) -> None:
    """From now on the Postgres store of `root` logs in with what `credential()` answers at each new login, and
    the user layer is not read: `{user, password}`, with the `host` or hosts it may be sent to (this machine
    alone when it has none) and `rootCert` when the server's certificate is not of a public authority."""
    _HOST_LOGINS[find_repo_root(root)] = lambda: credential()      # a function can always be hashed


def _host_answer(credential: Callable[[], Mapping]) -> dict:
    """What `credential()` answers, checked. No message repeats any of it, nor what the function raised."""
    def bad(why: str) -> BackendRefusal:
        return BackendRefusal(_refusal("sp-credential-source", f"the `database` function of the host {why}. "
                                       "Nothing was read or written"))
    try:
        said = credential()
    except Exception as failed:  # noqa: BLE001 - the host's own code, whose words may hold the credential
        raise bad(f"raised {type(failed).__name__}") from None
    if not isinstance(said, Mapping) or not set(said) <= set(_ANSWERED):
        raise bad(f"must answer a mapping of {', '.join(_ANSWERED)}")
    for key in ("user", "password"):
        if not isinstance(said.get(key), str) or not said[key].strip() or "\0" in said[key]:
            raise bad(f"answered no `{key}`")
    if _is_connection_text(said["user"]):
        raise bad("answered a connection string as the `user`")
    root_cert, hosts = said.get("rootCert"), said.get("host")
    if root_cert is not None and (not isinstance(root_cert, str) or not root_cert.strip()):
        raise bad("must answer the path of a certificate as `rootCert`")
    hosts = [hosts] if isinstance(hosts, str) else hosts
    if hosts is not None and (not isinstance(hosts, (list, tuple)) or
                              not all(isinstance(h, str) and h.strip() for h in hosts)):
        raise bad("must answer a host name, or a list of them, as `host`")
    if root_cert is not None and not (root_cert := _root_cert(root_cert)):
        raise bad("must answer an absolute path, or one from `~`, as `rootCert`")
    return {"user": said["user"].strip(), "password": said["password"],
            "hosts": None if hosts is None else [(h.strip(), h.strip()) for h in hosts], "rootCert": root_cert}


def _root_cert(written: str) -> str:
    """The certificate file a login names; "" when it is relative, which libpq would read from the folder
    `cq` runs in, so a clone would say whom to trust."""
    path = os.path.expanduser(written.strip())
    return path if os.path.isabs(path) and "\0" not in path else ""


def _tls(host: str, root_cert: str | None) -> dict:
    """TLS with the certificate checked, unless the host is this machine; nothing turns the check off."""
    if root_cert:
        return {"sslmode": "verify-full", "sslrootcert": root_cert}
    return {"sslmode": "prefer"} if is_this_machine(host) else {"sslmode": "verify-full", "sslrootcert": "system"}


class _HostLogin(NamedTuple):
    """The login of a host to one database server. Two of the same function and server are the same one."""
    credential: Callable[[], Mapping]
    host: str
    declared: str       # the host as the repository wrote it

    def __call__(self) -> dict:
        """`{user, password, options}` of one login, which the credential has to serve."""
        login = _host_answer(self.credential)
        if not _serves(self.host, login["hosts"]):
            shown = self.declared if self.declared.startswith(_ENV) else self.host.replace(login["password"], "***")
            raise BackendRefusal(_refusal(
                "sp-credential-host", f"the repository names the host `{shown}`, which the `database` function of "
                "the host does not name in `host`; nothing was sent, and no spec was read or written", host=shown))
        return {"user": login["user"], "password": login["password"], "options": _tls(self.host, login["rootCert"])}


def _databricks(block: dict, login: dict, options: dict, name: str, cwd: str):
    """`(login, refusal)` of the credential `databricks` for the endpoint the repository declares. The
    endpoint goes to the CLI, so only the shape of a resource name passes."""
    from quenching.specs.databricks_login import ENDPOINT, DatabricksLogin   # only this source loads it
    key = "specs.store.postgres.endpoint"
    if "endpoint" not in block:
        return None, _refusal(
            "sp-store-invalid", f"your credential is `databricks`, and {config_name(name)} has no `{key}`, the "
            "`projects/<project>/branches/<branch>/endpoints/<endpoint>` a token is asked for. No spec was read "
            "or written", key=key)
    endpoint, refusal = _resolved(block["endpoint"], key)
    if refusal:
        return None, refusal
    if not ENDPOINT.fullmatch(endpoint):
        return None, _refusal(
            "sp-store-invalid", f"`{key}` is not `projects/<project>/branches/<branch>/endpoints/<endpoint>`. "
            "No spec was read or written", key=key)
    return DatabricksLogin(login["profile"], endpoint, block["endpoint"], login["user"], login["userWritten"],
                           tuple(options.items()), find_repo_root(cwd)), {}


def postgres_address(cwd: str) -> tuple[Address | None, str, dict]:
    """`(address, repository, refusal)` of the Postgres store the repository of `cwd` declares,
    logged in as the person's own layer says. Every connection starts here, and a host the credential
    does not serve is refused here, before any of them. TLS is required, with the certificate checked,
    unless the host is this machine, and nothing turns the check off."""
    declared, refusal = declared_store(cwd)
    if refusal:
        return None, "", refusal
    block = declared.get("postgres")
    if block is None:
        name = config_name(repository_document(cwd)[1]["path"])
        return None, "", _refusal(
            "sp-store-invalid", f"{name} names `postgres` as the spec store and has no "
            "`specs.store.postgres` (host, database, repository). No spec was read or written",
            key="specs.store.postgres")
    values = {}
    for key in ("host", "port", "database"):
        values[key], refusal = _resolved(block[key], f"specs.store.postgres.{key}")
        if refusal:
            return None, "", refusal
    host, port = values["host"], values["port"]
    if not _HOST.match(host):
        return None, "", _refusal("sp-store-invalid", "`specs.store.postgres.host` is not one host "
                                  "name, address or socket folder. No spec was read or written",
                                  key="specs.store.postgres.host")
    if not (port.isascii() and port.isdigit() and 0 < int(port) < 65536):
        return None, "", _refusal("sp-store-invalid", "`specs.store.postgres.port` is not a port. No "
                                  "spec was read or written", key="specs.store.postgres.port")
    if _is_connection_text(values["database"]):
        return None, "", _refusal("sp-store-invalid", "`specs.store.postgres.database` is a connection "
                                  "string, not a database name. No spec was read or written",
                                  key="specs.store.postgres.database")
    named = {key: block[key] for key in ("host", "port", "database") if block[key].startswith(_ENV)}
    idle = block.get("idleSeconds")
    answer = _HOST_LOGINS.get(find_repo_root(cwd)) if _HOST_LOGINS else None
    if answer is not None:
        return (Address(host, values["database"], "", int(port), named=named, within=find_repo_root(cwd),
                        login=_HostLogin(answer, host, block["host"]), idle=idle or 0), block["repository"], {})
    login, refusal = _postgres_login()
    if refusal:
        return None, "", refusal
    for key in ("port", "database"):        # the host is judged below, and shown masked
        if login["password"] and login["password"] in values[key] and block[key].startswith(_ENV):
            return None, "", _refusal(
                "sp-store-invalid", f"`specs.store.postgres.{key}` reads the variable that holds your "
                "password. No spec was read or written", key=f"specs.store.postgres.{key}")
    if refusal := _foreign_host(host, login, block["host"]):
        return None, "", refusal
    options = _tls(host, login["rootCert"])
    if (login["userWritten"] or "").startswith(_ENV):
        named["user"] = login["userWritten"]
    if login["source"] == "databricks":
        token, refusal = _databricks(block, login, options, name=repository_document(cwd)[1]["path"], cwd=cwd)
        if refusal:
            return None, "", refusal
        # `options` for who only shows the address; each login answers them again.
        return (Address(host, values["database"], "", int(port), options=options, named=named, login=token,
                        within=find_repo_root(cwd), idle=LAKEBASE_IDLE_S if idle is None else idle),
                block["repository"], {})
    return (Address(host, values["database"], login["user"], int(port), login["password"], options, named=named,
                    within=find_repo_root(cwd), idle=idle or 0),
            block["repository"], {})


def credential_env(tool: str) -> tuple[dict, dict]:
    """The environment variables to add for `tool` (`azure` | `github`), from the user layer
    alone, and the refusal. Nothing configured is `({}, {})`: the CLI keeps its own login."""
    layer = _load_user_layer()["namespaces"].get("specs")
    block = (layer or {}).get("credential") if isinstance(layer, dict) else None
    entry = block.get(tool) if isinstance(block, dict) else None
    if entry is None:
        return {}, {}
    token_var, config_var = TOOL_ENV[tool]
    if not isinstance(entry, dict) or entry.get("source") not in SOURCES:
        given = entry.get("source") if isinstance(entry, dict) else entry
        return {}, _refusal(
            "sp-credential-source",
            f"user layer `specs.credential.{tool}.source` is {given!r}; the sources are "
            f"{', '.join(SOURCES)}. A keyring is reached through the `{'az' if tool == 'azure' else 'gh'}` "
            "login, which stores the token there. No spec was read or written")
    env: dict = {}
    config_dir = entry.get("configDir")
    if isinstance(config_dir, str) and config_dir.strip():
        env[config_var] = os.path.expanduser(config_dir.strip())
    if entry["source"] == "env":
        name = entry.get("env")
        if not isinstance(name, str) or not _VAR.match(name):
            return {}, _refusal(
                "sp-credential-source",
                f"user layer `specs.credential.{tool}.env` must name an environment variable. "
                "No spec was read or written")
        token = os.environ.get(name)
        if not token:
            return {}, _refusal(
                "sp-credential-env-missing",
                f"user layer `specs.credential.{tool}` takes the token from ${name}, which is "
                "not set. No spec was read or written", variable=name)
        env[token_var] = token
    return env, {}


def subprocess_env(tool: str) -> dict | None:
    """The environment for one `az`/`gh` subprocess: `None` (inherit) when no credential is
    configured, else a copy of ours with the credential variables set. A bad configuration is a
    `BackendRefusal`, the boundary every other backend failure already crosses."""
    extra, err = credential_env(tool)
    if err:
        raise BackendRefusal(err)
    return {**os.environ, **extra} if extra else None
