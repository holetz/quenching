"""`cq specs database` — show, prepare, upgrade and rebuild the database of the Postgres store, and rename
a repository in it.

`status` reads. `rename-repository` moves every row of a repository to another name, or keeps the `origin`
of this clone for it; it shows what changes and `--write` applies it. `rebuild` derives every row beside the documents again. `prepare` prints the SQL it would run and `--write` runs it: each step of the shape in a
transaction of its own, then the repository is registered with the `origin` it saw, and `--grant` gives
the daily role read and write on the rows and nothing on the shape, `--reader` a role the views of
`quenching_v1` alone, the two with texts only under `--with-texts`. The login is the person's own layer,
so who prepares is whoever that names; a second run finds nothing to do. A database that holds other
repositories takes one more with `--share` alone: who connects to it reads all of them."""
from __future__ import annotations

import re
import shlex
from urllib.parse import urlsplit

from quenching.common.config import origin_remote
from quenching.common.output import FINDINGS, OK, shell_line
from quenching.common.remote import without_credentials
from quenching.specs import store
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.pg_transport import Address, Psql, run_script
from quenching.specs.backends.postgres import (NO_SHAPE_STATES, PREPARE, REBUILD, open_postgres_backend, shape_steps,
                                                too_old_refusal, unregistered)
from quenching.specs.backends.tree import OPEN_STATE
from quenching.specs.members import compare_origins, origin_address, origin_identity
from quenching.specs.commands.output import Emitter

#: A repository name, as the configuration takes it.
_NAME = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
#: The step of the shape that holds one name to one repository, whatever its case.
UNIQUE_STEP = 4
#: What the daily role does to each table. The shape is read, and written only by who prepares.
ROWS = {"shape": ("select",), "repository": ("select", "update"),
        **{table: ("select", "insert", "update", "delete")
           for table in ("spec", "spec_section", "spec_task", "store_file", "store_log", "store_write",
                        "claim", "spec_link", "finding", "element", "event")}}
#: The views a reader gets, and those that hold the texts of the documents.
VIEWS = ("spec", "section", "task", "composition", "member_count", "dependency", "finding", "milestone",
         "objective", "project", "step", "activity", "repository")
TEXT_VIEWS = ("section_text", "task_text")


def literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def proposed_repository(url: str) -> str | None:
    """`<owner>/<name>` as the URL of `origin` ends, or None. Of an address whose end is `_git/<repo>`,
    on Azure Repos or on a server of one's own, `<project>/<repo>`, when those can be a name."""
    parts = [p for p in re.split(r"[/:]", url.strip().rstrip("/").removesuffix(".git")) if p]
    if parts[-2:-1] == ["_git"]:
        azure = origin_identity(url).split("/")
        if len(azure) == 4 and azure[0] == "dev.azure.com":
            name = "/".join(azure[2:])
            return name if _NAME.match(name) else None
        path = urlsplit(url).path if "://" in url else url.partition(":")[2]
        before = [p for p in path.split("/") if p][:-2]
        # With nothing before `_git`, the repository is named after its project.
        name = f"{(before or parts[-1:])[-1]}/{parts[-1]}"
        return name if _NAME.match(name) else None
    return "/".join(parts[-2:]) if len(parts) >= 2 else None


def read_database(psql: Psql, repository: str) -> dict:
    """What the database holds of the shape and of `repository`, and what the login may not do."""
    seen = psql.ask("select jsonb_build_object('user', current_user, 'server', current_setting("
                    "'server_version'), 'schema', to_regnamespace('quenching') is not null)")
    out = {**seen, "step": 0, "writer": None, "registered": False, "state": None, "origin": None, "denied": []}
    if not out["schema"]:
        return out
    if not psql.ask("select to_jsonb(has_schema_privilege('quenching', 'usage'))"):
        out["denied"] = ["usage on schema quenching"]
        return out
    wanted = ", ".join(f"({literal(table)}, {literal(right)})" for table, rights in ROWS.items()
                       for right in rights)
    out["denied"] = psql.ask(
        f"select coalesce(jsonb_agg(w.right_ || ' on quenching.' || w.table_), '[]') from (values {wanted}) "
        "w(table_, right_) join pg_catalog.pg_class t on t.relnamespace = to_regnamespace('quenching') and "
        "t.relname = w.table_ where not has_table_privilege(t.oid, w.right_)")
    try:
        last = psql.ask("select jsonb_build_object('step', s.step, 'writer', s.writer) from quenching.shape s "
                        "order by s.step desc limit 1")
        if last:
            out.update(last)
        held = psql.ask("select jsonb_build_object('state', r.state, 'origin', r.origin) from "
                        "quenching.repository r where r.name = $1", repository)
    except BackendRefusal as refused:
        if refused.err.get("sqlstate") in NO_SHAPE_STATES or out["denied"]:
            return out
        raise
    if held:
        out.update(registered=True, **held)
    return out


def _declared(root: str) -> tuple[Address | None, str, dict]:
    address, repository, refusal = store.postgres_address(root)
    if refusal.get("key") in ("specs.store.postgres", "specs.store.postgres.repository"):
        if proposed := proposed_repository(origin_remote(root)):
            refusal = {**refusal, "proposed": proposed,
                       "message": f'{refusal["message"]}. `origin` suggests "repository": "{proposed}"'}
    return address, repository, refusal


def missing_lines(held: dict, repository: str, origin: str, base: str | None = None,
                  login=None) -> list[str]:
    known = max(shape_steps())
    if not held["schema"]:
        return [f"the shape is not prepared: `{PREPARE}`"]
    out = [f"the login may not {right}" for right in held["denied"]]
    if out and hasattr(login, "grant_command"):
        out.append(f"who prepares the database runs `{login.grant_command(held['user'])}`")
    if held["step"] < known and not held["denied"]:
        out.append(f"the shape is at {held['step']} and this `cq` writes at {known}: `{PREPARE}`")
    if not held["registered"] and not held["denied"]:
        out.append(f"the repository `{repository}` is not registered: {unregistered(repository)}")
    if held["state"] not in (None, OPEN_STATE):
        out.append(f"the repository is marked `{held['state']}`")
    if (verdict := compare_origins(held["origin"], origin, base)) != "same":
        kept, seen = origin_identity(held["origin"]), origin_identity(origin, base)
        out.append(f"the repository was registered from {kept} and this clone has no `origin`: it cannot be told "
                   "whether this is the same repository" if verdict == "unknown" else
                   f"the repository was registered from {kept} and `origin` here is {seen}: "
                   + ("they differ only in the host or in a prefix of the path, and cannot be compared"
                      if verdict == "alias" else
                      "two repositories may be using one name, and this clone writes nothing"))
    return out


def _status(args, root: str, out: Emitter, address: Address, repository: str) -> int:
    psql = Psql(address)
    try:
        held = read_database(psql, repository)
    finally:
        psql.close()
    origin = without_credentials(origin_remote(root))
    missing = missing_lines(held, repository, origin, root, address.login)
    if held["step"] and (refused := too_old_refusal(held["step"], held["writer"])):
        missing = [refused.err["message"]]
    where = {"host": address.shown("host"), "port": address.shown("port"), "database": address.shown("database"),
             "tls": address.options.get("sslmode")}
    user = address.named.get("user", held["user"])
    shape = {"database": held["step"], "cq": max(shape_steps())}
    obj = {"ok": not missing, "address": where, "user": user, "server": held["server"],
           "repository": repository, "registered": held["registered"], "state": held["state"],
           "shape": shape, "missing": missing}
    human = (f"{where['host']}:{where['port']}/{where['database']} as {user} (Postgres {held['server']}, "
             f"TLS {where['tls']})\nshape {shape['database']} of {shape['cq']}; repository {repository} "
             + ("registered" if held["registered"] else "not registered")
             + "".join(f"\n  missing: {line}" for line in missing))
    if said := getattr(address.login, "said", None):
        obj["login"] = said()
        human += (f"\n  login: a token of the Databricks CLI, profile {obj['login']['profile']}, endpoint "
                  f"{obj['login']['endpoint']}")
    out.emit(args.json, obj, human)
    return FINDINGS if missing else OK


def _grants(role: str) -> str:
    lines = [f"grant usage on schema quenching to {identifier(role)};",
             f"revoke insert, update, delete, truncate on quenching.shape from {identifier(role)};"]
    lines += [f"grant {', '.join(rights)} on quenching.{table} to {identifier(role)};"
              for table, rights in ROWS.items()]
    return "\n".join(lines) + "\n"


def _reader_grants(role: str, texts: bool) -> str:
    named = ", ".join(f"quenching_v1.{view}" for view in VIEWS + (TEXT_VIEWS if texts else ()))
    return (f"revoke all on all tables in schema quenching_v1 from {identifier(role)};\n"
            f"grant usage on schema quenching_v1 to {identifier(role)};\n"
            f"grant select on {named} to {identifier(role)};\n")


def _reader_refusal(args, psql: Psql) -> dict | None:
    """Why `--reader` would not be a role that only reads, or None."""
    role = args.reader
    if role is None:
        return {"code": "sp-pg-reader", "exit": 2, "message": "`--with-texts` goes with `--reader <role>`"} \
            if args.with_texts else None
    if not role.strip() or any(c < " " for c in role):
        return {"code": "sp-pg-role-name", "exit": 2, "message": "`--reader` takes the name of one role"}
    held = psql.ask(
        "select (select jsonb_build_object('writes', r.rolsuper or exists (select 1 from pg_catalog.pg_class c "
        "join pg_catalog.pg_namespace n on n.oid = c.relnamespace where n.nspname = 'quenching' and "
        "c.relkind = 'r' and has_table_privilege(r.oid, c.oid, 'insert, update, delete, truncate'))) "
        "from pg_catalog.pg_roles r where r.rolname = $1)", role)
    if held is None:
        return {"code": "sp-pg-role-name", "exit": 2, "message": f"the server has no role {role!r}; who "
                "manages the server creates it first. Nothing was written"}
    if held["writes"] or role == args.grant:
        return {"code": "sp-pg-reader-writes", "exit": 2, "message": f"the role {role!r} may write the store, "
                "so it is no read-only role; name another. Nothing was written"}
    return None


def _reader_reads(psql: Psql, role: str) -> list[str]:
    """The tables of the shape `role` reads already, by a right on the table or on a column of it."""
    return psql.ask(
        "select coalesce(jsonb_agg('quenching.' || c.relname order by c.relname), '[]') from "
        "pg_catalog.pg_class c join pg_catalog.pg_roles r on r.rolname = $1 where "
        "c.relnamespace = to_regnamespace('quenching') and c.relkind = 'r' and "
        "has_schema_privilege(r.oid, c.relnamespace, 'usage') and has_any_column_privilege(r.oid, c.oid, 'select')",
        role)


def _others(psql: Psql, held: dict, repository: str) -> list[str]:
    """The other repositories of a database that does not hold `repository` yet."""
    if held["registered"] or not held["step"] or held["denied"]:
        return []
    return psql.ask("select coalesce(jsonb_agg(r.name order by r.name), '[]') from quenching.repository r "
                    "where r.name <> $1", repository)


def _twins(psql: Psql, held: dict) -> list[list[str]]:
    """The names of a database that differ in case alone, each group of them. Step 4 of the shape
    refuses the second, so only a database that is short of it can hold any."""
    if not held["step"] or held["step"] >= UNIQUE_STEP or held["denied"]:
        return []
    return psql.ask("select coalesce(jsonb_agg(g.names order by g.names::text), '[]') from (select "
                    "jsonb_agg(r.name order by r.name) as names from quenching.repository r "
                    "group by lower(r.name) having count(*) > 1) g")


def _twin_refusal(twins: list[list[str]]) -> dict | None:
    if not twins:
        return None
    said = "; ".join(" and ".join(f"`{name}`" for name in group) for group in twins)
    rename = f"cq specs database rename-repository {shlex.quote(twins[0][0])} <another name> --write"
    return {"code": "sp-pg-repository-case", "exit": 2, "repositories": [n for group in twins for n in group],
            "remedy": rename, "message":
            f"the database holds repositories that differ in case alone ({said}), and one name is one "
            f"repository. Keep one of each and give the others another name (`{rename}`), then run "
            f"`{PREPARE}` again. Nothing was written"}


def _share_refusal(args, others: list[str], repository: str) -> dict | None:
    """Why `repository` may not be registered beside `others`, or None."""
    if twins := [name for name in others if name.lower() == repository.lower()]:
        return {"code": "sp-pg-repository-case", "exit": 2, "repositories": twins, "message":
                f"the database holds `{twins[0]}`, which differs from `{repository}` in case alone; write that "
                "name in the configuration, or another one. Nothing was written"}
    if others and not args.share:
        return {"code": "sp-pg-shared", "exit": 2, "repositories": others, "message":
                f"the database already holds {', '.join(f'`{name}`' for name in others)}, and who connects to "
                f"it reads every repository in it. To add `{repository}` beside them, run again with `--share`. "
                f"If `{repository}` was renamed to one of them, write that name in the configuration instead: "
                "registering the old one would start an empty repository. Nothing was written"}
    return None


def _register_script(repository: str, origin: str | None, share: bool) -> str:
    """One transaction that registers `repository`. The lock makes two of them wait for each other, so what
    the second asks here is what the first left."""
    alone = "" if share else f"""do $alone$ begin
  if exists (select 1 from quenching.repository r where r.name <> {literal(repository)}) then
    raise exception 'another repository was registered meanwhile';
  end if;
end $alone$;
"""
    return ("lock table quenching.repository in share row exclusive mode;\n" + alone
            + "insert into quenching.repository (name, origin) values "
            f"({literal(repository)}, {literal(origin) if origin else 'null'}) on conflict (name) do nothing;\n")


def _taken_meanwhile(address: Address, repository: str, origin: str) -> dict | None:
    """Why the name is not this clone's after it was registered: a rename gave it to another first, and
    the insert left that row as it was."""
    psql = Psql(address)
    try:
        held = read_database(psql, repository)
    finally:
        psql.close()
    if compare_origins(held["origin"], origin) in ("same", "alias"):
        return None
    return {"code": "sp-pg-repository-taken", "exit": 2, "message":
            f"`{repository}` was taken meanwhile by a repository registered from "
            f"{origin_identity(held['origin'])}: this clone was not registered"}


def _lost_refusal(args, address: Address, repository: str, step: int | None) -> dict | None:
    """Why the database refused a script of `prepare`, when it is one the checks before it have, or the
    script of `step` because another `prepare` ran it first."""
    psql = Psql(address)
    try:
        held = read_database(psql, repository)
        if refused := _twin_refusal(_twins(psql, held)) or _share_refusal(args, _others(psql, held, repository),
                                                                           repository):
            return refused
        if step and held["step"] >= step:
            return {"code": "sp-pg-prepare-raced", "exit": 2, "message":
                    f"another `prepare` wrote step {step} of the shape while this one ran, which stopped there: "
                    "run the same command again"}
        return None
    finally:
        psql.close()


def _prepare(args, root: str, out: Emitter, address: Address, repository: str) -> int:
    psql = Psql(address)
    try:
        held = read_database(psql, repository)
        reader = _reader_refusal(args, psql)
        reads = _reader_reads(psql, args.reader) if args.reader and not reader else []
        shared = _twin_refusal(_twins(psql, held)) or _share_refusal(args, _others(psql, held, repository),
                                                                     repository)
    finally:
        psql.close()
    if held["step"] and (refused := too_old_refusal(held["step"], held["writer"])):
        return out.emit_err(args.json, refused.err)
    if reader or shared:
        return out.emit_err(args.json, reader or shared)
    role = args.grant
    if role is not None and (not role.strip() or any(c < " " for c in role)):
        return out.emit_err(args.json, {"code": "sp-pg-role-name", "exit": 2,
                                        "message": "`--grant` takes the name of one role"})
    steps = shape_steps()
    pending = [number for number in steps if number > held["step"]]
    scripts = [(number, steps[number].read_text(encoding="utf-8")) for number in pending]
    register = not held["registered"]
    if register:
        origin = origin_address(origin_remote(root), root)
        scripts.append(("register", _register_script(repository, origin, args.share)))
    if role:
        scripts.append(("grant", _grants(role)))
    if args.reader:
        scripts.append(("reader", _reader_grants(args.reader, args.with_texts)))
    sql = "".join(f"-- {f'step {name}' if isinstance(name, int) else name}, in a transaction of its own\n{text}\n"
                  for name, text in scripts)
    obj = {"ok": True, "repository": repository, "steps": pending, "registers": register, "grant": role,
           "reader": args.reader, "texts": args.with_texts, "write": args.write, "sql": sql}
    also = ""
    if args.reader:
        obj["alreadyReads"] = reads
        if reads:
            also = (f"\n{args.reader} already reads {', '.join(reads)} by the tables themselves, and goes on reading "
                    "them: this command takes nothing from it")
    if not scripts:
        out.emit(args.json, obj, "nothing to do: the database is prepared and the repository registered")
        return OK
    if not args.write:
        out.emit(args.json, obj, f"{sql}nothing was written; add --write to run it{also}")
        return OK
    name = None
    try:
        for name, text in scripts:
            run_script(address, text)
            if name == "register" and (taken := _taken_meanwhile(address, repository, origin)):
                return out.emit_err(args.json, taken)
    except BackendRefusal:
        # Another `prepare` may have written between what was asked and the script: ask again, and say that.
        if lost := _lost_refusal(args, address, repository, name if isinstance(name, int) else None):
            return out.emit_err(args.json, lost)
        raise
    done = [f"shape {max(pending)}"] if pending else []
    done += [f"registered {repository}"] if register else []
    done += [f"granted {role}"] if role else []
    if args.reader:
        done.append(f"{args.reader} reads the views" + (" and the texts" if args.with_texts else ""))
    out.emit(args.json, obj, ", ".join(done) + also)
    return OK


def _rebuild(args, root: str, out: Emitter, address: Address, repository: str) -> int:
    store_, refusal = open_postgres_backend(root)
    if refusal or (refusal := store_.undecided):
        return out.emit_err(args.json, refusal)
    stale = store_.stale()
    said = ", ".join(f"{count} {name}" for name, count in stale.items())
    if not args.write:
        out.emit(args.json, {"ok": True, "repository": repository, "write": False, "stale": stale},
                 f"stale or missing derived rows: {said}\nnothing was written; `{REBUILD}` derives every row again")
        return OK
    done = store_.rebuild()
    out.emit(args.json, {"ok": True, "repository": repository, "write": True, "rebuilt": done},
             "derived again: " + ", ".join(f"{count} {name}" for name, count in done.items()))
    return OK


def _rows_of(psql: Psql, name: str) -> dict[str, int]:
    """How many rows each table of the shape holds of the repository `name`."""
    tables = psql.ask("select coalesce(jsonb_agg(c.relname order by c.relname), '[]') from pg_catalog.pg_class c "
                      "join pg_catalog.pg_attribute a on a.attrelid = c.oid and a.attname = 'repository' and "
                      "not a.attisdropped where c.relnamespace = to_regnamespace('quenching') and c.relkind = 'r'")
    counts = {table: psql.ask(f"select to_jsonb(count(*)) from quenching.{identifier(table)} where repository = $1",
                              name) for table in tables}
    return {table: count for table, count in counts.items() if count}


def _citing(psql: Psql, name: str) -> list[dict]:
    """The specs of the database that cite a spec of `name` by its name."""
    pattern = "(^|[^a-z0-9_./-])" + name.lower().replace(".", "\\.") + "#[0-9]"
    return psql.ask(
        "select coalesce(jsonb_agg(jsonb_build_object('repository', s.repository, 'id', s.id) order by "
        "s.repository, s.id), '[]') from quenching.spec s where lower(s.head) ~ $1 or exists (select 1 from "
        "quenching.spec_section p where p.repository = s.repository and p.spec = s.id and lower(p.text) ~ $1)",
        pattern)


def _rename_script(old: str, new: str, origin: str) -> str:
    """One transaction that moves every row of `old` to `new`, and keeps `origin` for it when there is one.
    Only the two names, which are `_NAME`, go inside a block: `origin` is whatever a clone says, and stays a
    plain literal."""
    keep = (f"update quenching.repository set origin = {literal(origin)} where name = {literal(new)};\n"
            if origin else "")
    if old == new:
        return keep
    if old.lower() == new.lower():      # the two may not be there at once: through a name of neither
        through = f"{old}.renaming"
        return _move_script(old, through) + _move_script(through, new) + keep
    return _move_script(old, new) + keep


def _move_script(old: str, new: str) -> str:
    """The rows of `old` copied to `new` and removed. The tables are the ones the database holds, each after
    those it refers to."""
    return f"""do $rename$
declare
  done  oid[] := array['quenching.repository'::regclass::oid];
  one   record;
  cols  text;
  vals  text;
begin
  -- The lock of every write, so none lands between the copy and the removal.
  perform 1 from quenching.repository r where r.name = {literal(old)} for update;
  if not found then
    raise exception 'the repository is gone';
  end if;
  if to_regclass('quenching.claim') is not null then      -- a database at shape 1 has no claims yet
    perform 1 from quenching.claim c where c.repository = {literal(old)} for update;
  end if;
  select string_agg(quote_ident(a.attname), ', ' order by a.attnum),
         string_agg(case a.attname when 'name' then {literal(literal(new))}
                    else quote_ident(a.attname) end, ', ' order by a.attnum)
    into cols, vals from pg_attribute a
    where a.attrelid = 'quenching.repository'::regclass and a.attnum > 0 and not a.attisdropped;
  execute format('insert into quenching.repository (%s) select %s from quenching.repository where name = $1',
                 cols, vals) using {literal(old)};
  loop
    select c.oid, c.relname into one from pg_class c
      join pg_attribute a on a.attrelid = c.oid and a.attname = 'repository' and not a.attisdropped
      where c.relnamespace = 'quenching'::regnamespace and c.relkind = 'r' and c.oid <> all (done)
        and not exists (select 1 from pg_constraint k where k.conrelid = c.oid and k.contype = 'f'
                        and k.confrelid <> c.oid and k.confrelid <> all (done))
      order by c.relname limit 1;
    exit when not found;
    select string_agg(quote_ident(a.attname), ', ' order by a.attnum),
           string_agg(case a.attname when 'repository' then '$1' else quote_ident(a.attname) end, ', '
                      order by a.attnum)
      into cols, vals from pg_attribute a
      where a.attrelid = one.oid and a.attnum > 0 and not a.attisdropped and a.attgenerated = '';
    execute format('insert into quenching.%I (%s) select %s from quenching.%I where repository = $2',
                   one.relname, cols, vals, one.relname) using {literal(new)}, {literal(old)};
    done := done || one.oid;
  end loop;
  if exists (select 1 from pg_class c join pg_attribute a on a.attrelid = c.oid and a.attname = 'repository'
             and not a.attisdropped
             where c.relnamespace = 'quenching'::regnamespace and c.relkind = 'r' and c.oid <> all (done)) then
    raise exception 'a table could not be copied';
  end if;
  delete from quenching.repository where name = {literal(old)};
end $rename$;
"""


def _taken(psql: Psql, old: str, new: str) -> bool:
    """Whether another repository than `old` has the name `new`, in any case."""
    return new != old and bool(psql.ask("select to_jsonb(count(*)) from quenching.repository r where "
                                        "lower(r.name) = $1 and r.name <> $2", new.lower(), old))


def _taken_refusal(new: str) -> dict:
    return {"code": "sp-pg-repository-taken", "exit": 2,
            "message": f"the database already holds `{new}`. Nothing was written"}


def _rename(args, root: str, out: Emitter, address: Address, repository: str) -> int:
    old, new = args.old, args.new.lower() if args.new != args.old else args.new
    if not (_NAME.match(old) and _NAME.match(new)):
        return out.emit_err(args.json, {"code": "sp-pg-repository-name", "exit": 2, "message":
                                        "a repository is named `<owner>/<name>`. Nothing was written"})
    psql = Psql(address)
    try:
        held = read_database(psql, old)
        if held["step"] and (refused := too_old_refusal(held["step"], held["writer"])):
            return out.emit_err(args.json, refused.err)
        # A database that step 4 refuses for its twins is renamed as it is: it is the way out.
        if (held["step"] != max(shape_steps()) and not _twins(psql, held)) or held["denied"]:
            return out.emit_err(args.json, {"code": "sp-pg-shape-old", "exit": 2, "message":
                                            "a rename takes the shape of this `cq` and the login that prepares: "
                                            f"run `{PREPARE}` first. Nothing was written"})
        if held["state"] != OPEN_STATE:
            return out.emit_err(args.json, {"code": "sp-pg-repository-unknown", "exit": 2, "message":
                                            f"the database holds no repository `{old}`. Nothing was written"}
                                if held["state"] is None else
                                {"code": "sp-pg-denied", "exit": 2, "message": f"the repository `{old}` is marked "
                                 f"`{held['state']}` and is not renamed. Nothing was written"})
        # The same name writes `origin` alone, which the daily role could: it is who prepares that decides.
        if args.write and not psql.ask("select to_jsonb(has_table_privilege('quenching.repository', 'insert'))"):
            return out.emit_err(args.json, {"code": "sp-pg-denied", "exit": 2, "message":
                                            "a rename takes the login that prepares the database. Nothing was "
                                            "written"})
        if _taken(psql, old, new):
            return out.emit_err(args.json, _taken_refusal(new))
        # A clone that declares another repository says nothing of where this one lives.
        origin = origin_address(origin_remote(root), root) if repository in (old, new) else ""
        rows = _rows_of(psql, old) if new != old else {}
        citing = _citing(psql, old) if new != old else []
    finally:
        psql.close()
    kept = origin_identity(held["origin"])
    after = origin_identity(origin) or kept
    changes = new != old or after != kept
    obj = {"ok": True, "repository": old, "renamedTo": new, "write": args.write, "changed": changes,
           "origin": {"kept": kept, "becomes": after}, "rows": rows, "cite": citing}
    lines = ([f"{old} -> {new}: " + (", ".join(f"{count} {table}" for table, count in rows.items()) or "no rows")]
             if new != old else [f"{old}: the name stays"])
    lines.append(f"origin kept: {kept or 'none'} -> {after or 'none'}")
    if citing:
        lines.append(f"these specs cite `{old}#…` and are not edited: "
                     + ", ".join(f"{c['repository']} {c['id']}" for c in citing))
    if new != old:
        lines.append(f"then write `\"repository\": \"{new}\"` in the configuration file of each clone")
    if args.write and changes:
        try:
            run_script(address, _rename_script(old, new, origin))
        except BackendRefusal:
            psql = Psql(address)
            try:
                taken = _taken(psql, old, new)
            finally:
                psql.close()
            if taken:
                return out.emit_err(args.json, _taken_refusal(new))
            raise
    elif not args.write:
        command = shell_line(["cq", "specs", "database", "rename-repository", old, new]) + " --write"
        lines.append(f"nothing was written; `{command}` applies it")
    out.emit(args.json, obj, "\n".join(lines))
    return OK


def cmd_database(args, root: str, out: Emitter) -> int:
    address, repository, refusal = _declared(root)
    if refusal:
        return out.emit_err(args.json, refusal)
    run = {"prepare": _prepare, "rebuild": _rebuild, "status": _status,
           "rename-repository": _rename}[args.database_cmd]
    try:
        return run(args, root, out, address, repository)
    except BackendRefusal as refused:
        return out.emit_err(args.json, refused.err)
