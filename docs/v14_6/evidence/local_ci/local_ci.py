"""Run a job of .github/workflows/ci.yml locally (Docker Desktop), step by step.
usage: local_ci.py <pr_number> <job_id> [runner_image]
Emulates: checkout (merge ref of the PR), runner.temp, services (postgres), env, working-directory.
uses: steps other than checkout/setup-python are skipped and reported."""
import json, os, re, subprocess, sys, time, shutil
from pathlib import Path
import yaml

ROOT = Path(r"C:\Users\admin\Documents\FinCyberSim\_ci")
VM = "/run/desktop/mnt/host/c/Users/admin/Documents/FinCyberSim/_ci"  # same path inside runner and Docker VM
pr, job_id = sys.argv[1], sys.argv[2]
image = sys.argv[3] if len(sys.argv) > 3 else "aegis-ci-runner"
ws_name = f"ws-{pr}"
ws = ROOT / ws_name
rt = ROOT / f"rt-{pr}-{job_id}"
log = ROOT / "logs" / f"pr{pr}_{job_id}.log"
def sh(*a, **k):
    return subprocess.run(a, capture_output=True, text=True, encoding="utf-8", errors="replace", **k)

if not ws.exists():
    r = sh("git", "clone", "-q", "https://github.com/McTrafka/aegis-nexus.git", str(ws)); assert r.returncode == 0, r.stderr
sh("git", "-C", str(ws), "fetch", "-q", "https://github.com/McTrafka/aegis-nexus.git", f"+refs/pull/{pr}/merge:refs/remotes/pr/merge", "+refs/tags/*:refs/tags/*")
sh("git", "-C", str(ws), "checkout", "-q", "-f", "--detach", "refs/remotes/pr/merge")
sha = sh("git", "-C", str(ws), "rev-parse", "HEAD").stdout.strip()
base = sh("git", "-C", str(ws), "rev-parse", "HEAD^1").stdout.strip()
if rt.exists(): shutil.rmtree(rt, ignore_errors=True)
rt.mkdir(parents=True)

wf = yaml.safe_load((ws / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
job = wf["jobs"][job_id]
RT = f"{VM}/{rt.name}"; WS = f"{VM}/{ws_name}"
def subst(s):
    s = re.sub(r"\$\{\{\s*github\.event\.pull_request\.base\.sha[^}]*\}\}", base, s)
    for k, v in {"runner.temp": RT, "github.sha": sha, "github.ref": f"refs/pull/{pr}/merge", "github.token": ""}.items():
        s = re.sub(r"\$\{\{\s*" + re.escape(k) + r"\s*\}\}", v, s)
    left = re.findall(r"\$\{\{.*?\}\}", s)
    if left: print("UNRESOLVED expr:", left)
    return s

out = []
def emit(t):
    print(t, flush=True); out.append(t)

for _n in ("aegis-api-0151", "aegis-api-0160", "aegis-api-0161"): sh("docker", "rm", "-f", _n)  # only containers created by these CI jobs
# services
sv = job.get("services", {})
names = []
for n, svc in sv.items():
    cname = f"ci-svc-{pr}-{n}"; names.append(cname)
    sh("docker", "rm", "-f", cname)
    args = ["docker", "run", "-d", "--name", cname]
    for k, v in (svc.get("env") or {}).items(): args += ["-e", f"{k}={v}"]
    for p in svc.get("ports", []): args += ["-p", str(p)]
    args += [svc["image"]]
    r = sh(*args); emit(f"service {n}: {svc['image']} -> rc={r.returncode} {r.stderr.strip()[:200]}")
if names:
    for _ in range(40):
        if sh("docker", "exec", names[0], "pg_isready", "-U", "postgres").returncode == 0: break
        time.sleep(1)

env = {k: subst(str(v)) for k, v in (job.get("env") or {}).items()}
env.update({"CI": "true", "GITHUB_WORKSPACE": WS, "RUNNER_TEMP": RT, "GITHUB_SHA": sha})
steps = []
results = []
script_dir = rt / "steps"; script_dir.mkdir()
for i, st in enumerate(job["steps"]):
    name = st.get("name") or st.get("uses") or f"step {i}"
    if "uses" in st:
        u = st["uses"]
        results.append({"i": i, "name": name, "status": "emulated" if u.startswith(("actions/checkout", "actions/setup-python")) else "SKIPPED(uses)"})
        continue
    cond = str(st.get("if", ""))
    if cond and "failure()" in cond and "always" not in cond:
        pass
    senv = dict(env); senv.update({k: subst(str(v)) for k, v in (st.get("env") or {}).items()})
    wd = st.get("working-directory") or (job.get("defaults", {}).get("run", {}).get("working-directory")) or "."
    body = subst(st["run"])
    wd = subst(wd)
    cdline = wd if wd.startswith("/") else f"{WS}/{wd}"
    if "mktemp" in body: senv["TMPDIR"] = RT  # nested docker mounts need a daemon-visible path
    exports = "\n".join(f"export {k}={json.dumps(v)}" for k, v in senv.items())
    (script_dir / f"{i}.sh").write_text(f"{exports}\ncd {cdline}\n{body}\n", encoding="utf-8", newline="\n")
    steps.append((i, name, cond))

runner = [f"set +e", f"git config --global --add safe.directory '*'", f"git -C {WS} remote set-url origin file://{WS}/.git", f"git -C {WS} config uploadpack.allowAnySHA1InWant true", f"cd {WS}"]
for i, name, cond in steps:
    runner.append(f"""
echo '::group::[{i}] {name.replace("'", "")}'
bash --noprofile --norc -eo pipefail {RT}/steps/{i}.sh
rc=$?
echo "::endgroup:: [{i}] rc=$rc"
echo "STEPRC {i} $rc" >> {RT}/rc.txt
if [ $rc -ne 0 ]; then exit 0; fi""")
(rt / "run.sh").write_text("\n".join(runner), encoding="utf-8", newline="\n")
t0 = time.time()
with open(log, "w", encoding="utf-8") as lf:
    lf.write("\n".join(out) + "\n")
    p = subprocess.Popen(["docker", "run", "--rm", "--network", "host", "-v", "/var/run/docker.sock:/var/run/docker.sock",
        "-v", f"{ws}:{WS}", "-v", f"{rt}:{RT}", "-w", WS, image, "bash", f"{RT}/run.sh"],
        stdout=lf, stderr=subprocess.STDOUT, env={**os.environ, "MSYS_NO_PATHCONV": "1"})
    p.wait()
rcs = {}
if (rt / "rc.txt").exists():
    for l in (rt / "rc.txt").read_text().splitlines():
        _, i, rc = l.split(); rcs[int(i)] = int(rc)
for i, name, cond in steps:
    results.append({"i": i, "name": name, "status": "not run" if i not in rcs else ("passed" if rcs[i] == 0 else f"FAILED rc={rcs[i]}")})
results.sort(key=lambda r: r["i"])
summary = {"pr": pr, "job": job_id, "job_name": job.get("name"), "merge_sha": sha, "base_sha": base, "seconds": round(time.time() - t0), "steps": results}
(ROOT / "logs" / f"pr{pr}_{job_id}.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
for n in names: sh("docker", "rm", "-f", n)
print(json.dumps(summary, indent=1, ensure_ascii=False))
