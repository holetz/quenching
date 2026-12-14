"""PreToolUse(Bash|PowerShell) guard for the git flow rules a shell call can break.

Denies:

* `git push --force`/`-f` without `--force-with-lease`;
* `gh pr merge --admin`, and `az repos pr update|create --bypass-policy true`;
* in the integration flow (`shared.git.integrationBranch` declared), `gh pr create --base <release>`
  and `az repos pr create --target-branch <release>` from any branch but the integration one.

Warns on:

* a raw `gh pr merge`, and a raw `az repos pr update --status completed` or `--auto-complete true`;
* `git worktree add` to a place that is not a `<repo>-slot-N` slot of the repository, or with
  `--detach`: denied instead when `shared.git.worktreeGuard` is true;
* `cp`, `ln`, `rsync`, `install` or `mv` of a `.env*` file (not an `.example` template) to a
  place outside the checkout;
* a branch created outside `shared.git.branchPattern` (opt-in);
* `git commit --amend` or `git rebase` when `HEAD` is already in its upstream (the one process this
  body starts, only when the text matches);
* a `git commit -m` subject matching none of `shared.git.subjectPatterns`;
* a loop left in the background: `nohup`, a final `&`, or `while`/`until` with `sleep` and no
  `timeout`.

The command is tokenized after a quote-aware pass drops comments and heredoc bodies, so text that
only mentions a flag (an echo, a quoted message) stays silent. The checked-out branch is read from
`HEAD` without a process, in the event's `cwd` as moved by a preceding `cd` or `git -C`. It is not
a security boundary: it reads the command text, so an alias or a variable goes unseen. A command
that does not tokenize is read once more line by line, its unpaired quotes as plain characters, and
only that reading's denials count. Fails open: an unreadable configuration or any crash prints `{}`.

Runs under `python3 -I` and imports nothing of `cq`.
"""
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys

FAST = re.compile(r"git|gh|az[\s\S]*repos|nohup|sleep|&|\.env")
CONTINUATION = re.compile(r"\\\r?\n")  # a `\`+newline joined by the verdict and by FAST, `\r\n` included
CR_MARK = "\x01"  # stands for the CR that `\` escapes in the split reading: not whitespace
RED = os.path.join(".quenching", "red")
SECRET_PROGRAMS = ("cp", "ln", "rsync", "install", "mv")
SECRET = re.compile(r"^\.env(\..+)?$")
SECRET_TEMPLATES = (".example", ".sample", ".template", ".dist")
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
HEREDOC = re.compile(r"<<-?[ \t]*(\\?)(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\2")  # the fallback of heredoc_at
METACHARACTERS = " \t\n;&|<>()"  # what ends bash's here-document delimiter word
PREFIXES = ("then", "do", "else", "elif", "if", "!", "{", "time", "sudo", "env", "nohup",
            "command", "exec", "while", "until")
SEPARATORS = ";&|()\n"
# git's global options that take their value as the next word; every other `-x`/`--x` is a flag.
GLOBAL_VALUE_OPTIONS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix",
                        "--config-env")


# --- reading the command -------------------------------------------------------------------------

def heredoc_at(command: str, index: int) -> tuple[int, str] | None:
    """`(end, delimiter)` of the here-document opened by the `<<` at `index`, else None. The
    delimiter is bash's word: up to the next unquoted metacharacter, quotes and `\\` removed, the
    CR marker glued to it included (`<<EOF\\r` closes on `EOF\\r` in the Linux reading). A word that
    starts with a digit opens nothing, so `$((1<<2))` stays arithmetic."""
    if not command.startswith("<<", index) or command[index - 1:index] == "<" \
            or command.startswith("<", index + 2):
        return None
    position = index + 3 if command.startswith("-", index + 2) else index + 2
    while position < len(command) and command[position] in " \t":
        position += 1
    start, word = position, []
    while position < len(command) and command[position] not in METACHARACTERS:
        char = command[position]
        if char == "\\":
            if command.startswith("\n", position + 1):
                position += 2
                continue
            word.append(command[position + 1:position + 2])
            position += 2
        elif char in "'\"":
            close = command.find(char, position + 1)
            if close < 0:
                return None
            word.append(command[position + 1:close])
            position = close + 1
        else:
            word.append(char)
            position += 1
    if position == start or command[start].isdigit():
        return None
    return position, "".join(word)


def legacy_heredoc_at(command: str, index: int) -> tuple[int, str] | None:
    """The opener as read before bash's word: the fallback when `heredoc_at` raises."""
    found = HEREDOC.match(command, index)
    if not found or command[index - 1:index] == "<":
        return None
    end = found.end()
    while command.startswith(CR_MARK, end):
        end += 1
    return end, found.group(3) + command[found.end():end]


def opener(command: str, index: int) -> tuple[int, str] | None:
    try:
        found = heredoc_at(command, index)
        if found is None or (isinstance(found, tuple) and len(found) == 2
                             and isinstance(found[0], int) and isinstance(found[1], str)):
            return found
    except Exception:  # the new reading of the delimiter failing discards it alone
        pass
    return legacy_heredoc_at(command, index)  # as does one that returns anything but its pair


def ansi_quote(command: str, index: int) -> tuple[int, str] | None:
    """`(end, word)` of the ANSI-C quote `$'...'` at `index`, else None when it never closes: `\\`
    escapes the next character, so `$'it\\'s'` is the word `it's`."""
    end, word = index + 2, []
    while end < len(command) and command[end] != "'":
        if command[end] == "\\" and end + 1 < len(command):
            following = command[end + 1]
            word.append(following if following in "'\\\"" else command[end:end + 2])
            end += 2
        else:
            word.append(command[end])
            end += 1
    return (end + 1, "".join(word)) if end < len(command) else None


def strip_noise(command: str, split: bool = False, tails: list | None = None, ansi: bool = False,
                inline: bool = False, deferred: bool = False, paren: bool = False) -> str:
    """The command without comments, heredoc bodies and line continuations, in one of two readings
    of the CR. By default `igncr`: every CR is removed, so `\\`+CRLF is a continuation. With `split`,
    bash on Linux: every CR (raw, glued to a word, or escaped by `\\`) is a literal character of the
    word (here the non-blank `CR_MARK`, never whitespace) and an LF after it ends the command.
    A heredoc that never closes swallows the rest, as bash reads it; the swallowed text is appended
    to `tails`, a reading of its own that the caller judges apart. With `ansi`, a `$'...'` is read
    as bash's ANSI-C quote (`\\'` does not close it) and written back as a single-quoted word. With
    `inline`, a heredoc that never closes swallows nothing: its lines stay in the text, read as
    commands. With `deferred`, the bodies start at the first newline outside quotes, as bash reads
    them, never at a newline inside a quote opened on the `<<` line. With `paren`, a line that is
    the delimiter followed by `)` also closes the body, as bash 5.2 reads `EOF)` in a `$(...)`."""
    command = command.replace("\r", CR_MARK if split else "")
    out: list[str] = []
    quote, pending, substitution, index = None, [], False, 0
    while index < len(command):
        char = command[index]
        if char == "\\" and quote != "'":
            if index + 1 >= len(command):
                index += 1  # a dangling `\` ends the command: it must not fail the reading and hide what precedes it
            elif command[index + 1] == "\n":
                index += 2
            else:
                out.append(command[index:index + 2])
                index += 2
            continue
        if ansi and quote is None and command.startswith("$'", index):
            found = ansi_quote(command, index)
            if found:
                index, word = found
                out.append("'" + word.replace("'", "'\\''") + "'")
                continue
        if quote:
            if char == quote:
                quote, substitution = None, False
            elif quote == '"' and command.startswith("$(", index):
                substitution = True
        elif char in "'\"":
            quote = char
        elif char == "#" and (index == 0 or command[index - 1] in " \t\n;&|("):
            end = command.find("\n", index)
            index = len(command) if end < 0 else end
            continue
        if char == "<" and (quote is None or (quote == '"' and substitution)):
            found = opener(command, index)
            if found:
                end, delimiter = found
                pending.append(delimiter)
                out.append(command[index:end])
                index = end
                continue
        out.append(char)
        index += 1
        if char == "\n" and pending and not (deferred and quote and not (quote == '"' and substitution)):
            for delimiter in pending:
                closed, start = False, index
                while index < len(command):
                    end = command.find("\n", index)
                    end = len(command) if end < 0 else end
                    line, index = command[index:end], end + 1
                    if line.strip() == delimiter or (paren and line.strip().startswith(delimiter + ")")):
                        closed = True
                        if paren and line.strip() != delimiter:
                            index = end - len(line) + line.index(delimiter) + len(delimiter)
                        break
                if not closed and inline:
                    index = start
                    break
                if not closed and tails is not None and command[start:]:
                    tails.append(command[start:])
            pending = []
    return "".join(out)


def lex(text: str, literal: bool = False) -> list[str]:
    """`shlex` posix with the separators as punctuation; `literal` reads quotes and `\\` as plain
    characters, which never raises."""
    lexer = shlex.shlex(text, posix=True, punctuation_chars=SEPARATORS + "<>")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    if literal:
        lexer.quotes, lexer.escape = "", ""
    return list(lexer)


def tokens_of(command: str, split: bool = False, tails: list | None = None,
              ansi: bool = False, **mode) -> list[str]:
    return lex(strip_noise(command, split, tails, ansi, **mode))


def tolerant_tokens(command: str, split: bool = False, ansi: bool = False, **mode) -> list[str]:
    """The tokens of a command that does not tokenize whole, one logical line at a time (the
    continuations joined, closed heredoc bodies removed): a line that still fails reads its quotes
    and `\\` as plain characters."""
    tokens: list[str] = []
    for line in strip_noise(command, split, ansi=ansi, **mode).split("\n"):
        try:
            tokens += lex(line)
        except ValueError:
            tokens += lex(line, literal=True)
        tokens.append("\n")
    return tokens


def prefix_tokens(command: str, split: bool = False, ansi: bool = False, **mode) -> list[str]:
    """The tokens a reading that does not tokenize yields before the word it fails on: what precedes
    an unclosed quote, read with no line splitting and no literal quotes, apart from `tolerant_tokens`."""
    lexer = shlex.shlex(strip_noise(command, split, ansi=ansi, **mode), posix=True,
                        punctuation_chars=SEPARATORS + "<>")
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    tokens: list[str] = []
    try:
        for token in lexer:
            tokens.append(token)
    except ValueError:
        pass
    return tokens


def is_separator(token: str) -> bool:
    return bool(token) and set(token) <= set(SEPARATORS)


def segments(tokens: list[str]) -> list[list[str]]:
    found: list[list[str]] = [[]]
    for token in tokens:
        if is_separator(token):
            found.append([])
        else:
            found[-1].append(token)
    return [words for words in found if words]


def command_words(words: list[str]) -> list[str]:
    """The segment from its program on: assignments, shell keywords and wrappers skipped."""
    while words:
        head = words[0]
        if ASSIGNMENT.match(head) or head in PREFIXES:
            words = words[1:]
        elif head == "timeout":
            words = words[1:]
            while words and words[0].startswith("-"):
                words = words[2:] if words[0] in ("-s", "-k", "--signal", "--kill-after") \
                    else words[1:]
            words = words[1:]  # the duration
        else:
            break
    return words


def without_redirects(words: list[str]) -> list[str]:
    """The segment's words, each redirection dropped with its descriptor and its target."""
    kept: list[str] = []
    skip = False
    for word in words:
        if word and set(word) <= set("<>&|") and set(word) & set("<>"):
            if kept and kept[-1].isdigit():
                kept.pop()
            skip = True
        elif skip:
            skip = False
        else:
            kept.append(word)
    return kept


def git_call(words: list[str], directory):
    """`(subcommand, arguments, directory)` of a `git` invocation, else None."""
    if not words or os.path.basename(words[0]) != "git":
        return None
    rest = words[1:]
    while rest and rest[0].startswith("-"):
        if rest[0] in GLOBAL_VALUE_OPTIONS:
            if rest[0] == "-C" and len(rest) > 1:
                directory = moved(directory, rest[1])
            rest = rest[2:]
        else:
            rest = rest[1:]
    return (rest[0], rest[1:], directory) if rest else None


def gh_call(words: list[str]) -> list[str] | None:
    """The words after `gh`, its `-R`/`--repo` option dropped, else None."""
    if not words or os.path.basename(words[0]) != "gh":
        return None
    rest, kept = words[1:], []
    while rest:
        if rest[0] in ("-R", "--repo"):
            rest = rest[2:]
        elif rest[0].startswith(("--repo=", "-R")):
            rest = rest[1:]
        else:
            kept.append(rest[0])
            rest = rest[1:]
    return kept


def az_call(words: list[str]) -> list[str] | None:
    """The words after `az repos pr` of an `az repos pr <subcommand>` call, else None. The call is `az repos pr`
    when ANY position after `az` holds `repos` followed by `pr`: a global option (`--only-show-errors`,
    `-o json`, `--query repos`) may sit between them, and its value may itself be the word `repos`, so the
    call is read by the most restrictive case."""
    if len(words) < 4 or os.path.basename(words[0]) != "az":
        return None
    for index in range(1, len(words) - 2):
        if words[index:index + 2] == ["repos", "pr"]:
            return words[index + 1:]
    return None


def option_value(args: list[str], long: str, short: str) -> str | None:
    """The value of `--long x`, `--long=x`, `-s x` or `-sx`; the last one wins."""
    value = None
    for index, arg in enumerate(args):
        if arg in (long, short):
            value = args[index + 1] if index + 1 < len(args) else None
        elif arg.startswith(long + "="):
            value = arg[len(long) + 1:]
        elif arg.startswith(short) and not arg.startswith("--") and len(arg) > len(short):
            value = arg[len(short):].lstrip("=")
    return value


# --- reading the repository ----------------------------------------------------------------------

def moved(directory, target: str):
    """The directory after `cd target`, or None when the target cannot be known from the text."""
    if "$" in target or "`" in target or target == "-":
        return None
    target = os.path.expanduser(target)
    if os.path.isabs(target):
        return target
    return None if directory is None else os.path.join(directory, target)


def repository(directory) -> str | None:
    if directory is None:
        return None
    path = os.path.abspath(directory)
    while True:
        if os.path.exists(os.path.join(path, ".git")):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


def _rules():
    """`_rules.py` beside this body, loaded once per process by path."""
    module = sys.modules.get("quenching_hook_rules")
    if module is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_rules.py")
        spec = importlib.util.spec_from_file_location("quenching_hook_rules", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sys.modules["quenching_hook_rules"] = module
    return module


def git_settings(directory) -> dict:
    """The `shared.git` keys of the repository holding `directory`, as its `rules.json` resolved
    them; `{}` when it has none."""
    root = repository(directory)
    return {} if root is None else _rules().git(root)


def current_branch(directory) -> str | None:
    """The checked-out branch read from `HEAD`, following a linked worktree's `gitdir:` file."""
    root = repository(directory)
    if root is None:
        return None
    git = os.path.join(root, ".git")
    try:
        if os.path.isfile(git):
            with open(git, encoding="utf-8") as handle:
                git = os.path.join(root, handle.read().partition("gitdir:")[2].strip())
        with open(os.path.join(git, "HEAD"), encoding="utf-8") as handle:
            head = handle.read().strip()
    except OSError:
        return None
    prefix = "ref: refs/heads/"
    return head[len(prefix):] if head.startswith(prefix) else None


def published(directory) -> bool:
    """Whether `HEAD` is already contained in its upstream; False without one."""
    if repository(directory) is None:
        return False
    try:
        done = subprocess.run(["git", "-C", directory, "merge-base", "--is-ancestor", "HEAD",
                               "@{u}"], capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


# --- the rules -----------------------------------------------------------------------------------

def forces_push(args: list[str]) -> bool:
    """`--force`/`-f`, even beside `--force-with-lease` (git lets it win), `--mirror` (it force
    updates every ref) or a `+` refspec; an abbreviation git may resolve to `--force` (`--for`,
    `--forc`) or `--mirror` (`--m` .. `--mirro`) counts as the option."""
    forced, skip, positional = False, False, False
    for arg in args:
        if skip:
            skip = False
        elif positional or not arg.startswith("-"):
            forced = forced or arg.startswith("+")
        elif arg == "--":
            positional = True
        elif ((len(arg) >= 5 and "--force".startswith(arg))
              or (len(arg) >= 3 and "--mirror".startswith(arg))):
            forced = True
        elif arg in ("-o", "--push-option", "--repo", "--receive-pack", "--exec"):
            skip = True
        elif arg.startswith("-") and not arg.startswith("--"):
            for letter in arg[1:]:
                if letter == "o":
                    break
                forced = forced or letter == "f"
    return forced


def mirrors_remote(subcommand: str, args: list[str]) -> bool:
    """Whether the call makes a remote push-mirrored, so a plain `git push` to it forces every ref:
    `remote add --mirror[=push]` (an abbreviation counts) or `config remote.<x>.mirror <true>`."""
    if subcommand == "remote":
        if args[:1] != ["add"]:
            return False
        for arg in args[1:]:
            name, _, value = arg.partition("=")
            if len(name) >= 5 and "--mirror".startswith(name) and value in ("", "push"):
                return True
        return False
    if subcommand == "config":
        positional = [arg for arg in args if not arg.startswith("-")]
        if positional[:1] == ["set"]:
            positional = positional[1:]
        if any(arg in ("--unset", "--unset-all", "--get", "--get-all") for arg in args):
            return False
        key = positional[0].lower() if positional else ""
        value = positional[1].lower() if len(positional) > 1 else ""
        return (key.startswith("remote.") and key.endswith(".mirror")
                and value in ("true", "yes", "on", "1"))
    return False


def new_branch(subcommand: str, args: list[str]) -> str | None:
    """The name of the branch this call creates, else None."""
    if subcommand == "worktree":
        if args[:1] != ["add"]:
            return None
        subcommand, args = "checkout", args[1:]
    if subcommand in ("checkout", "switch"):
        longs = ("--create", "--force-create") if subcommand == "switch" else ()
        letters = "cC" if subcommand == "switch" else "bB"
        for index, arg in enumerate(args):
            if arg == "--":
                return None
            if arg in longs or (arg.startswith("-") and not arg.startswith("--")
                                and arg[-1] in letters):
                return args[index + 1] if index + 1 < len(args) else None
            if arg.startswith(tuple(long + "=" for long in longs)):
                return arg.partition("=")[2]
    elif subcommand == "branch":
        options = [arg for arg in args if arg.startswith("-")]
        if all(arg in ("-f", "--force", "-t", "--track", "--no-track", "-q", "--quiet")
               for arg in options):
            names = [arg for arg in args if arg not in options]
            return names[0] if names else None
    return None


def commit_subject(args: list[str]) -> str | None:
    """The first line of the first `-m`/`--message`, None when absent or built by the shell."""
    message = None
    for index, arg in enumerate(args):
        following = args[index + 1] if index + 1 < len(args) else None
        if arg == "--":
            break
        if arg == "--message":
            message = following
        elif arg.startswith("--message="):
            message = arg.partition("=")[2]
        else:
            cluster = re.match(r"-[aeinopqsvz]*m(.*)", arg, re.S)
            if cluster:
                message = cluster.group(1) or following
        if message is not None:
            break
    if message is None or "$(" in message or "${" in message or "`" in message:
        return None
    return next((line.strip() for line in message.splitlines() if line.strip()), None)


def matches_any(patterns, text: str) -> bool:
    """True when `text` matches one pattern, or when the declaration cannot judge it."""
    if not (isinstance(patterns, list) and patterns):
        return True
    try:
        return any(re.search(pattern, text) for pattern in patterns)
    except (re.error, TypeError):
        return True


def primary_of(directory) -> str | None:
    """The primary checkout of the repository holding `directory`, read from `.git` and its
    `commondir` without a process; None when the files do not say."""
    root = repository(directory)
    if root is None:
        return None
    git = os.path.join(root, ".git")
    try:
        if os.path.isfile(git):
            with open(git, encoding="utf-8") as handle:
                git = os.path.join(root, handle.read().partition("gitdir:")[2].strip())
            with open(os.path.join(git, "commondir"), encoding="utf-8") as handle:
                git = os.path.join(git, handle.read().strip())
    except OSError:
        return None
    common = os.path.realpath(git)
    return os.path.dirname(common) if os.path.basename(common) == ".git" else None


def is_slot_path(primary: str, path: str) -> bool:
    """The same rule as `quenching.git.slots._slot_pattern`, copied because a hook body imports
    nothing of `cq`: a sibling of the primary named `<primary>-slot-N`."""
    primary, path = os.path.realpath(primary), os.path.realpath(path)
    pattern = re.escape(os.path.basename(primary)) + r"-slot-(\d+)$"
    return (re.match(pattern, os.path.basename(path)) is not None
            and os.path.dirname(path) == os.path.dirname(primary))


def worktree_add(args: list[str]) -> tuple[str | None, bool]:
    """`(destination, detached)` of the arguments after `git worktree add`."""
    destination, detached, skip = None, False, False
    for arg in args:
        if skip:
            skip = False
        elif arg in ("-b", "-B", "--reason"):
            skip = True
        elif arg in ("--detach", "-d"):
            detached = True
        elif not arg.startswith("-") and destination is None:
            destination = arg
    return destination, detached


def judge_worktree(args: list[str], directory, found: dict) -> None:
    if args[:1] != ["add"]:
        return
    destination, detached = worktree_add(args[1:])
    root = repository(directory)
    target = moved(directory, destination) if destination else None
    if root and target and os.path.realpath(target) == os.path.realpath(os.path.join(root, RED)):
        return  # the base worktree the RED proof of a regression test is measured in
    problems = []
    if detached:
        problems.append("`git worktree add --detach` leaves a worktree with no branch and no "
                        "`branch:` record")
    primary = primary_of(directory)
    if primary and target and not is_slot_path(primary, target):
        problems.append(f"`{destination}` is not a `{os.path.basename(primary)}-slot-N` slot "
                        "of this repository")
    if problems:
        guard = git_settings(directory).get("worktreeGuard") is True
        found["deny" if guard else "warn"].append(
            " and ".join(problems) + ": take a slot with `/quenching-git branch` "
            "(`cq git worktree acquire`), which links, sets up and records it"
            + ("" if guard else " (`shared.git.worktreeGuard` denies this)") + ".")


def copies_secret(words: list[str], directory, found: dict) -> None:
    """Warns on `cp`, `ln`, `rsync`, `install` or `mv` of a `.env*` file to a place outside the
    checkout; a destination or source the text does not fix is left alone."""
    if not words or os.path.basename(words[0]) not in SECRET_PROGRAMS:
        return
    args, target, skip = [], None, False
    for index, arg in enumerate(words[1:], 1):
        if skip:
            skip = False
        elif arg in ("-t", "--target-directory"):
            target = words[index + 1] if index + 1 < len(words) else None
            skip = True
        elif arg.startswith("--target-directory="):
            target = arg.partition("=")[2]
        elif not arg.startswith("-"):
            args.append(arg)
    sources, destination = (args, target) if target else (args[:-1], args[-1] if args else None)
    secret = next((os.path.basename(source) for source in sources
                   if SECRET.match(os.path.basename(source))
                   and not os.path.basename(source).endswith(SECRET_TEMPLATES)), None)
    root = repository(directory)
    if not (secret and destination and root):
        return
    where = moved(directory, destination)
    remote = ":" in destination and not destination.startswith(("/", ".", "~"))
    if where is not None and not remote:
        root, where = os.path.realpath(root), os.path.realpath(where)
        if os.path.commonpath([root, where]) == root:
            return
    elif where is None and not remote:
        return
    found["warn"].append(f"`{secret}` holds secrets and leaves the checkout: declare it in "
                         "`shared.sharedPaths` or `worktreeSetup`, which `cq git worktree link` "
                         "applies to a slot.")


def judge_git(call, found: dict) -> None:
    subcommand, args, directory = call
    if subcommand == "worktree":
        judge_worktree(args, directory, found)
    if subcommand == "push" and forces_push(args):
        found["deny"].append("`git push --force`, `-f`, `--mirror` or a `+` refspec overwrites "
                             "the remote branch without checking what is there: use `git push "
                             "--force-with-lease` alone.")
    if mirrors_remote(subcommand, args):
        found["deny"].append("a push-mirrored remote makes every `git push` to it force-update "
                             "every ref, which `git push --mirror` is denied for: add the remote "
                             "without `--mirror` (or `--mirror=fetch`) and push with "
                             "`--force-with-lease`.")
    name = new_branch(subcommand, args)
    if name and "$" not in name:
        pattern = git_settings(directory).get("branchPattern")
        if isinstance(pattern, str) and not matches_any([pattern], name):
            found["warn"].append(f"the branch `{name}` is outside `shared.git.branchPattern` "
                                 f"(`{pattern}`): cut it with `/quenching-git branch`.")
    if subcommand == "commit":
        subject = commit_subject(args)
        if subject and not matches_any(git_settings(directory).get("subjectPatterns"), subject):
            found["warn"].append(f"the subject {subject!r} matches none of "
                                 "`shared.git.subjectPatterns`.")
    rewrites = ((subcommand == "commit" and "--amend" in args)
                or (subcommand == "rebase" and not set(args) & {
                    "--abort", "--continue", "--skip", "--quit", "--edit-todo",
                    "--show-current-patch"}))
    if rewrites and published(directory):
        found["warn"].append(f"`HEAD` is already published and `git {subcommand}` rewrites it: "
                             "prefer a new commit.")


def judge_background(tokens: list[str], found: dict) -> None:
    loops, sleeps, bounded, detached = False, False, False, False
    for words in segments(tokens):
        program = command_words(words)
        wrappers = words[:len(words) - len(program)]
        loops = loops or "while" in wrappers or "until" in wrappers
        detached = detached or "nohup" in wrappers
        bounded = bounded or "timeout" in wrappers
        sleeps = sleeps or program[:1] == ["sleep"]
    last = next((token for token in reversed(tokens) if token.strip("\n;")), "")
    ending = last.replace("\n", "").replace(";", "")
    final = is_separator(last) and ending.endswith("&") and not ending.endswith(("&&", "|&"))
    if detached or final or (loops and sleeps and not bounded):
        found["warn"].append("this leaves a process or a loop that can outlive the command "
                             "(`nohup`, a final `&`, or `while`/`until` with `sleep` and no "
                             "`timeout`): run it in the foreground or bound it with `timeout`.")


FALSE_FLAGS = ("0", "f", "F", "false", "FALSE", "False")  # what gh's `strconv.ParseBool` reads as false


def judge_gh(args: list[str], directory, found: dict) -> None:
    if args[:2] == ["pr", "merge"]:
        if any(arg == "--admin" or (arg.startswith("--admin=") and arg[8:] not in FALSE_FLAGS)
               for arg in args):
            found["deny"].append("`gh pr merge --admin` skips the branch protection and the "
                                 "required checks: merge with `cq git pr merge`.")
        else:
            found["warn"].append("a raw `gh pr merge` skips `shared.ci.enforce`: merge with "
                                 "`cq git pr merge`.")
    elif args[:2] == ["pr", "create"]:
        base = option_value(args[2:], "--base", "-B")
        if base is None:
            return
        settings = git_settings(directory)
        integration = settings.get("integrationBranch")
        release = settings.get("releaseBranch") or "main"
        branch = current_branch(directory)
        if integration and base == release and branch and branch != integration:
            found["deny"].append(f"a PR from `{branch}` targets `{integration}`, not `{release}`: "
                                 f"only `/quenching-git promote` carries `{integration}` to "
                                 f"`{release}`.")


AZ_FALSE = ("false", "f", "no", "n", "0")  # what az reads as a false boolean


def az_flag(args: list[str], names, *, prefix: str = "") -> bool | str | None:
    """None when absent; else the value of the last `--name value` / `--name=value`, and True for a bare
    flag. `prefix` also accepts the unambiguous argparse abbreviations that start with it."""
    value = None
    for index, arg in enumerate(args):
        name, equals, given = arg.partition("=")
        if name not in names and not (prefix and name.startswith(prefix) and any(n.startswith(name) for n in names)):
            continue
        if equals:
            value = given
        elif index + 1 < len(args) and not args[index + 1].startswith("-"):
            value = args[index + 1]
        else:
            value = True
    return value


def az_true(value) -> bool:
    return value is True or (isinstance(value, str) and value.lower() not in AZ_FALSE)


def judge_az(args: list[str], directory, found: dict) -> None:
    if args[:2] not in (["pr", "update"], ["pr", "create"]):
        return
    rest = args[2:]
    if az_true(az_flag(rest, ("--bypass-policy",), prefix="--bypass-p")):
        found["deny"].append(f"`az repos pr {args[1]} --bypass-policy` skips the branch policies and the "
                             + ("required checks: merge with `cq git pr merge`." if args[1] == "update"
                                else "required checks: open the PR without the flag."))
    elif args[1] == "update":
        status = az_flag(rest, ("--status",))
        if (isinstance(status, str) and status.lower() == "completed") \
                or az_true(az_flag(rest, ("--auto-complete",))):
            found["warn"].append("a raw `az repos pr update` completion skips `shared.ci.enforce`: merge "
                                 "with `cq git pr merge`.")
    else:
        target = option_value(rest, "--target-branch", "-t")
        if target is None:
            return
        settings = git_settings(directory)
        integration = settings.get("integrationBranch")
        release = settings.get("releaseBranch") or "main"
        branch = current_branch(directory)
        if integration and target.removeprefix("refs/heads/") == release and branch and branch != integration:
            found["deny"].append(f"a PR from `{branch}` targets `{integration}`, not `{release}`: "
                                 f"only `/quenching-git promote` carries `{integration}` to "
                                 f"`{release}`.")


def judge(command: str, directory) -> dict:
    """`{"deny": [...], "warn": [...]}` for one shell command run from `directory`.

    A CR has two readings and the guard judges both: removed (`igncr`) and a literal character of
    the word (bash on Linux: `\\`+CRLF leaves the LF to end the command). A command holding `$'`
    also has an ANSI-C reading of each (`judge_ansi`). Each reading judges apart the text a heredoc
    that never closes swallowed (`judge_extra`), and a reading that does not tokenize adds the
    denials of its tolerant reading (`judge_tolerant`) and of its prefix (`judge_prefix`). Two more
    readings back the first one up: the heredoc that never closes left in the text
    (`judge_inline`) and the bodies started outside quotes (`judge_deferred`). Every reading only
    adds to the verdict, the strictest wins, and one that raises is discarded alone, so no denial
    hangs on a single part."""
    found: dict = {"deny": [], "warn": []}
    for split in ((False, True) if "\r" in command else (False,)):
        merge(found, judge_main, command, split, directory)
        merge(found, judge_inline, command, split, directory)
        merge(found, judge_deferred, command, split, directory)
        merge(found, judge_paren, command, split, directory)
        if "$'" in command:
            merge(found, judge_ansi, command, split, directory)
    return found


def read(found: dict, command: str, split: bool, ansi: bool, directory, **mode) -> None:
    """One reading: its tokens, the extra readings of the heredocs it leaves open, and its tolerant
    reading and its prefix when it does not tokenize."""
    tails: list = []
    try:
        tokens = tokens_of(command, split, tails, ansi, **mode)
    except ValueError:  # a reading that does not tokenize leaves the others standing
        tokens = None
        merge(found, judge_tolerant, command, split, directory, ansi, **mode)
        merge(found, judge_prefix, command, split, directory, ansi, **mode)
    if tokens is not None:
        judge_reading(tokens, directory, found)
    for tail in tails:
        merge(found, judge_extra, tail, split, directory, ansi, **mode)


def merge(found: dict, part, *args, **mode) -> None:
    """Adds what one reading found; a reading that raises, or returns anything but a dict with a
    `deny` and a `warn` list, adds nothing. The result is consumed inside the guard, so no error of
    one reading reaches `decide`."""
    try:
        extra = part(*args, **mode)
        if not isinstance(extra, dict):
            return
        deny, warn = extra.get("deny"), extra.get("warn")
        if not isinstance(deny, list) or not isinstance(warn, list):
            return
        deny = [item for item in deny if isinstance(item, str)]
        warn = [item for item in warn if isinstance(item, str)]
    except Exception:
        return
    found["deny"] += deny
    found["warn"] += warn


def judge_main(command: str, split: bool, directory) -> dict:
    """The first reading: a heredoc that never closes swallows the rest, as bash reads it."""
    found: dict = {"deny": [], "warn": []}
    read(found, command, split, False, directory)
    return found


def judge_inline(command: str, split: bool, directory) -> dict:
    """The reading where a heredoc that never closes swallows nothing: its lines are read as
    commands in the same text, which backs up `judge_extra` (bash 5.2 closes `EOF)` early)."""
    found: dict = {"deny": [], "warn": []}
    read(found, command, split, False, directory, inline=True)
    return found


def judge_deferred(command: str, split: bool, directory) -> dict:
    """The reading where the heredoc bodies start at the first newline outside quotes, as bash
    reads a quote left open on the `<<` line (`cat <<END && it's` reads its body after `it's`)."""
    found: dict = {"deny": [], "warn": []}
    read(found, command, split, False, directory, deferred=True)
    return found


def judge_paren(command: str, split: bool, directory) -> dict:
    """The reading where a line that is the delimiter followed by `)` closes the body, as bash 5.2
    closes `$(cat <<EOF … EOF)`; what follows the `)` is read as commands."""
    found: dict = {"deny": [], "warn": []}
    read(found, command, split, False, directory, paren=True)
    return found


def judge_extra(command: str, split: bool, directory, ansi: bool = False, **mode) -> dict:
    """The lines a heredoc that never closes swallowed, judged as a command of their own: the
    worst case, since bash runs none of them."""
    found: dict = {"deny": [], "warn": []}
    read(found, command, split, ansi, directory, **mode)
    return found


def judge_ansi(command: str, split: bool, directory) -> dict:
    """The command with each `$'...'` read as bash's ANSI-C quote, which the first reading takes
    for a plain quote that `\\'` closes."""
    found: dict = {"deny": [], "warn": []}
    read(found, command, split, True, directory)
    return found


def judge_tolerant(command: str, split: bool, directory, ansi: bool = False, **mode) -> dict:
    """The denials of the tolerant reading of a reading that does not tokenize: only `deny`, so it
    adds a denial where that reading used to be dropped, and changes nothing else."""
    found: dict = {"deny": [], "warn": []}
    judge_reading(tolerant_tokens(command, split, ansi, **mode), directory, found)
    return {"deny": found["deny"], "warn": []}


def judge_prefix(command: str, split: bool, directory, ansi: bool = False, **mode) -> dict:
    """The denials of what a reading that does not tokenize reads before the word it fails on: only
    `deny`, the backup of `judge_tolerant` for a command before an unclosed quote."""
    found: dict = {"deny": [], "warn": []}
    judge_reading(prefix_tokens(command, split, ansi, **mode), directory, found)
    return {"deny": found["deny"], "warn": []}


def judge_reading(tokens: list[str], directory, found: dict) -> None:
    judge_background(tokens, found)
    for words in segments(tokens):
        words = command_words(without_redirects(words))
        if words[:1] == ["cd"] and len(words) > 1:
            operands = [word for word in words[1:] if word != "--" and not (len(word) > 1 and word[0] == "-")]
            # an escaped CR in any word, or more than one operand ("too many arguments"): the `cd` fails, the cwd stays
            if len(operands) < 2 and not any(CR_MARK in word for word in words):
                directory = moved(directory, words[1])
            continue
        copies_secret(words, directory, found)
        call = git_call(words, directory)
        if call:
            judge_git(call, found)
        args = gh_call(words)
        if args:
            judge_gh(args, directory, found)
        az = az_call(words)
        if az:
            judge_az(az, directory, found)


def event_of(raw: str) -> tuple[str | None, str | None]:
    """The shell command and directory, from Claude's `tool_input` or Copilot's `toolArgs`."""
    event = json.loads(raw)
    args = event.get("tool_input")
    if args is None:
        args = event.get("toolArgs")
        if isinstance(args, str):
            args = json.loads(args)
    command = args.get("command") if isinstance(args, dict) else None
    directory = event.get("cwd")
    return (command if isinstance(command, str) else None,
            directory if isinstance(directory, str) and directory else os.getcwd())


def decide(raw: str) -> dict:
    try:
        command, directory = event_of(raw)
        # the quick filter reads the command with its continuations joined, never the event's JSON:
        # text that is not executed (a `description`) cannot change the verdict, and `a\<NL>z` matches
        if not command or not (FAST.search(CONTINUATION.sub("", command)) or FAST.search(command)
                               or FAST.search(command.replace("\r", ""))):
            return {}
        found = judge(command, directory)
    except (ValueError, AttributeError):
        return {}
    denies, warns = list(dict.fromkeys(found["deny"])), list(dict.fromkeys(found["warn"]))
    if not (denies or warns):
        return {}
    specific: dict = {"hookEventName": "PreToolUse"}
    out: dict = {"hookSpecificOutput": specific}
    if denies:
        specific["permissionDecision"] = "deny"
        specific["permissionDecisionReason"] = " ".join(denies)
    if warns:
        out["systemMessage"] = "; ".join(warns)
        specific["additionalContext"] = " ".join(warns)
    return out


def main() -> None:
    try:
        out = decide(sys.stdin.read())
    except Exception:
        out = {}
    print(json.dumps(out))


if __name__ == "__main__":
    main()
