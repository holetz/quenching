-- The claims of the builds: who reserved which spec, and until when. The database writes the times and
-- judges them, so no machine's clock does. `version` is new at every write, and is what a
-- compare-and-swap names: a row deleted and made again never repeats one.
create table quenching.claim (
  repository  text not null references quenching.repository on delete cascade,
  spec        text not null,                 -- the canonical id, as the lease of the git store names it
  holder      text not null,
  label       text,
  stage       text not null,
  minutes     integer not null,              -- what was asked for; `expires` is counted from it
  acquired    timestamptz not null,
  renewed     timestamptz not null,
  expires     timestamptz not null,
  version     text not null,
  primary key (repository, spec)
);

insert into quenching.shape (step, writer) values (2, '14.4.1');
