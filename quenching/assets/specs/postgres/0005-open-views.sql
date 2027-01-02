-- The views show the repositories that are open, and one view tells the state of each: after a move, and
-- while one is stopped, the rows of the store that was left stay in the tables and in no view. No column
-- leaves or changes its place, so the grants of a reader stay as they are.

create or replace view quenching_v1.spec as
  select s.repository, s.id, s.phase, s.title, s.stage, s.level, s.type, s.team, s.area,
         case when s.owner like '%_@_%' then null else s.owner end as owner,
         s.captured, s.records, s.tasks_done, s.tasks_total,
         coalesce((s.lean ->> 'pendingRequest')::boolean, false) as pending_request, s.derived_by
    from quenching.spec s
    where exists (select 1 from quenching.repository r where r.name = s.repository and r.state = 'open');

create or replace view quenching_v1.section as
  select p.repository, p.spec, p.heading, p.repeat, p.position from quenching.spec_section p
    where exists (select 1 from quenching.repository r where r.name = p.repository and r.state = 'open');

create or replace view quenching_v1.section_text as
  select p.repository, p.spec, p.heading, p.repeat, p.position, p.text from quenching.spec_section p
    where exists (select 1 from quenching.repository r where r.name = p.repository and r.state = 'open');

create or replace view quenching_v1.task as
  select t.repository, t.spec, t.position, t.label, t.wave, t.state, t.after, t.member, s.derived_by
    from quenching.spec_task t join quenching.spec s on s.repository = t.repository and s.id = t.spec
    where exists (select 1 from quenching.repository r where r.name = t.repository and r.state = 'open');

create or replace view quenching_v1.task_text as
  select t.repository, t.spec, t.position, t.text, t.files from quenching.spec_task t
    where exists (select 1 from quenching.repository r where r.name = t.repository and r.state = 'open');

create or replace view quenching_v1.composition as
  select l.repository, l.spec, l.position, l.target as member, l.label, l.wave, m.phase as member_phase,
         m.stage as member_stage, m.records ->> 'outcome' as member_outcome, s.derived_by
    from quenching.spec_link l
    join quenching.spec s on s.repository = l.repository and s.id = l.spec
    left join quenching.spec m on m.repository = l.repository
      and m.id = case when l.target ~ '^[0-9]{1,9}$' then l.target::integer end
    where l.kind = 'member'
    and exists (select 1 from quenching.repository r where r.name = l.repository and r.state = 'open');

create or replace view quenching_v1.dependency as
  select l.repository, l.spec, l.target as depends_on, s.derived_by
    from quenching.spec_link l join quenching.spec s on s.repository = l.repository and s.id = l.spec
    where l.kind = 'dependsOn'
    and exists (select 1 from quenching.repository r where r.name = l.repository and r.state = 'open');

create or replace view quenching_v1.finding as
  select f.repository, f.id, f.state, f.severity, f.theme, f.stage, f.spec, f.taken, f.since, f.returned,
         floor(extract(epoch from now() - f.since) / 86400)::integer as age_days, f.derived_by
    from (select distinct on (x.repository, x.id) x.* from quenching.finding x
            order by x.repository, x.id, x.rank desc, x.path desc) f
    where f.state is not null
    and exists (select 1 from quenching.repository r where r.name = f.repository and r.state = 'open');

create or replace view quenching_v1.milestone as
  select e.repository, e.id, e.name, case when e.owner like '%_@_%' then null else e.owner end as owner,
         e.due, e.ends as delivered,
         case when e.ends is not null then 'delivered' when e.due is null then 'undated'
              when e.due < current_date then 'past' else 'open' end as state, e.derived_by
    from quenching.element e where e.kind = 'milestone'
    and exists (select 1 from quenching.repository r where r.name = e.repository and r.state = 'open');

create or replace view quenching_v1.objective as
  select e.repository, e.id, e.name, case when e.owner like '%_@_%' then null else e.owner end as owner,
         e.state, e.starts, e.ends, e.derived_by
    from quenching.element e where e.kind = 'objective'
    and exists (select 1 from quenching.repository r where r.name = e.repository and r.state = 'open');

create or replace view quenching_v1.project as
  select e.repository, e.id, e.name, case when e.owner like '%_@_%' then null else e.owner end as owner,
         e.state, e.derived_by
    from quenching.element e where e.kind = 'project'
    and exists (select 1 from quenching.repository r where r.name = e.repository and r.state = 'open');

create or replace view quenching_v1.step as
  select e.repository, e.id, e.name, case when e.owner like '%_@_%' then null else e.owner end as owner,
         e.state, e.due, e.ends as closed, e.derived_by
    from quenching.element e where e.kind = 'step'
    and exists (select 1 from quenching.repository r where r.name = e.repository and r.state = 'open');

create or replace view quenching_v1.activity as
  select e.repository, e.id, e.at, e.kind, e.spec, e.actor, e.via, e.fields, e.team, e.area, e.derived_by
    from quenching.event e
    where exists (select 1 from quenching.repository r where r.name = e.repository and r.state = 'open');

create view quenching_v1.repository as
  select r.name as repository, r.state from quenching.repository r;

insert into quenching.shape (step, writer) values (5, '14.4.1');
