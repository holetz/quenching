-- The spec store in Postgres, for `cq` (`quenching/specs/backends/postgres.py`). A document is its parts:
-- there is no other copy. Everything is named with its schema, because a pooler in transaction mode keeps
-- no `search_path` between two statements.
--
-- A shape is its steps, one file each, `NNNN-<name>.sql`, run in order by `cq specs database prepare`, each
-- in its own transaction. Every step ends by adding its own row to `shape`, naming the oldest `cq` that can
-- still write with the shape it leaves.
create schema quenching;

create table quenching.shape (
  step    integer primary key,
  writer  text not null,                     -- the oldest `cq` that can write after this step
  at      timestamptz not null default now()
);

create table quenching.repository (
  name      text primary key,
  origin    text,                            -- the `origin` URL `prepare` saw when it registered the name
  state     text not null default 'open' check (state in ('open', 'receiving', 'moved')),
  revision  bigint not null default 0,       -- one more at every write
  next_id   integer not null default 1       -- the next spec id nobody was given
);

-- A document is `head` and its sections in order. `version` is the git blob id of the whole document.
create table quenching.spec (
  repository   text not null references quenching.repository on delete cascade,
  id           integer not null,
  phase        text not null check (phase in ('plans', 'archive')),
  version      text not null,
  head         text not null,
  -- From here on, derived by `cq` from the document, in the same write. Only a `cq` whose
  -- fingerprint is `derived_by` trusts it.
  title        text,
  stage        text,
  level        text,
  type         text,
  team         text,
  area         text,
  owner        text,
  captured     text,
  records      jsonb,
  tasks_done   integer,
  tasks_total  integer,
  lean         jsonb,                        -- the row of `cq specs list --lean`
  derived_by   text,
  primary key (repository, id)
);

create table quenching.spec_section (
  repository  text not null,
  spec        integer not null,
  heading     text not null,
  repeat      integer not null,              -- how many sections before it have the same heading
  position    integer not null,
  text        text not null,                 -- the heading line included
  primary key (repository, spec, heading, repeat),
  foreign key (repository, spec) references quenching.spec on delete cascade
);

-- Derived from `## Tasks`, like the columns of `spec`.
create table quenching.spec_task (
  repository  text not null,
  spec        integer not null,
  position    integer not null,
  label       text,
  wave        integer not null,              -- the `### N.` it sits under, 0 before the first
  state       text not null,                 -- open, done or blocked
  text        text not null,
  files       jsonb not null,
  after       jsonb not null,
  member      text,                          -- the spec an item of a composition names
  primary key (repository, spec, position),
  foreign key (repository, spec) references quenching.spec on delete cascade
);

create table quenching.store_file (
  repository  text not null references quenching.repository on delete cascade,
  path        text not null,
  version     text not null,
  text        text not null,
  primary key (repository, path)
);

-- A line with a byte that is no UTF-8 is kept as it was in `damaged`.
create table quenching.store_log (
  repository  text not null references quenching.repository on delete cascade,
  path        text not null,
  position    integer not null,
  revision    bigint not null,               -- the write that added it
  text        text,
  damaged     bytea,
  primary key (repository, path, position),
  check ((text is null) <> (damaged is null))
);

-- What became of each write, so that one whose answer was lost can be asked about.
create table quenching.store_write (
  repository  text not null references quenching.repository on delete cascade,
  id          uuid not null,
  answer      jsonb,                         -- null: void, it never landed and never will
  at          timestamptz not null default now(),
  primary key (repository, id)
);
create index store_write_at on quenching.store_write (repository, at);

-- Land one write, or say why not and change nothing:
--   {"revision": n}   it landed
--   {"lost": {...}}   something it read is not as it was read
--   {"void": true}    somebody already asked about this id, and was told that it did not land
--   {"state": s}      the repository takes no write; null when there is no such repository
--
-- read_was: {"revision": n or absent, "specs": {id: "phase:version" or null}, "files": {path: version or null}}
-- changes:  {"specs": [{id, phase, version, head, sections: [[heading, repeat, text]], derived, tasks}],
--            "gone": [id], "files": [{path, version, text}], "gone_files": [path],
--            "logs": [{path, lines: [[text, damaged in hex]]}], "gone_logs": [path], "next_id": n}
create function quenching.store_write(in_repository text, in_write uuid, read_was jsonb, changes jsonb)
returns jsonb language plpgsql as $$
declare
  held    quenching.repository;
  before  quenching.store_write;
  lost    jsonb := '{}';
  found_  jsonb;
  one     jsonb;
  said    jsonb;
begin
  -- The one lock of a write, so two writes never wait for each other.
  select * into held from quenching.repository r where r.name = in_repository for update;
  if not found then
    return jsonb_build_object('state', null);
  end if;
  select * into before from quenching.store_write w where w.repository = in_repository and w.id = in_write;
  if found then
    return coalesce(before.answer, '{"void": true}');
  end if;
  if held.state <> 'open' then
    return jsonb_build_object('state', held.state);
  end if;

  if (read_was ->> 'revision')::bigint <> held.revision then
    lost := lost || '{"revision": true}';
  end if;
  select jsonb_agg(e.key::integer) into found_
    from jsonb_each_text(coalesce(read_was -> 'specs', '{}')) e
    left join quenching.spec s on s.repository = in_repository and s.id = e.key::integer
    where s.phase || ':' || s.version is distinct from e.value;
  if found_ is not null then
    lost := lost || jsonb_build_object('specs', found_);
  end if;
  select jsonb_agg(e.key) into found_
    from jsonb_each_text(coalesce(read_was -> 'files', '{}')) e
    left join quenching.store_file f on f.repository = in_repository and f.path = e.key
    where f.version is distinct from e.value;
  if found_ is not null then
    lost := lost || jsonb_build_object('files', found_);
  end if;
  if lost <> '{}' then
    return jsonb_build_object('lost', lost);
  end if;

  delete from quenching.spec s
    where s.repository = in_repository
      and s.id in (select g::integer from jsonb_array_elements_text(changes -> 'gone') g);
  for one in select * from jsonb_array_elements(changes -> 'specs') loop
    insert into quenching.spec as s (repository, id, phase, version, head, title, stage, level, type, team,
                                     area, owner, captured, records, tasks_done, tasks_total, lean, derived_by)
      select in_repository, (one ->> 'id')::integer, one ->> 'phase', one ->> 'version', one ->> 'head',
             d.title, d.stage, d.level, d.type, d.team, d.area, d.owner, d.captured, d.records,
             d.tasks_done, d.tasks_total, d.lean, d.derived_by
        from jsonb_populate_record(null::quenching.spec, one -> 'derived') d
      on conflict (repository, id) do update
        set (phase, version, head, title, stage, level, type, team, area, owner, captured, records,
             tasks_done, tasks_total, lean, derived_by)
          = (excluded.phase, excluded.version, excluded.head, excluded.title, excluded.stage,
             excluded.level, excluded.type, excluded.team, excluded.area, excluded.owner,
             excluded.captured, excluded.records, excluded.tasks_done, excluded.tasks_total,
             excluded.lean, excluded.derived_by);
    delete from quenching.spec_section p
      where p.repository = in_repository and p.spec = (one ->> 'id')::integer
        and not exists (select 1 from jsonb_array_elements(one -> 'sections') e
                        where e ->> 0 = p.heading and (e ->> 1)::integer = p.repeat);
    insert into quenching.spec_section as p (repository, spec, heading, repeat, position, text)
      select in_repository, (one ->> 'id')::integer, e.value ->> 0, (e.value ->> 1)::integer, e.ordinality, e.value ->> 2
        from jsonb_array_elements(one -> 'sections') with ordinality e
      on conflict (repository, spec, heading, repeat) do update
        set position = excluded.position, text = excluded.text
        where (p.position, p.text) is distinct from (excluded.position, excluded.text);
    delete from quenching.spec_task t
      where t.repository = in_repository and t.spec = (one ->> 'id')::integer;
    insert into quenching.spec_task (repository, spec, position, label, wave, state, text, files, after, member)
      select in_repository, (one ->> 'id')::integer, e.ordinality, t.label, t.wave, t.state, t.text, t.files,
             t.after, t.member
        from jsonb_array_elements(one -> 'tasks') with ordinality e,
             jsonb_populate_record(null::quenching.spec_task, e.value) t;
  end loop;

  delete from quenching.store_file f
    where f.repository = in_repository
      and f.path in (select g from jsonb_array_elements_text(changes -> 'gone_files') g);
  insert into quenching.store_file (repository, path, version, text)
    select in_repository, e ->> 'path', e ->> 'version', e ->> 'text' from jsonb_array_elements(changes -> 'files') e
    on conflict (repository, path) do update set version = excluded.version, text = excluded.text;

  delete from quenching.store_log l
    where l.repository = in_repository
      and l.path in (select g from jsonb_array_elements_text(changes -> 'gone_logs') g);
  insert into quenching.store_log (repository, path, position, revision, text, damaged)
    select in_repository, e ->> 'path', last.position + line.ordinality, held.revision + 1,
           line.value ->> 0, decode(line.value ->> 1, 'hex')
      from jsonb_array_elements(changes -> 'logs') e
      cross join lateral (select coalesce(max(l.position), 0) as position from quenching.store_log l
                          where l.repository = in_repository and l.path = e ->> 'path') last
      cross join lateral jsonb_array_elements(e -> 'lines') with ordinality line;

  update quenching.repository r
    set revision = held.revision + 1, next_id = greatest(r.next_id, (changes ->> 'next_id')::integer)
    where r.name = in_repository;
  said := jsonb_build_object('revision', held.revision + 1);
  insert into quenching.store_write (repository, id, answer) values (in_repository, in_write, said);
  -- Of this repository alone: its lock is the only one this write holds.
  delete from quenching.store_write w where w.repository = in_repository and w.at < now() - interval '7 days';
  return said;
end $$;

-- What became of a write whose answer was lost. It takes the lock of the write, so one still waiting
-- for it is never called lost; and one that never arrived is recorded void, so it can never land late.
create function quenching.store_asked(in_repository text, in_write uuid)
returns jsonb language plpgsql as $$
declare
  before  quenching.store_write;
begin
  perform 1 from quenching.repository r where r.name = in_repository for update;
  if not found then
    return jsonb_build_object('state', null);
  end if;
  select * into before from quenching.store_write w where w.repository = in_repository and w.id = in_write;
  if not found then
    insert into quenching.store_write (repository, id) values (in_repository, in_write);
  end if;
  return coalesce(before.answer, '{"void": true}');
end $$;

insert into quenching.shape (step, writer) values (1, '14.4.0');
