"""The login of a Lakebase database: a token of the Databricks CLI, which the person is already logged in to.

`specs.store.postgres` then needs the `endpoint` the token is for, and the credential of the user layer is
`{"source": "databricks", "profile": …, "host": …}`. `store.postgres_address` refuses a host the person did
not write before it makes this login, so nothing here runs for one.

The token is kept in the memory of this process. No message repeats it, nor anything the CLI printed: each
refusal is raised outside the `except` that saw that text, so no traceback holds it either."""
from __future__ import annotations

import datetime
import json
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field

from quenching.common.output import shell_line
from quenching.common.tools import on_path
from quenching.specs.backends.base import BackendRefusal

CLI = "databricks"
CLI_TIMEOUT_S = 30
WAKE_S = 15
#: A token with less left than this is not used for a new login.
RENEW_BEFORE_S = 300
#: The `DATABRICKS_*` variables that reach the CLI: where it reads the profiles, and where it keeps the login.
CLI_VARIABLES = ("DATABRICKS_CONFIG_FILE", "DATABRICKS_AUTH_STORAGE")
#: A token lives one hour; nothing is trusted past it, whatever the answer says.
LONGEST_S = 3600
ENDPOINT = re.compile(r"projects/[A-Za-z0-9_][A-Za-z0-9_-]*/branches/[A-Za-z0-9_][A-Za-z0-9_-]*"
                      r"/endpoints/[A-Za-z0-9_][A-Za-z0-9_-]*")
_EXPIRED = ("auth login", "cannot configure default", "invalid_grant", "refresh token", "token is expired",
            "token has expired", "invalid token", "unauthenticated", "401", "no configuration profile",
            "has no profile")

#: `login -> (token, when it expires)` and `(login) -> the role of the identity`, of this process alone.
_TOKENS: dict[DatabricksLogin, tuple[str, float]] = {}
_USERS: dict[DatabricksLogin, str] = {}
_LOCK = threading.Lock()


def _refusal(code: str, message: str, **extra) -> BackendRefusal:
    return BackendRefusal({"code": code, "exit": 2, "message": f"{message}. Nothing was read or written", **extra})


@dataclass(frozen=True)
class DatabricksLogin:
    """One identity at one endpoint. `user` is the role the person declared, or None for their own."""
    profile: str
    endpoint: str = field(repr=False)
    declared: str               # the endpoint as the repository wrote it
    user: str | None
    user_written: str | None    # `env:<NAME>` or the role as written
    options: tuple              # libpq's TLS options, as pairs
    within: str | None = None   # the top of the repository, which supplies no program
    #: For how long `pg_transport` tries to connect again: a Lakebase database suspends when idle.
    wake_s = WAKE_S

    def said(self) -> dict:
        """What `database status` and `doctor` show of this login: nothing a variable holds."""
        return {"source": "databricks", "profile": self.profile, "endpoint": self.declared}

    # -- the login ---------------------------------------------------------------- #
    def __call__(self) -> dict:
        """`{user, password, options}` of one login."""
        with _LOCK:
            token, until = _TOKENS.get(self, ("", 0.0))
            if until - time.time() < RENEW_BEFORE_S:
                token = self._mint()
            user = self.user or _USERS.get(self) or self._own_name()
        return {"user": user, "password": token, "options": dict(self.options)}

    def _mint(self) -> str:
        answer = self._ask("postgres", "generate-database-credential", self.endpoint)
        token = answer.get("token")
        # Printable ASCII, as a token is: an error of encoding another would quote it.
        if not isinstance(token, str) or not token.strip() or not (token.isascii() and token.isprintable()):
            raise self._unreadable("generate-database-credential")
        _TOKENS[self] = token, _expiry(answer.get("expire_time"))
        return token

    def _own_name(self) -> str:
        name = self._ask("current-user", "me").get("userName")
        # libpq would read a name with `=` as a connection of its own.
        if not isinstance(name, str) or not name.strip() or "=" in name or "\0" in name or "://" in name:
            raise self._unreadable("current-user me")
        _USERS[self] = name.strip()
        return name.strip()

    def _ask(self, *argv: str) -> dict:
        """The JSON one command of the CLI answers. It runs with no shell, its input closed and in the
        person's home: a `databricks.yml` of a clone would name a workspace of its own."""
        program = on_path(CLI, (".exe", ".cmd"), within=self.within)
        if program is None:
            raise _refusal("sp-databricks-no-cli", "the credential `databricks` needs the Databricks CLI, and "
                           "there is no `databricks` in an absolute folder of PATH outside the repository; install it "
                           "(https://docs.databricks.com/dev-tools/cli/install) and log in with "
                           f"`{self._login_command()}`")
        # The profile the person named says the workspace and the identity: no variable changes them, nor
        # turns on a log that may hold the request and the answer.
        env = {k: v for k, v in os.environ.items()
               if not k.upper().startswith("DATABRICKS_")
               or (k.upper() if os.name == "nt" else k) in CLI_VARIABLES}
        done = failed = None
        try:
            done = subprocess.run([program, *argv, "-o", "json", f"--profile={self.profile}"],
                                  stdin=subprocess.DEVNULL, capture_output=True, env=env,
                                  cwd=os.path.expanduser("~"), timeout=CLI_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            failed = f"did not answer in {CLI_TIMEOUT_S} s"
        except OSError as cause:
            failed = f"did not start ({cause.strerror or type(cause).__name__})"
        if failed:
            raise _refusal("sp-databricks-failed", f"`databricks {' '.join(argv[:2])}` {failed}; run the "
                           "command again")
        if done.returncode:
            raise self._failure(argv, done)
        try:
            answer = json.loads(done.stdout)
        except ValueError:          # the error quotes the text it read
            answer = None
        if not isinstance(answer, dict):
            raise self._unreadable(" ".join(argv[:2]))
        return answer

    def _failure(self, argv: tuple, done: subprocess.CompletedProcess) -> BackendRefusal:
        said = done.stderr.decode("utf-8", "replace").lower()
        if any(words in said for words in _EXPIRED):
            command = self._login_command()
            return _refusal("sp-databricks-login", "the Databricks CLI has no valid login for the profile "
                            f"`{self.profile}`; run `{command}` yourself", remedy=command)
        named = "<endpoint>" if self.declared.startswith("env:") else self.declared
        check = shell_line([CLI, "postgres", "get-endpoint", named, f"--profile={self.profile}"])
        return _refusal("sp-databricks-failed", f"`databricks {' '.join(argv[:2])}` failed with exit "
                        f"{done.returncode}, and what it printed is left out. Check the endpoint, your access to "
                        f"the project and the network with `{check}`", remedy=check)

    def _login_command(self) -> str:
        return shell_line([CLI, "auth", "login", "--profile", self.profile])

    @staticmethod
    def _unreadable(command: str) -> BackendRefusal:
        return _refusal("sp-databricks-answer", f"`databricks {command}` answered something `cq` cannot read; "
                        "upgrade the Databricks CLI, or `cq`")

    # -- what the database says to it ----------------------------------------------- #
    def held(self) -> str | None:
        """The token of this process, for who has to leave it out of a message."""
        return _TOKENS.get(self, (None,))[0]

    def forget(self) -> None:
        """The next login asks again who the person is and for a token: they may have logged in anew."""
        _TOKENS.pop(self, None)
        _USERS.pop(self, None)

    def shown_user(self, user: str) -> str:
        if self.user_written and self.user_written.startswith("env:"):
            return f"<the role in {self.user_written}>"
        return user

    def role_missing(self, user: str) -> tuple[str, str]:
        """`(code, what to do)` when the database turns the token of `user` away."""
        self.forget()
        name = self.shown_user(user).replace("'", "''")
        sql = f"create extension if not exists databricks_auth; select databricks_create_role('{name}', 'USER');"
        return "sp-databricks-role", (
            f"Most often there is no Postgres role for the identity `{self.shown_user(user)}`: an owner of the "
            f"project runs `{sql}` (`SERVICE_PRINCIPAL` or `GROUP` in place of `USER` for one of those, whose "
            "role is declared in `specs.credential.postgres.user`). A token of another endpoint than the one of "
            "`host` is turned away the same way")

    def grant_command(self, user: str) -> str:
        return shell_line(["cq", "specs", "database", "prepare", "--grant", self.shown_user(user), "--write"])


def _expiry(value) -> float:
    """When a token expires, in seconds of this machine's clock; 0, which reuses it never, when the
    answer does not say. The wall clock goes on while a machine sleeps."""
    if not isinstance(value, str):
        return 0.0
    try:
        at = datetime.datetime.fromisoformat(re.sub(r"\.\d+", "", value).replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    if at.tzinfo is None:
        at = at.replace(tzinfo=datetime.timezone.utc)
    return min(at.timestamp(), time.time() + LONGEST_S)
