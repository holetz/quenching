#!/usr/bin/env bash
# Usage: bash lost-answer-repro.sh <repository>. Temporary store and bare remote under /dev/shm/lost-answer; removed at the end.
cd "${1:?repository}" || exit 1
W=/dev/shm/lost-answer; [ -e $W ] && { echo "$W exists"; exit 1; }; trap 'cd /; rm -rf /dev/shm/lost-answer' EXIT
mkdir -p $W/src $W/bin; git archive origin/develop quenching | tar x -C $W/src; cd $W || exit 1
printf '%s\n' '#!/bin/sh' 'G=/usr/bin/git; T=refs/remotes/origin/quenching' 'case " $* " in *" push "*) [ -n "$LOSE" ] || exec $G "$@";; *) exec $G "$@";; esac' 'old=$($G rev-parse -q --verify $T); $G "$@" >/dev/null 2>&1' 'if [ -n "$old" ]; then $G update-ref $T $old; else $G update-ref -d $T; fi' 'echo "fatal: Could not read from remote repository." >&2; exit 128' >bin/git; chmod +x bin/git
q(){ d=$1; shift; (cd $W/$d; env -i PATH=$W/bin:/usr/bin:/bin HOME=$W/home LOSE=$LOSE GIT_{AUTHOR,COMMITTER}_NAME=$d GIT_{AUTHOR,COMMITTER}_EMAIL=$d@x.test python3 -B $W/src/quenching/assets/bin/cq specs "$@"); }
sec(){ echo "$2" | q $1 section 1 Problem --write; }; run(){ q $1 record 1 run --set state=$2; }; B(){ git clone -q r.git b; }; see(){ git --git-dir=r.git show quenching:specs/$1; }; H="--by human-in-context"
new(){ rm -rf r.git a b home; mkdir home; git init -q --bare r.git; git clone -q r.git a; mkdir a/.agents; echo '{"backend":"git"}' >a/.agents/quenching.json; (cd a; git add .; git -c user.name=a -c user.email=a@x.test commit -qm i; git push -q origin HEAD:main); git --git-dir=r.git symbolic-ref HEAD refs/heads/main
printf '## Problem\n\nx\n\n## Outcome\n\nStopped.\n' | q a new f --title F; sec a base; q a record 1 run --set state=continue --set verifier=not-run --set date=2026-12-26; q a push; q a milestone-set r1 --name R1 --due 2027-03-01; q a step-set s1 --name S1 --due 2027-03-01 --add 1 $H; }
s(){ new >/dev/null 2>&1; echo; echo "##### $1"; }
s "a milestone, lost: ends 2027-03-01 (fine)"; LOSE=1 q a milestone-set r1 --due 2027-04-01 --why slip; B; q b milestone-set r1 --due 2027-03-01 --why back; sec a z; q a push; see artifacts/_milestones/r1.json | grep '^  "due"'
s "b step, lost: ends 2027-03-01 (fine)"; LOSE=1 q a step-set s1 --due 2027-04-01 $H; B; q b step-set s1 --due 2027-03-01 $H; sec a z; q a push; see artifacts/_steps/s1.json | grep '^  "due"'
s "c1 run record, lost: want continue, ends blocked"; run a blocked; LOSE=1 q a push; B; run b continue; q b push; q a push; see 1.md | grep ^run
for t in base B; do s "c2/c3 section, B writes '$t': want '$t'"; sec a A; LOSE=1 q a push; B; sec b $t; q b push; q a push; see 1.md | grep -A3 '^## Problem'; done
s "c4 archive move, lost, nobody else wrote: A conflicts with its own text"; LOSE=1 q a promote 1 --to archive --outcome abandoned; q a push; git --git-dir=r.git ls-tree -r --name-only quenching | grep '1.md'
s "p1 no push lost: want continue, ends blocked"; B; run a blocked; run b failed; q b push; run b continue; q b push; q a push; see 1.md | grep ^run
