-- A member written as `<owner>/<repo>#<id>` is read from the open repository of that name in this database,
-- as one of its own repository is. The columns stay, so the grants of a reader stay too.
create or replace view quenching_v1.composition as
  select l.repository, l.spec, l.position, l.target as member, l.label, l.wave, m.phase as member_phase,
         m.stage as member_stage, m.records ->> 'outcome' as member_outcome, s.derived_by
    from quenching.spec_link l
    join quenching.spec s on s.repository = l.repository and s.id = l.spec
    left join quenching.repository o on l.target ~ '^[^#]+#[0-9]{1,9}$'
      and lower(o.name) = lower(split_part(l.target, '#', 1)) and o.state = 'open'
    left join quenching.spec m on m.repository = case when l.target ~ '^[0-9]{1,9}$' then l.repository else o.name end
      and m.id = case when l.target ~ '^([^#]+#)?[0-9]{1,9}$' then substring(l.target from '[0-9]+$')::integer end
    where l.kind = 'member'
    and exists (select 1 from quenching.repository r where r.name = l.repository and r.state = 'open');

insert into quenching.shape (step, writer) values (6, '14.4.1');
