"""`cq specs database` — show, prepare, upgrade and rebuild the database of the Postgres store.

`status` reads. `rebuild` derives every row beside the documents again. `prepare` prints the SQL it would run and `--write` runs it: each step of the shape in a
transaction of its own, then the repository is registered with the `origin` it saw, and `--grant` gives
the daily role read and write on the rows and nothing on the shape, `--reader` a role the views of
`quenching_v1` alone, the two with texts only under `--with-texts`. The login is the person's own layer,
so who prepares is whoever that names; a second run finds nothing to do."""
from __future__ import annotations

import re

from quenching.common.config import origin_remote
from quenching.common.output import FINDINGS, OK
from quenching.common.remote import without_credentials
from quenching.specs import store
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.pg_transport import Address, Psql, run_script
from quenching.specs.backends.postgres import (NO_SHAPE_STATES, PREPARE, REBUILD, open_postgres_backend, shape_steps,
                                                too_old_refusal)
from quenching.specs.backends.tree import OPEN_STATE
from quenching.specs.commands.output import Emitter

#: What the daily role does to each table. The shape is read, and written only by who prepares.
ROWS = {"shape": ("select",), "repository": ("select", "update"),
        **{table: ("select", "insert", "update", "delete")
           for table in ("spec", "spec_section", "spec_task", "store_file", "store_log", "store_write",
                        "claim", "spec_link", "finding", "element", "event")}}
#: The views a reader gets, and those that hold the texts of the documents.
VIEWS = ("spec", "section", "task", "composition", "member_count", "dependency", "finding", "milestone",
         "objective", "project", "step", "activity")
TEXT_VIEWS = ("section_text", "task_text")


def literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def proposed_repository(url: str) -> str | None:
    """`<owner>/<name>` as the URL of `origin` ends, or None."""
    parts = [p for p in re.split(r"[/:]", url.strip().rstrip("/").removesuffix(".git")) if p]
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
        "w(table_, right_) join pg_catalog.pg_tables t on t.schemaname = 'quenching' and t.tablename = w.table_ "
        "where not has_table_privilege('quenching.' || w.table_, w.right_)")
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


def missing_lines(held: dict, repository: str, origin: str) -> list[str]:
    known = max(shape_steps())
    if not held["schema"]:
        return [f"the shape is not prepared: `{PREPARE}`"]
    out = [f"the login may not {right}" for right in held["denied"]]
    if held["step"] < known and not held["denied"]:
        out.append(f"the shape is at {held['step']} and this `cq` writes at {known}: `{PREPARE}`")
    if not held["registered"] and not held["denied"]:
        out.append(f"the repository `{repository}` is not registered: `{PREPARE}`")
    if held["state"] not in (None, OPEN_STATE):
        out.append(f"the repository is marked `{held['state']}`")
    if held["origin"] and origin and held["origin"] != origin:
        out.append(f"the repository was registered from {held['origin']} and `origin` here is {origin}: two "
                   "repositories may be using one name")
    return out


def _status(args, root: str, out: Emitter, address: Address, repository: str) -> int:
    psql = Psql(address)
    try:
        held = read_database(psql, repository)
    finally:
        psql.close()
    origin = without_credentials(origin_remote(root))
    missing = missing_lines(held, repository, origin)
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


def _prepare(args, root: str, out: Emitter, address: Address, repository: str) -> int:
    psql = Psql(address)
    try:
        held = read_database(psql, repository)
        reader = _reader_refusal(args, psql)
    finally:
        psql.close()
    if held["step"] and (refused := too_old_refusal(held["step"], held["writer"])):
        return out.emit_err(args.json, refused.err)
    if reader:
        return out.emit_err(args.json, reader)
    role = args.grant
    if role is not None and (not role.strip() or any(c < " " for c in role)):
        return out.emit_err(args.json, {"code": "sp-pg-role-name", "exit": 2,
                                        "message": "`--grant` takes the name of one role"})
    steps = shape_steps()
    pending = [number for number in steps if number > held["step"]]
    scripts = [(f"step {number}", steps[number].read_text(encoding="utf-8")) for number in pending]
    register = not held["registered"]
    if register:
        origin = without_credentials(origin_remote(root))
        scripts.append(("register", "insert into quenching.repository (name, origin) values "
                        f"({literal(repository)}, {literal(origin) if origin else 'null'}) "
                        "on conflict (name) do nothing;\n"))
    if role:
        scripts.append(("grant", _grants(role)))
    if args.reader:
        scripts.append(("reader", _reader_grants(args.reader, args.with_texts)))
    sql = "".join(f"-- {name}, in a transaction of its own\n{text}\n" for name, text in scripts)
    obj = {"ok": True, "repository": repository, "steps": pending, "registers": register, "grant": role,
           "reader": args.reader, "texts": args.with_texts, "write": args.write, "sql": sql}
    if not scripts:
        out.emit(args.json, obj, "nothing to do: the database is prepared and the repository registered")
        return OK
    if not args.write:
        out.emit(args.json, obj, f"{sql}nothing was written; add --write to run it")
        return OK
    for _, text in scripts:
        run_script(address, text)
    done = [f"shape {max(pending)}"] if pending else []
    done += [f"registered {repository}"] if register else []
    done += [f"granted {role}"] if role else []
    if args.reader:
        done.append(f"{args.reader} reads the views" + (" and the texts" if args.with_texts else ""))
    out.emit(args.json, obj, ", ".join(done))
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


def cmd_database(args, root: str, out: Emitter) -> int:
    address, repository, refusal = _declared(root)
    if refusal:
        return out.emit_err(args.json, refusal)
    run = {"prepare": _prepare, "rebuild": _rebuild, "status": _status}[args.database_cmd]
    try:
        return run(args, root, out, address, repository)
    except BackendRefusal as refused:
        return out.emit_err(args.json, refused.err)
