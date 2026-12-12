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


def main():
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
          not any(e.get("t") == "step" and e.get("i", 0) > 1 for e in events) and not have("iw"))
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

    print()
    print("sudo-e2e: all passed" if not failures else f"sudo-e2e: {len(failures)} FAILED")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
