-- A repository is its name, and two names that differ in case alone are one. `cq` asks before it
-- registers, but two `prepare` at the same moment both ask before either writes: the database refuses
-- the second. A database that already holds such a pair is refused whole and left as it is.
do $$
declare
  twins  text;
begin
  select string_agg(g.names, '; ') into twins
    from (select string_agg('`' || r.name || '`', ' and ' order by r.name) as names
            from quenching.repository r group by lower(r.name) having count(*) > 1) g;
  if twins is not null then
    raise exception 'the database holds repositories that differ in case alone (%); rename all but one', twins;
  end if;
end $$;

create unique index repository_name_lower on quenching.repository (lower(name));

insert into quenching.shape (step, writer) values (4, '14.4.1');
