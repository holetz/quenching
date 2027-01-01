"""Where the spec store lives (the repository's to declare) and where its credential comes
from (the person's to name).

The repository layer, `.agents/quenching.json`, may say WHICH organisation, project, repository
or database: `specs.store.azure.{organization, project}`, `specs.store.github.repository`,
`specs.store.postgres.{host, port, database, repository}`. It may never carry anything that
authenticates. The user layer, `~/.config/quenching/config.json`, may say WHERE the credential
comes from, `specs.credential.<azure|github|postgres>`, and never which store.

The secret travels only in the environment of the one `az`/`gh`/`psql` subprocess that needs it. It is
not placed in argv, a refusal, a cache or a file; nothing here writes anywhere."""
from __future__ import annotations

import ipaddress
import os
import re

from quenching.common.config import _load_user_layer, config_name, repository_document
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.pg_transport import Address

STORE_KEYS = {"azure": ("organization", "project"), "github": ("repository",),
              "postgres": ("host", "port", "database", "repository")}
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
PG_PORT = 5432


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
    may be left out, and `repository` is written, never a variable."""
    values: dict = {}
    for key in STORE_KEYS["postgres"]:
        value = block.get(key, PG_PORT if key == "port" else None)
        if key == "port" and type(value) is int:
            value = str(value)
        if not isinstance(value, str) or not value.strip():
            return {}, _refusal(
                "sp-store-invalid",
                f"{name} `specs.store.postgres.{key}` must be a non-empty string. No spec was read "
                "or written", key=f"specs.store.postgres.{key}")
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
    return found, {}


def is_this_machine(host: str) -> bool:
    """Whether a connection to `host` stays on this machine: a socket folder or a loopback address."""
    if host.startswith("/") or host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _postgres_login() -> tuple[dict, dict]:
    """`({user, password, rootCert}, refusal)` of `specs.credential.postgres` in the user layer."""
    layer = _load_user_layer()["namespaces"].get("specs")
    block = (layer or {}).get("credential") if isinstance(layer, dict) else None
    entry = block.get("postgres") if isinstance(block, dict) else None
    wanted = ('declare `{"specs": {"credential": {"postgres": {"source": "env", "user": "<role>", '
              '"env": "<VARIABLE_NAME>"}}}}` in ~/.config/quenching/config.json')

    def bad(why: str) -> tuple[dict, dict]:
        return {}, _refusal("sp-credential-source", f"{why}; {wanted}. No spec was read or written")

    if not isinstance(entry, dict):
        return bad("nothing says how to log in to the Postgres store")
    if entry.get("source") != "env":
        return bad(f"user layer `specs.credential.postgres.source` is {entry.get('source')!r}; the "
                   "password is read from `env`")
    variable, user, root_cert = entry.get("env"), entry.get("user"), entry.get("rootCert")
    if not isinstance(variable, str) or not _VAR.match(variable):
        return bad("user layer `specs.credential.postgres.env` must name an environment variable")
    if not isinstance(user, str) or not user.strip():
        return bad("user layer `specs.credential.postgres.user` must name a role")
    if root_cert is not None and (not isinstance(root_cert, str) or not root_cert.strip()):
        return bad("user layer `specs.credential.postgres.rootCert` must be the path of a certificate")
    user, refusal = _resolved(user.strip(), "specs.credential.postgres.user")
    if refusal:
        return {}, refusal
    password = os.environ.get(variable)
    if not password:
        return {}, _refusal(
            "sp-credential-env-missing",
            f"user layer `specs.credential.postgres` takes the password from ${variable}, which is "
            "not set. No spec was read or written", variable=variable)
    return {"user": user, "password": password,
            "rootCert": os.path.expanduser(root_cert.strip()) if root_cert else None}, {}


def postgres_address(cwd: str) -> tuple[Address | None, str, dict]:
    """`(address, repository, refusal)` of the Postgres store the repository of `cwd` declares,
    logged in as the person's own layer says. TLS is required, with the certificate checked,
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
    login, refusal = _postgres_login()
    if refusal:
        return None, "", refusal
    if login["rootCert"]:
        options = {"sslmode": "verify-full", "sslrootcert": login["rootCert"]}
    elif is_this_machine(host):
        options = {"sslmode": "prefer"}
    else:
        options = {"sslmode": "verify-full", "sslrootcert": "system"}
    return (Address(host, values["database"], login["user"], int(port), login["password"], options),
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
