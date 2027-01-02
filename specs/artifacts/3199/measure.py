#!/usr/bin/env python3
"""BEFORE/AFTER measure of spec 3199. usage: measure.py SRC WORK {setup [large]|run N [batch]|create}
Times: wall_s and cpu_s are apart. cpu_s is user+system of each cq call with every child it waited
on (git, and with a local bare remote also the server side of the push), from os.wait4.
`setup large` grows the store to BIG_SPECS specs and BIG_FINDINGS findings (synthetic).
SRC = tree holding quenching/assets; WORK = empty scratch dir (deleted by the caller).
Env DELAY (s per connection, default 1.0): upload-pack sleeps DELAY; receive-pack sleeps DELAY/2
before the advertisement and DELAY/2 in pre-receive (the window in which writers collide).
SRC is a whole checkout (git archive). turn: an outer flock, to simulate writers waiting. batch: N calls of 50/N ids each (AFTER only; not runnable on the BEFORE code)."""
import concurrent.futures as cf, json, os, secrets, shutil, subprocess, sys, tempfile, time
SRC, WORK = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
CQ = [sys.executable, f"{SRC}/quenching/assets/bin/cq", "specs"]
D = float(os.environ.get("DELAY", "1.0"))
ENV = {**os.environ, "HOME": f"{WORK}/home", "XDG_CACHE_HOME": f"{WORK}/home/cache", "CLAUDECODE": "1",
       "GIT_AUTHOR_NAME": "m", "GIT_AUTHOR_EMAIL": "measure",
       "GIT_COMMITTER_NAME": "m", "GIT_COMMITTER_EMAIL": "measure"}

def sh(*argv, cwd, check=True):
    p = subprocess.run(argv, cwd=cwd, env=ENV, capture_output=True, text=True)
    if check and p.returncode:
        sys.exit(f"{argv}: {p.returncode}\n{p.stdout}\n{p.stderr}")
    return p

def script(path, body):
    with open(path, "w") as f:
        f.write("#!/bin/sh\n" + body)
    os.chmod(path, 0o755)

BIG_SPECS, BIG_OPEN_SPECS, BIG_FINDINGS, BIG_CLOSED = 2500, 200, 5000, 3000

def grow(bare):
    """One parentless commit on the store branch: what it holds plus synthetic specs and findings."""
    git = lambda *a: sh("git", *a, cwd=bare).stdout
    held = [l.split(None, 3) for l in git("ls-tree", "-r", "quenching").splitlines()]
    seed = git("show", "quenching:specs/1.md")
    one = json.loads(git("show", "quenching:" + next(p for *_, p in held if "/_findings/" in p)))
    files = {}
    filler = lambda: "\n".join(" ".join(secrets.token_hex(4) for _ in range(9)) for _ in range(60))
    for i in range(2, BIG_SPECS + 1):
        folder = "specs" if i <= BIG_OPEN_SPECS else "specs/archive"
        files[f"{folder}/{i}.md"] = seed.replace("title: target", f"title: s{i}") + "\n" + filler() + "\n"
    for i in range(BIG_FINDINGS - 50):
        ident = f"20250101-{i:08x}"
        closed = i < BIG_CLOSED
        status = {**one["status"], "state": "dismissed", "reason": "x"} if closed else one["status"]
        files[f"specs/artifacts/_findings{'-closed' if closed else ''}/{ident}.json"] = json.dumps(
            {**one, "id": ident, "title": secrets.token_hex(20), "status": status}, indent=2) + "\n"
    files["specs/.next-id"] = f"{BIG_SPECS + 1}\n"
    out = [b"commit refs/heads/quenching\ncommitter m <measure> 1700000000 +0000\ndata 4\ngrow\n"]
    for mode, _, sha, path in held:
        if path not in files:
            out.append(f"M {mode} {sha} {path}\n".encode())
    for path, text in files.items():
        raw = text.encode()
        out.append(f"M 100644 inline {path}\ndata {len(raw)}\n".encode() + raw + b"\n")
    subprocess.run(["git", "fast-import", "--quiet", "--force"], cwd=bare, env=ENV,
                   input=b"".join(out), check=True)

def setup(large=False):
    os.makedirs(f"{WORK}/home")
    base = f"{WORK}/base"
    sh("git", "init", "-q", "--bare", "-b", "main", f"{base}/remote.git", cwd=WORK)
    sh("git", "clone", "-q", f"{base}/remote.git", f"{base}/clone", cwd=WORK)
    c = f"{base}/clone"
    sh("git", "commit", "-q", "--allow-empty", "-m", "i", cwd=c)
    sh("git", "push", "-q", "origin", "HEAD:main", cwd=c)
    sh(*CQ, "new", "target", "--title", "target", cwd=c)
    sh(*CQ, "push", cwd=c)
    ids = []
    for _ in range(50):
        w = lambda: " ".join(secrets.token_hex(5) for _ in range(4))
        p = sh(*CQ, "finding-new", "--title", w(), "--severity", "low", "--effect", w(),
               "--recommendation", w(), "--stage", "session", "--json", cwd=c)
        ids.append(json.loads(p.stdout)["id"])
    sh(*CQ, "push", cwd=c)
    if large:
        grow(f"{base}/remote.git")
        sh("git", "fetch", "-q", "origin", "+refs/heads/quenching:refs/remotes/origin/quenching", cwd=c)
        sh("git", "gc", "-q", cwd=c)
        sh("git", "gc", "-q", cwd=f"{base}/remote.git")
        sh(*CQ, "findings", "--count", cwd=c)
    with open(f"{base}/ids.json", "w") as f:
        json.dump(ids, f)

def arm(tag):
    """A fresh copy of the base pair, with the delay and the connection log."""
    run = f"{WORK}/{tag}"
    shutil.copytree(f"{WORK}/base", run, symlinks=True)
    c, log = f"{run}/clone", f"{run}/conn.log"
    sh("git", "remote", "set-url", "origin", f"{run}/remote.git", cwd=c)
    script(f"{run}/up", f'echo up >>{log}\nsleep {D}\nexec git-upload-pack "$@"\n')
    script(f"{run}/rp", f'echo rp >>{log}\nsleep {D / 2}\nexec git-receive-pack "$@"\n')
    script(f"{run}/remote.git/hooks/pre-receive", f"sleep {D / 2}\n")
    script(f"{run}/remote.git/hooks/post-receive", f"echo landed >>{log}\n")
    sh("git", "config", "remote.origin.uploadpack", f"{run}/up", cwd=c)
    sh("git", "config", "remote.origin.receivepack", f"{run}/rp", cwd=c)
    with open(f"{run}/ids.json") as f:
        return run, c, log, json.load(f)

def count(log):
    lines = open(log).read().split() if os.path.exists(log) else []
    return {k: lines.count(k) for k in ("up", "rp", "landed")}

def linked(c):
    rows = json.loads(sh(*CQ, "findings", "--json", cwd=c).stdout)["findings"]
    return sum(r["status"]["state"] == "spec" for r in rows)

def run(n, turn, batch=False):
    run_, c, log, ids = arm(f"w{n}{'t' if turn else ''}{'b' if batch else ''}-{secrets.token_hex(2)}")
    spec = "1"
    def one(ident):
        argv = [*CQ, "finding-set", ident, "--spec", spec, "--json"]
        if turn:
            argv = ["flock", f"{c}/.git/turn.lock", *argv]
        t = time.monotonic()
        with tempfile.TemporaryFile("w+") as out, tempfile.TemporaryFile("w+") as err:
            proc = subprocess.Popen(argv, cwd=c, env=ENV, stdout=out, stderr=err, text=True)
            _, status, used = os.wait4(proc.pid, 0)
            proc.returncode = os.waitstatus_to_exitcode(status)
            out.seek(0)
            err.seek(0)
            p = subprocess.CompletedProcess(argv, proc.returncode, out.read(), err.read())
        code = None
        if p.returncode:
            try:
                code = json.loads(p.stdout or p.stderr)["code"]
            except Exception:
                code = (p.stderr or p.stdout)[-200:]
        return time.monotonic() - t, p.returncode, code, used.ru_utime + used.ru_stime
    t = time.monotonic()
    with cf.ThreadPoolExecutor(n) as pool:
        got = list(pool.map(one, [",".join(ids[i::n]) for i in range(n)] if batch else ids))
    wall = time.monotonic() - t
    k = count(log)
    times = sorted(g[0] for g in got)
    fails = [g[2] for g in got if g[1]]
    cpus = sorted(g[3] for g in got)
    print(json.dumps({"writers": n, "turn": turn, "batch": batch, "delay": D, "wall_s": round(wall, 1),
                      "call_median_s": round(times[len(times) // 2], 2), "call_max_s": round(times[-1], 2),
                      "cpu_s": round(sum(cpus), 1), "cpu_call_median_s": round(cpus[len(cpus) // 2], 2),
                      "upload_pack": k["up"], "receive_pack": k["rp"], "landed": k["landed"],
                      "rejected": k["rp"] - k["landed"], "failed_calls": len(fails),
                      "codes": sorted(set(map(str, fails))), "linked": linked(c),
                      "load": os.getloadavg()[0]}), flush=True)

def create():
    run_, c, log, ids = arm("create")
    t = time.monotonic()
    sh(*CQ, "new", "second", "--title", "second", cwd=c)
    after_new = count(log)
    spec = max(int(s) for s in __import__("re").findall(r"(\d+)\.md", sh(
        "git", "ls-tree", "-r", "--name-only", "refs/quenching/pending", cwd=c, check=False).stdout
        or sh("git", "for-each-ref", "--format=%(refname)", cwd=c).stdout) or ["2"])
    sh(*CQ, "finding-set", ids[0], "--spec", str(spec), cwd=c)
    print(json.dumps({"new": after_new, "new_plus_first_link": count(log), "spec": spec,
                      "wall_s": round(time.monotonic() - t, 1),
                      "on_remote": sh("git", "ls-tree", "-r", "--name-only", "quenching",
                                      cwd=f"{run_}/remote.git").stdout.count(f"/{spec}.md")}))

if sys.argv[3] == "setup":
    setup("large" in sys.argv[4:])
elif sys.argv[3] == "create":
    create()
else:
    run(int(sys.argv[4]), "turn" in sys.argv[5:], "batch" in sys.argv[5:])
