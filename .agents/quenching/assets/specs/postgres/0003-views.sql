-- The rows a query needs beside the documents: links, findings, elements and events. `cq` derives them
-- (`quenching/specs/backends/pg_rows.py`), never SQL, and they land in the transaction of the write.
-- `derived_by` is the fingerprint of the code that derived a row; a source with another one, or none, is
-- what `cq specs database rebuild` calculates again.
alter table quenching.store_file add column derived_by text;
alter table quenching.store_log add column derived_by text;

-- Each member item of `## Tasks` and each `dependsOn`.
create table quenching.spec_link (
  repository  text not null,
  spec        integer not null,
  position    integer not null,
  kind        text not null,                 -- member or dependsOn
  target      text not null,                 -- a spec id, or <owner>/<repo>#<id>
  label       text,
  wave        integer,
  primary key (repository, spec, position),
  foreign key (repository, spec) references quenching.spec on delete cascade
);

-- One row a file: of two files of one finding the higher `rank`, then the later path, counts. A file
-- nobody can read has no `state`.
create table quenching.finding (
  repository  text not null,
  path        text not null,
  id          text not null,
  rank        integer not null,
  state       text,
  severity    text,
  theme       text,
  stage       text,                          -- where it was seen: review, build, session, ...
  spec        bigint,                        -- the spec it was seen in
  taken       bigint,                        -- the spec that has or had it
  since       timestamptz,                   -- of the last change of state
  returned    date,
  derived_by  text not null,
  primary key (repository, path),
  foreign key (repository, path) references quenching.store_file on delete cascade
);

create table quenching.element (
  repository  text not null,
  path        text not null,
  kind        text not null,                 -- milestone, objective, project or step
  id          text not null,
  name        text,
  owner       text,
  state       text,                          -- null where it depends on the day
  starts      date,
  due         date,
  ends        date,                          -- delivered, closed or the end of the period
  derived_by  text not null,
  primary key (repository, path),
  foreign key (repository, path) references quenching.store_file on delete cascade
);

create table quenching.event (
  repository  text not null,
  path        text not null,
  position    integer not null,
  id          text not null,
  at          timestamptz,
  kind        text not null,
  spec        bigint,
  actor       text,                          -- a person id of `specs.people`, never an e-mail
  via         text,
  fields      jsonb not null,
  team        text,
  area        text,
  derived_by  text not null,
  primary key (repository, path, position),
  foreign key (repository, path, position) references quenching.store_log on delete cascade
);
create index event_at on quenching.event (repository, at);

-- Replace the derived rows of the sources `rows` names: {"specs": [{id, phase, version, links, derived, tasks}],
-- "files": [{path, version, derived: {derived_by, finding, element}}], "logs": [{path, from, derived_by,
-- events: [row or null]}]}. A source that is no longer at that version was derived by its own write. With
-- `whole`, the columns and task rows of step 1 are calculated again too; a write already did.
create function quenching.store_derive(in_repository text, rows jsonb, whole boolean)
returns void language plpgsql as $$
declare
  one    jsonb;
  ident  integer;
  first_ integer;
  many   integer;
begin
  for one in select * from jsonb_array_elements(coalesce(rows -> 'specs', '[]')) loop
    ident := (one ->> 'id')::integer;
    perform 1 from quenching.spec s where s.repository = in_repository and s.id = ident
      and s.version = one ->> 'version' and s.phase = one ->> 'phase';
    continue when not found;
    if whole then
      update quenching.spec s
        set (title, stage, level, type, team, area, owner, captured, records, tasks_done, tasks_total, lean,
             derived_by)
          = (select d.title, d.stage, d.level, d.type, d.team, d.area, d.owner, d.captured, d.records,
                    d.tasks_done, d.tasks_total, d.lean, d.derived_by
               from jsonb_populate_record(null::quenching.spec, one -> 'derived') d)
        where s.repository = in_repository and s.id = ident;
      delete from quenching.spec_task t where t.repository = in_repository and t.spec = ident;
      insert into quenching.spec_task (repository, spec, position, label, wave, state, text, files, after, member)
        select in_repository, ident, e.ordinality, t.label, t.wave, t.state, t.text, t.files, t.after, t.member
          from jsonb_array_elements(one -> 'tasks') with ordinality e,
               jsonb_populate_record(null::quenching.spec_task, e.value) t;
    end if;
    delete from quenching.spec_link l where l.repository = in_repository and l.spec = ident;
    insert into quenching.spec_link (repository, spec, position, kind, target, label, wave)
      select in_repository, ident, e.ordinality, l.kind, l.target, l.label, l.wave
        from jsonb_array_elements(one -> 'links') with ordinality e,
             jsonb_populate_record(null::quenching.spec_link, e.value) l;
  end loop;

  for one in select * from jsonb_array_elements(coalesce(rows -> 'files', '[]')) loop
    update quenching.store_file f set derived_by = one -> 'derived' ->> 'derived_by'
      where f.repository = in_repository and f.path = one ->> 'path' and f.version = one ->> 'version';
    continue when not found;
    delete from quenching.finding x where x.repository = in_repository and x.path = one ->> 'path';
    delete from quenching.element x where x.repository = in_repository and x.path = one ->> 'path';
    if jsonb_typeof(one -> 'derived' -> 'finding') = 'object' then
      insert into quenching.finding
        select * from jsonb_populate_record(null::quenching.finding, one -> 'derived' -> 'finding'
          || jsonb_build_object('repository', in_repository, 'path', one ->> 'path',
                                'derived_by', one -> 'derived' ->> 'derived_by'));
    end if;
    if jsonb_typeof(one -> 'derived' -> 'element') = 'object' then
      insert into quenching.element
        select * from jsonb_populate_record(null::quenching.element, one -> 'derived' -> 'element'
          || jsonb_build_object('repository', in_repository, 'path', one ->> 'path',
                                'derived_by', one -> 'derived' ->> 'derived_by'));
    end if;
  end loop;

  for one in select * from jsonb_array_elements(coalesce(rows -> 'logs', '[]')) loop
    continue when jsonb_typeof(one -> 'events') is distinct from 'array';
    many := jsonb_array_length(one -> 'events');
    -- Without `from` these are the lines the write has just added, the last of the file.
    first_ := coalesce((one ->> 'from')::integer,
                       (select max(l.position) from quenching.store_log l
                          where l.repository = in_repository and l.path = one ->> 'path') - many + 1);
    update quenching.store_log l set derived_by = one ->> 'derived_by'
      where l.repository = in_repository and l.path = one ->> 'path'
        and l.position >= first_ and l.position < first_ + many;
    delete from quenching.event e
      where e.repository = in_repository and e.path = one ->> 'path'
        and e.position >= first_ and e.position < first_ + many;
    insert into quenching.event
      select r.* from jsonb_array_elements(one -> 'events') with ordinality line
        join quenching.store_log l on l.repository = in_repository and l.path = one ->> 'path'
          and l.position = first_ + line.ordinality - 1
        cross join lateral jsonb_populate_record(null::quenching.event, line.value
          || jsonb_build_object('repository', in_repository, 'path', l.path, 'position', l.position,
                                'derived_by', one ->> 'derived_by')) r
        where jsonb_typeof(line.value) = 'object';
  end loop;
end $$;

-- The write of step 1, with the derived rows of what it changes in the same transaction.
alter function quenching.store_write(text, uuid, jsonb, jsonb) rename to store_rows;

create function quenching.store_write(in_repository text, in_write uuid, read_was jsonb, changes jsonb)
returns jsonb language plpgsql as $$
declare
  said  jsonb;
begin
  -- The lock of the write, so that a write already answered is known as one.
  perform 1 from quenching.repository r where r.name = in_repository for update;
  if exists (select 1 from quenching.store_write w where w.repository = in_repository and w.id = in_write) then
    return quenching.store_rows(in_repository, in_write, read_was, changes);
  end if;
  said := quenching.store_rows(in_repository, in_write, read_was, changes);
  if said ? 'revision' then
    perform quenching.store_derive(in_repository, changes, false);
  end if;
  return said;
end $$;

-- One batch of `cq specs database rebuild`: under the lock of a write, and only on an open repository.
create function quenching.store_rebuild(in_repository text, rows jsonb)
returns jsonb language plpgsql as $$
declare
  held  text;
begin
  select r.state into held from quenching.repository r where r.name = in_repository for update;
  if held is distinct from 'open' then
    return jsonb_build_object('state', held);
  end if;
  perform quenching.store_derive(in_repository, rows, true);
  return '{}';
end $$;

-- What a query may rely on. A column is added to a view of `quenching_v1`; one that leaves or changes
-- meaning makes a `quenching_v2`. The texts of the documents are in the two `_text` views alone.
create schema quenching_v1;

create view quenching_v1.spec as
  select s.repository, s.id, s.phase, s.title, s.stage, s.level, s.type, s.team, s.area,
         case when s.owner like '%_@_%' then null else s.owner end as owner,
         s.captured, s.records, s.tasks_done, s.tasks_total,
         coalesce((s.lean ->> 'pendingRequest')::boolean, false) as pending_request, s.derived_by
    from quenching.spec s;

create view quenching_v1.section as
  select p.repository, p.spec, p.heading, p.repeat, p.position from quenching.spec_section p;

create view quenching_v1.section_text as
  select p.repository, p.spec, p.heading, p.repeat, p.position, p.text from quenching.spec_section p;

create view quenching_v1.task as
  select t.repository, t.spec, t.position, t.label, t.wave, t.state, t.after, t.member, s.derived_by
    from quenching.spec_task t join quenching.spec s on s.repository = t.repository and s.id = t.spec;

create view quenching_v1.task_text as
  select t.repository, t.spec, t.position, t.text, t.files from quenching.spec_task t;

-- A member's phase and stage are those of its own document now; a member that is not here has none.
create view quenching_v1.composition as
  select l.repository, l.spec, l.position, l.target as member, l.label, l.wave, m.phase as member_phase,
         m.stage as member_stage, m.records ->> 'outcome' as member_outcome, s.derived_by
    from quenching.spec_link l
    join quenching.spec s on s.repository = l.repository and s.id = l.spec
    left join quenching.spec m on m.repository = l.repository
      and m.id = case when l.target ~ '^[0-9]{1,9}$' then l.target::integer end
    where l.kind = 'member';

create view quenching_v1.member_count as
  select c.repository, c.spec, c.member_phase, c.member_stage, count(*) as members
    from quenching_v1.composition c group by c.repository, c.spec, c.member_phase, c.member_stage;

create view quenching_v1.dependency as
  select l.repository, l.spec, l.target as depends_on, s.derived_by
    from quenching.spec_link l join quenching.spec s on s.repository = l.repository and s.id = l.spec
    where l.kind = 'dependsOn';

create view quenching_v1.finding as
  select f.repository, f.id, f.state, f.severity, f.theme, f.stage, f.spec, f.taken, f.since, f.returned,
         floor(extract(epoch from now() - f.since) / 86400)::integer as age_days, f.derived_by
    from (select distinct on (x.repository, x.id) x.* from quenching.finding x
            order by x.repository, x.id, x.rank desc, x.path desc) f
    where f.state is not null;

create view quenching_v1.milestone as
  select e.repository, e.id, e.name, case when e.owner like '%_@_%' then null else e.owner end as owner,
         e.due, e.ends as delivered,
         case when e.ends is not null then 'delivered' when e.due is null then 'undated'
              when e.due < current_date then 'past' else 'open' end as state, e.derived_by
    from quenching.element e where e.kind = 'milestone';

create view quenching_v1.objective as
  select e.repository, e.id, e.name, case when e.owner like '%_@_%' then null else e.owner end as owner,
         e.state, e.starts, e.ends, e.derived_by
    from quenching.element e where e.kind = 'objective';

create view quenching_v1.project as
  select e.repository, e.id, e.name, case when e.owner like '%_@_%' then null else e.owner end as owner,
         e.state, e.derived_by
    from quenching.element e where e.kind = 'project';

create view quenching_v1.step as
  select e.repository, e.id, e.name, case when e.owner like '%_@_%' then null else e.owner end as owner,
         e.state, e.due, e.ends as closed, e.derived_by
    from quenching.element e where e.kind = 'step';

create view quenching_v1.activity as
  select e.repository, e.id, e.at, e.kind, e.spec, e.actor, e.via, e.fields, e.team, e.area, e.derived_by
    from quenching.event e;

insert into quenching.shape (step, writer) values (3, '14.4.1');
