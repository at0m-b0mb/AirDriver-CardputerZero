"""Inside the container: the privileged run, started and stopped the way the panel does it.

Run by tools/sudo-e2e.sh as an unprivileged user that may use sudo with a
password. It starts the bridge exactly as app/src/core/proc.cpp does (own
process group, the password on stdin then stdin closed, SIGTERM to the group
and to sudo for a stop) and checks what comes back.
"""
import json
import os
import select
import shutil
import signal
import subprocess
import sys
import time

BRIDGE = "/usr/lib/airdriver-cz/run.py"
PYTHON = "/usr/bin/python3"
PASSWORD = os.environ["E2E_PASSWORD"]
SUDO = ["sudo", "-S", "-k", "-p", "", "--", PYTHON, "-I", BRIDGE]
# app/src/core/text.h, sudo_refused(): the words the panel recognises.
REFUSAL_SIGNS = ("incorrect password", "sorry, try again", "a password is required",
                 "is not in the sudoers", "not allowed to execute", "no password was provided",
                 "authentication failure")
failures = []
last_stop = {"step": 0}    # the step that was running when run() sent its stop


def check(what, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + what + ("" if ok or not detail else "\n       " + detail), flush=True)
    if not ok:
        failures.append(what)


def run(argv, password=None, stop_at_step=None, limit=600):
    """Returns (exit code, events, raw stdout, stderr, seconds the stop took)."""
    r_in, w_in = os.pipe()
    r_out, w_out = os.pipe()
    r_err, w_err = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.setpgid(0, 0)
        os.dup2(r_in, 0), os.dup2(w_out, 1), os.dup2(w_err, 2)
        for fd in (r_in, w_in, r_out, w_out, r_err, w_err):
            os.close(fd)
        try:
            os.execvp(argv[0], argv)
        finally:
            os._exit(127)
    for fd in (r_in, w_out, w_err):
        os.close(fd)
    if password is not None:
        os.write(w_in, (password + "\n").encode())
    os.close(w_in)
    out, err, seen = b"", b"", 0
    stopped_at = stop_took = None
    fds = {r_out, r_err}
    deadline = time.monotonic() + limit
    while fds and time.monotonic() < deadline:
        ready, _, _ = select.select(list(fds), [], [], 0.2)
        for fd in ready:
            data = os.read(fd, 65536)
            if not data:
                fds.discard(fd)
            elif fd == r_out:
                out += data
            else:
                err += data
        if stop_at_step is not None and stopped_at is None:
            for line in out.split(b"\n")[seen:-1]:
                seen += 1
                if line.startswith(b"{") and json.loads(line).get("t") == "step" \
                        and json.loads(line).get("i") == stop_at_step:
                    time.sleep(0.4)   # let the step's command get going
                    # A quick step may have ended in that time and the next one
                    # begun. Read what has arrived, so the checks know which
                    # step the stop actually landed in.
                    while select.select([r_out], [], [], 0)[0]:
                        more = os.read(r_out, 65536)
                        if not more:
                            fds.discard(r_out)
                            break
                        out += more
                    last_stop["step"] = max(
                        [json.loads(l).get("i", 0) for l in out.split(b"\n")[:-1]
                         if l.startswith(b"{") and json.loads(l).get("t") == "step"] or [0])
                    for target in (-pid, pid):   # Proc::terminate()
                        try:
                            os.kill(target, signal.SIGTERM)
                        except OSError:
                            pass
                    stopped_at = time.monotonic()
                    break
    if fds:
        os.kill(pid, signal.SIGKILL)
    _, status = os.waitpid(pid, 0)
    if stopped_at is not None:
        stop_took = time.monotonic() - stopped_at
    for fd in (r_out, r_err):
        os.close(fd)
    code = os.waitstatus_to_exitcode(status)
    events = []
    for line in out.decode(errors="replace").splitlines():
        line = line.rstrip("\r")
        if line.startswith("{"):
            events.append(json.loads(line))
    return code, events, out, err.decode(errors="replace"), stop_took


def bridge_processes():
    ps = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout
    return [l for l in ps.splitlines() if BRIDGE in l or l.startswith("apt-get ")]


def have(tool):
    return shutil.which(tool, path="/usr/sbin:/usr/bin:/sbin:/bin") is not None


def packages():
    out = subprocess.run(["dpkg-query", "-W", "-f=${Package} ${db:Status-Abbrev}\n"],
                         capture_output=True, text=True).stdout
    return {l.split()[0] for l in out.splitlines() if l.split()[1:2] and l.split()[1].startswith("ii")}


def as_root(argv, limit=600):
    return subprocess.run(["sudo", "-S", "-k", "-p", "", "--", *argv], input=PASSWORD + "\n",
                          capture_output=True, text=True, timeout=limit)


def ask(*args):
    return json.loads(subprocess.run([PYTHON, "-I", BRIDGE, *args], capture_output=True, text=True).stdout)


STATE = "/var/lib/airdriver-cz"
EXISTING = "/etc/modprobe.d/existing.conf"     # made by sudo-e2e.sh, before anything ran
CREATED = "/etc/modprobe.d/airdriver-blacklist.conf"
TREE = "/usr/src/e2e-driver-1.0"
# What a driver build leaves besides packages, done as root between the two
# pictures the ledger takes: a file created, a setting changed, a source tree.
LEAVE_FILES = f"""
import sys
sys.path.insert(0, "/usr/lib/airdriver-cz")
from airdriver_cz import ledger
ledger.begin("install", "0bda:8812")
open({CREATED!r}, "w").write("blacklist rtw88_8812au\\n")
open({EXISTING!r}, "a").write("options changed by=a-run\\n")
import os
os.makedirs({TREE!r})
open({TREE!r} + "/dkms.conf", "w").write("PACKAGE_NAME=e2e\\n")
ledger.settle()
"""

RULE = "/etc/udev/rules.d/60-airdriver-cz-bluetooth-off-0e8d-7961.rules"
# Turning a combo adapter's Bluetooth half off, as the bridge's own run does
# it: the same plan, the same executor, between the same two pictures. There
# is no adapter in a container, so the adapter is named here instead of found.
BT_OFF = """
import sys
sys.path.insert(0, "/usr/lib/airdriver-cz")
from airdriver.core.detector import Adapter
from airdriver.core.installer import Executor
from airdriver_cz import cli, ledger, plans
w = cli.World(check_internet=False)
a = Adapter(bus="001", device="004", vid="0e8d", pid="7961", description="e2e")
g = plans.bt_off_plan(a, "0e8d:7961", "MediaTek MT7921AU", w.device, bt_ifaces=3,
                      already=False, stuck=True)
assert g.runnable, g.refusals
ledger.begin("btoff", "0e8d:7961")
try:
    ok = Executor(w.sysinfo, dry_run=False, step_timeout=g.step_timeout).run(g.plan, log=lambda s: None)
finally:
    ledger.settle()
sys.exit(0 if ok else 1)
"""


def undo_checks(base, original):
    """A real install, then the undo: the system must be what it was."""
    led = json.loads(open(STATE + "/ledger.json").read())
    added = packages() - base
    check("the ledger holds exactly the packages the runs installed",
          set(led["packages"]) == added and "iw" in added, f"ledger {led['packages']}, added {sorted(added)}")
    check("a package that was there before is not in the ledger",
          not ({"sudo", "python3", "procps"} & set(led["packages"])))
    st = os.stat(STATE + "/ledger.json")
    check("the ledger is root's and readable without root", st.st_uid == 0 and (st.st_mode & 0o777) == 0o644)

    r = as_root([PYTHON, "-I", "-c", LEAVE_FILES])
    check("a run's files, changed setting and source tree are pictured", r.returncode == 0, r.stderr[-300:])
    led = json.loads(open(STATE + "/ledger.json").read())
    check("the created file and tree are in the ledger, the changed setting with its old text",
          CREATED in led["files"] and TREE in led["dirs"] and EXISTING in led["config"],
          json.dumps({k: led[k] for k in ("files", "dirs")}) + str(list(led["config"])))
    r = as_root([PYTHON, "-I", "-c", BT_OFF])
    check("the Bluetooth-off plan runs as root and writes its one rule",
          r.returncode == 0 and os.path.isfile(RULE), r.stderr[-300:])
    rule = open(RULE).read() if os.path.isfile(RULE) else ""
    live = [ln for ln in rule.splitlines() if ln and not ln.startswith("#")]
    check("the rule is one line, for that adapter's Bluetooth interfaces only",
          len(live) == 1 and 'ATTRS{idVendor}=="0e8d"' in live[0] and 'ATTRS{idProduct}=="7961"' in live[0]
          and 'ATTR{bInterfaceClass}=="e0"' in live[0] and 'ATTR{authorized}="0"' in live[0], rule[-300:])
    st = os.stat(RULE) if os.path.isfile(RULE) else None
    check("the rule is root's and not writable by anyone else",
          st is not None and st.st_uid == 0 and not (st.st_mode & 0o022), oct(st.st_mode) if st else "missing")
    led = json.loads(open(STATE + "/ledger.json").read())
    check("the rule is in the ledger as a created file", RULE in led["files"] and RULE not in led["config"],
          str(led["files"]))
    check("the purge script parses",
          subprocess.run(["sh", "-n", STATE + "/undo.sh"], capture_output=True).returncode == 0)
    check("the purge script would delete the rule", f"rm -f -- {RULE}" in open(STATE + "/undo.sh").read())

    snap = ask("snapshot", "--no-internet")
    check("the panel is told how much was added",
          snap["added"]["packages"] == len(added) and snap["added"]["files"] == 3
          and snap["added"]["config"] == 1 and snap["added"]["lasting"], str(snap["added"]))

    plan = ask("plan", "restore")
    titles = " | ".join(s["title"] for s in plan["steps"])
    purge = " ".join(s["cmd"] for s in plan["steps"] if "apt-get purge" in s["cmd"])
    check("the undo plan, asked without root, names what goes",
          plan["runnable"] and " iw " in purge + " " and CREATED in titles and TREE in titles
          and EXISTING in titles and RULE in titles, titles[:600])
    check("a link a package made for itself is not listed as AirDriver's file",
          "regulatory.db" not in titles, titles[:400])
    code, events, _, err, _ = run(SUDO + ["run", "restore", "--expect", "0" * 16], password=PASSWORD)
    check("an undo that is not the reviewed one is refused and removes nothing",
          (events[-1] if events else {}).get("code") == "plan_changed" and have("iw"))
    code, events, _, err, _ = run(SUDO + ["run", "restore", "--expect", plan["digest"]], password=PASSWORD)
    end = events[-1] if events else {}
    check("the undo runs to the end", code == 0 and end.get("ok") is True,
          f"exit {code}, last event {end}, stderr {err[-300:]!r}")
    check("the tools it installed are gone", not have("iw") and not have("aireplay-ng"))
    now = packages()
    check("the installed packages are exactly what they were before AirDriver",
          now == base, f"extra {sorted(now - base)}, missing {sorted(base - now)}")
    check("the file and the tree it created are gone",
          not os.path.exists(CREATED) and not os.path.exists(TREE))
    check("the Bluetooth-off rule is gone", not os.path.exists(RULE))
    check("the setting it changed is back as it was", open(EXISTING).read() == original)
    check("AirDriver's own records are gone", not os.path.exists(STATE))
    check("the undo says nothing is left", end.get("left", {}).get("lasting") is False, str(end))
    check("afterwards there is nothing to undo", not ask("plan", "restore")["runnable"])
    check("and the panel is told nothing is added", not ask("snapshot", "--no-internet")["added"]["lasting"])


def purge_checks(base, original):
    """The package's purge, with things added and no undo run first."""
    plan = ask("plan", "tools")
    code, events, _, err, _ = run(SUDO + ["run", "tools", "--expect", plan["digest"]], password=PASSWORD)
    r = as_root([PYTHON, "-I", "-c", LEAVE_FILES])
    r2 = as_root([PYTHON, "-I", "-c", BT_OFF])
    check("things are added again for the purge", code == 0 and r.returncode == 0 and have("iw")
          and os.path.exists(CREATED) and r2.returncode == 0 and os.path.exists(RULE),
          err[-200:] + r.stderr[-200:] + r2.stderr[-200:])
    r = as_root(["sh", "/src/app/packaging/postrm", "purge"])
    check("the purge script runs clean", r.returncode == 0, r.stderr[-300:])
    check("purge deletes the file and the tree AirDriver created",
          not os.path.exists(CREATED) and not os.path.exists(TREE))
    check("purge deletes the Bluetooth-off rule", not os.path.exists(RULE))
    check("purge puts the changed setting back", open(EXISTING).read() == original)
    check("purge removes AirDriver's records", not os.path.exists(STATE))
    check("purge names the packages it cannot remove and how to",
          "apt-get purge" in r.stdout and "iw" in r.stdout, r.stdout[-300:])
    names = [w for line in r.stdout.splitlines() if "apt-get purge" in line
             for w in line.split("apt-get purge", 1)[1].split()]
    r = as_root(["apt-get", "purge", "-y", *names]) if names else None
    check("that command leaves the packages exactly as before AirDriver",
          r is not None and r.returncode == 0 and packages() == base,
          f"extra {sorted(packages() - base)}")


def main():
    base = packages()
    original = open(EXISTING).read()
    plan = json.loads(subprocess.run([PYTHON, "-I", BRIDGE, "plan", "tools"],
                                     capture_output=True, text=True).stdout)
    digest = plan["digest"]
    check("the tools plan is runnable here and has a digest",
          plan["runnable"] and len(plan["steps"]) == 2 and len(digest) == 16, json.dumps(plan)[:300])
    tools = ["run", "tools", "--expect", digest]

    # The panel's probe: only a NOPASSWD rule may skip the password step.
    code, _, _, err, _ = run(["sudo", "-n", "-k", "true"])
    check("the passwordless probe fails for a user who needs a password",
          code != 0 and "a password is required" in err, err)
    subprocess.run(["sudo", "-S", "-v"], input=PASSWORD + "\n", text=True, capture_output=True)
    cached = subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0
    code, _, _, err, _ = run(["sudo", "-n", "-k", "true"])
    check("a cached sudo ticket does not pass the probe"
          + ("" if cached else " (no ticket could be cached here, so this proves less)"), code != 0, err)
    subprocess.run(["sudo", "-k"], capture_output=True)

    # A wrong password: sudo says so in words the panel recognises, nothing runs.
    began = time.monotonic()
    code, events, _, err, _ = run(SUDO + tools, password="not the password")
    check("a wrong password is refused in words the panel recognises",
          code != 0 and any(s in err.lower() for s in REFUSAL_SIGNS), err)
    check("a wrong password runs nothing", not events and not have("iw"), str(events)[:200])
    check("a wrong password is answered within ten seconds", time.monotonic() - began < 10)

    # Not the plan that was reviewed: refused before anything runs.
    code, events, _, err, _ = run(SUDO + ["run", "tools", "--expect", "0" * 16], password=PASSWORD)
    check("a run whose plan is not the reviewed one is refused",
          code == 4 and len(events) == 1 and events[0].get("code") == "plan_changed", str(events)[:300] + err)

    # Stop during the optional first step: the run ends there.
    code, events, _, err, took = run(SUDO + tools, password=PASSWORD, stop_at_step=1)
    end = events[-1] if events else {}
    check("stopping in an optional step ends the run as stopped",
          end.get("t") == "end" and end.get("code") == "stopped" and code == 130,
          f"exit {code}, last event {end}, stderr {err[-200:]!r}")
    check("no later step starts after a stop",
          not any(e.get("t") == "step" and e.get("i", 0) > last_stop["step"] for e in events),
          f"stopped in step {last_stop['step']}, steps seen {[e.get('i') for e in events if e.get('t') == 'step']}")
    check("a stop is answered within ten seconds", took is not None and took < 10, f"{took}")
    time.sleep(0.5)
    check("a stop leaves no bridge or apt process behind", not bridge_processes(), str(bridge_processes()))

    # Stop during the install itself, then recover the way the result says to.
    code, events, _, err, took = run(SUDO + tools, password=PASSWORD, stop_at_step=2)
    end = events[-1] if events else {}
    check("stopping in the install step ends the run as stopped",
          end.get("code") == "stopped" and code == 130, f"exit {code}, last event {end}")
    check("the stopped result says how to recover", "dpkg --configure -a" in end.get("message", ""))
    time.sleep(0.5)
    check("that stop leaves no bridge or apt process behind", not bridge_processes(), str(bridge_processes()))
    fix = subprocess.run(["sudo", "-S", "-k", "-p", "", "dpkg", "--configure", "-a"],
                         input=PASSWORD + "\n", text=True, capture_output=True)
    check("'sudo dpkg --configure -a' succeeds after a stopped install", fix.returncode == 0, fix.stderr[-300:])

    # The whole run with the right password. The plan may have changed (a stop
    # can leave one tool installed), so it is reviewed again, as a person would.
    plan = json.loads(subprocess.run([PYTHON, "-I", BRIDGE, "plan", "tools"],
                                     capture_output=True, text=True).stdout)
    if plan["runnable"]:
        code, events, raw, err, _ = run(SUDO + ["run", "tools", "--expect", plan["digest"]], password=PASSWORD)
        end = events[-1] if events else {}
        check("the run completes with the right password",
              code == 0 and end.get("t") == "end" and end.get("ok") is True,
              f"exit {code}, last event {end}, stderr {err[-300:]!r}")
        check("every line the run printed is one JSON event",
              all(l.rstrip(b"\r").startswith(b"{") for l in raw.splitlines() if l.strip()))
        print("     (sudo wrote CRLF line endings: %s)" % ("yes" if b"\r\n" in raw else "no"))
    check("the tools are installed afterwards", have("iw") and have("aireplay-ng"))
    plan = json.loads(subprocess.run([PYTHON, "-I", BRIDGE, "plan", "tools"],
                                     capture_output=True, text=True).stdout)
    check("with nothing missing there is nothing to run", not plan["runnable"])

    # A restart: reviewed like any plan. A container cannot restart, so what
    # is proven here is the consent and that nothing is left half recorded.
    plan = ask("plan", "restart")
    check("the restart plan, asked without root, is one step",
          plan["runnable"] and [s["cmd"] for s in plan["steps"]] == ["systemctl reboot"], json.dumps(plan)[:300])
    code, events, _, err, _ = run(SUDO + ["run", "restart", "--expect", "0" * 16], password=PASSWORD)
    check("a restart that is not the reviewed one is refused",
          (events[-1] if events else {}).get("code") == "plan_changed", str(events[-1:]))
    code, events, _, err, _ = run(SUDO + ["run", "restart", "--expect", plan["digest"]], password=PASSWORD)
    end = events[-1] if events else {}
    check("a restart that cannot happen says so instead of Done",
          end.get("t") == "end" and end.get("ok") is False, f"exit {code}, {end}, {err[-200:]!r}")
    check("a restart leaves no half-recorded run behind", not os.path.exists(STATE + "/pending.json"))

    undo_checks(base, original)
    purge_checks(base, original)

    print()
    print("sudo-e2e: all passed" if not failures else f"sudo-e2e: {len(failures)} FAILED")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
