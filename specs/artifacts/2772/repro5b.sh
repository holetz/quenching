#!/usr/bin/env bash
# usage: repro.sh <path to cq> ; the five cases of spec 2772 through the real CLI, bare origin, git store
set -u
CQ=$(realpath "$1"); T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
export QUENCHING_USER_CONFIG=$T/none.json
unset QUENCHING_ACTOR; export XDG_CACHE_HOME=$T/cache
q(){ python3 "$CQ" "$@"; }
fresh(){ # $1 = shared.git json, builds main+develop
  rm -rf "$T/o.git" "$T/r"; git init -q --bare -b main "$T/o.git"; git init -q -b main "$T/r"; cd "$T/r"
  git config user.email t@example.com; git config user.name T; git config commit.gpgsign false
  git config core.hooksPath "$T/nohooks"; git remote add origin "$T/o.git"; mkdir .agents
  printf '{"backend":"git","specs":{"release":{"publish":true}},"shared":{"git":%s}}\n' "$1" > .agents/quenching.json
  echo seed > README.md; echo '# Changelog' > CHANGELOG.md; git add -A; git commit -qm init; git branch develop; git push -q origin main develop; }
SEL='{"integrationBranch":"develop","releaseBranch":"main","promotion":"selective"}'
new(){ q specs new "$1" --title "$2" --json <<<$'## Problem\n\nx' | python3 -c 'import json,sys;d=json.load(sys.stdin);print(d.get("id") or d["spec"])'; }
work(){ # spec file content
  git checkout -q develop; git checkout -q -B "plan/$1-x"; echo "$3" > "$2"; git add "$2"; git commit -qm "plan/$1-x: 1.1 work"
  SHA=$(git rev-parse HEAD); git checkout -q develop; git merge -q --no-ff -m "Merge pull request #1 from owner/plan/$1-x" "plan/$1-x"; git push -q origin develop; }
copy(){ git checkout -q main; git cherry-pick -x "$1" >/dev/null; git push -q origin main; }
back(){ git checkout -q develop; git merge -q --no-ff -m "Merge branch 'main' into develop" main; git push -q origin develop; }
tag(){ git tag -a "$1" -m "$1" main; git push -q origin "$1"; }
show(){ echo "\$ cq $*"; q "$@" 2>&1; echo "exit $?"; }
sig(){ q git release status "$@" --json 2>/dev/null | python3 -c '
import json,sys
d=json.load(sys.stdin); s={x["name"]:x["signal"] for x in d["stages"]}
p=s["promote"]; u=s["publish"]
print("json: next=%s waiting=%s reverted=%s unreleased=%s | tag=%s commitsAfter=%s unstamped=%s"%(d["next"],p.get("waiting"),p.get("reverted","<absent>"),p.get("unreleased"),u["tag"],u["commitsAfter"],u["unstamped"]))'; }

echo "== case 5: the same, reverted by the merge commit (git revert -m 1, GitHub Revert button), the other copied to main"
fresh "$SEL"; A=$(new one "One"); B=$(new two "Two"); R=$(new rel "Release 2026-12-22 — 1")
q specs epic add $R $A >/dev/null 2>&1 || q specs link add $R $A || echo "link failed"
q specs epic add $R $B >/dev/null 2>&1 || q specs link add $R $B || echo "link failed"
work $A a.txt 1; SA=$SHA; MA=$(git rev-parse HEAD); work $B b.txt 1; SB=$SHA
git revert --no-edit -m 1 $MA >/dev/null; git push -q origin develop; copy $SB
echo "members: reverted=$A copied=$B release=$R"; echo "a.txt on main: $(git cat-file -e origin/main:a.txt 2>/dev/null && echo yes || echo no)"
show git release status --spec $R; sig --spec $R
echo "-- both stamped by mistake"; for s in $A $B; do q specs record $s released --set date=2026-12-22 >/dev/null || echo "record failed"; done
show git release status --spec $R; sig --spec $R
