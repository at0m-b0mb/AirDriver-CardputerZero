"""What AirDriver has added to this system, so it can all be taken away again.

A driver install changes a system in a handful of places: it installs
packages, registers DKMS drivers, creates files (a modprobe blacklist, built
modules, source trees), edits configuration, and loads modules. None of that
can be worked out afterwards from a chipset name. So every run that changes
something is bracketed by two pictures of those places, and the difference is
written here, in a root-owned file the unprivileged panel can read.

Undo is then exact: it removes what is in this ledger and nothing else. A
package that was already installed before AirDriver ran is never in it, so it
is never removed; a file AirDriver did not create is never deleted.

Three files, all in the state directory (default /var/lib/airdriver-cz):

  ledger.json   what has been added so far, over every run
  pending.json  the picture taken before a run that has not finished: if a
                run is killed, the next one settles the difference
  undo.sh       the part of the undo that a package purge can do by itself
                (everything except removing other packages, which dpkg cannot
                do while it is running)
"""

from __future__ import annotations

import base64
import datetime
import json
import os
import re
import shlex
import subprocess
import tempfile
from dataclasses import dataclass, field
from typing import Callable, Optional

from .kmod import valid_module

DEFAULT_STATE = "/var/lib/airdriver-cz"
STATE_ENV = "AIRDRIVER_CZ_STATE"
VERSION = 1

#: Directories whose every file is pictured.
CONFIG_DIRS = ("/etc/modprobe.d", "/etc/modules-load.d", "/etc/udev/rules.d")
#: Directories whose immediate entries are pictured (a DKMS tree, a source tree).
TOP_DIRS = ("/usr/src", "/var/lib/dkms")
#: A configuration file larger than this is not kept for putting back.
MAX_CONFIG = 64 * 1024

_PKG = re.compile(r"^[a-z0-9][a-z0-9+.-]{1,127}$")
_DKMS = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}/[A-Za-z0-9][A-Za-z0-9._+~:-]{0,63}$")
_BAD_PATH = re.compile(r"[\x00-\x1f\x7f]")


def state_dir() -> str:
    return os.environ.get(STATE_ENV, DEFAULT_STATE)


def _release() -> str:
    return os.uname().release


def tree_roots(release: Optional[str] = None) -> tuple:
    """Directories pictured file by file. /lib is a link to /usr/lib on a
    merged system, and dpkg knows files by the /usr/lib name."""
    rel = release or _release()
    out = []
    for p in ("/lib/firmware", f"/lib/modules/{rel}"):
        real = os.path.realpath(p)
        if real not in out:
            out.append(real)
    return tuple(out)


def allowed_file(path: str) -> bool:
    """A path undo may delete or rewrite: absolute, plain, and strictly inside
    one of the places a driver install writes to."""
    if not isinstance(path, str) or not path.startswith("/") or _BAD_PATH.search(path):
        return False
    if os.path.normpath(path) != path:
        return False
    roots = ("/etc/modprobe.d/", "/etc/modules-load.d/", "/etc/udev/rules.d/",
             "/lib/firmware/", "/usr/lib/firmware/",
             "/lib/modules/", "/usr/lib/modules/")
    return any(path.startswith(r) and len(path) > len(r) for r in roots)


def allowed_dir(path: str) -> bool:
    """A directory undo may remove whole: exactly one level inside a source or
    DKMS tree, never the tree itself."""
    if not isinstance(path, str) or _BAD_PATH.search(path) or os.path.normpath(path) != path:
        return False
    for root in TOP_DIRS:
        if os.path.dirname(path) == root and os.path.basename(path) not in ("", ".", ".."):
            return True
    return False


# --------------------------------------------------------------------------- #
# the picture                                                                 #
# --------------------------------------------------------------------------- #
@dataclass
class Picture:
    packages: dict = field(default_factory=dict)   # name -> version
    dkms: list = field(default_factory=list)       # "name/version"
    modules: list = field(default_factory=list)    # loaded module names
    files: list = field(default_factory=list)      # every file in the pictured trees
    dirs: list = field(default_factory=list)       # immediate entries of TOP_DIRS
    config: dict = field(default_factory=dict)     # path -> base64 of its bytes

    def to_json(self) -> dict:
        return {"packages": self.packages, "dkms": self.dkms, "modules": self.modules,
                "files": self.files, "dirs": self.dirs, "config": self.config}

    @classmethod
    def from_json(cls, raw: dict) -> "Picture":
        def strs(v):
            return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []

        def smap(v):
            return ({k: x for k, x in v.items() if isinstance(k, str) and isinstance(x, str)}
                    if isinstance(v, dict) else {})
        return cls(packages=smap(raw.get("packages")), dkms=strs(raw.get("dkms")),
                   modules=strs(raw.get("modules")), files=strs(raw.get("files")),
                   dirs=strs(raw.get("dirs")), config=smap(raw.get("config")))


def installed_packages() -> dict:
    try:
        out = subprocess.run(["dpkg-query", "-W", "-f=${Package}\t${Version}\t${db:Status-Abbrev}\n"],
                             capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    pk = {}
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and parts[2].startswith("ii"):
            pk[parts[0]] = parts[1]
    return pk


def dkms_entries(root: str = "/var/lib/dkms") -> list:
    out = []
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return out
    for name in names:
        d = os.path.join(root, name)
        if not os.path.isdir(d) or os.path.islink(d):
            continue
        try:
            versions = sorted(os.listdir(d))
        except OSError:
            continue
        for v in versions:
            p = os.path.join(d, v)
            if os.path.isdir(p) and not os.path.islink(p) and v != "source":
                out.append(f"{name}/{v}")
    return out


def loaded_modules(path: str = "/proc/modules") -> list:
    try:
        return sorted({line.split()[0] for line in open(path) if line.strip()})
    except OSError:
        return []


def _walk(root: str) -> list:
    out = []
    for base, _dirs, names in os.walk(root, followlinks=False):
        for n in names:
            out.append(os.path.join(base, n))
    return out


def _depmod_output(path: str, release: str) -> bool:
    """depmod rewrites these on every run; they are an index, not an addition."""
    mods = os.path.realpath(f"/lib/modules/{release}")
    return os.path.dirname(path) == mods and os.path.basename(path).startswith("modules.")


def take(release: Optional[str] = None) -> Picture:
    rel = release or _release()
    pic = Picture(packages=installed_packages(), dkms=dkms_entries(), modules=loaded_modules())
    files = []
    for root in tree_roots(rel):
        files.extend(p for p in _walk(root) if not _depmod_output(p, rel))
    for d in CONFIG_DIRS:
        for p in _walk(d):
            files.append(p)
            try:
                if os.path.isfile(p) and not os.path.islink(p) and os.path.getsize(p) <= MAX_CONFIG:
                    pic.config[p] = base64.b64encode(open(p, "rb").read()).decode()
            except OSError:
                pass
    pic.files = sorted(set(files))
    dirs = []
    for root in TOP_DIRS:
        try:
            dirs.extend(os.path.join(root, n) for n in os.listdir(root))
        except OSError:
            pass
    pic.dirs = sorted(dirs)
    return pic


def dpkg_owned(paths: list) -> set:
    """The paths, of those given, that belong to an installed package. dpkg
    removes those itself when the package goes; they are not ours to delete."""
    owned = set()
    for p in paths:
        # A link into /etc/alternatives is a package's doing (update-alternatives
        # made it in a maintainer script) though dpkg does not list it: it goes
        # when that package goes, and deleting it under an installed package
        # would break the package.
        try:
            if os.path.islink(p) and os.readlink(p).startswith("/etc/alternatives/"):
                owned.add(p)
        except OSError:
            pass
    for i in range(0, len(paths), 100):
        chunk = paths[i:i + 100]
        # dpkg knows merged-/usr files by their /usr/lib name and older ones by /lib.
        asked = {}
        for p in chunk:
            asked[p] = p
            if p.startswith("/usr/lib/"):
                asked[p[4:]] = p
            elif p.startswith("/lib/"):
                asked["/usr" + p] = p
        try:
            out = subprocess.run(["dpkg-query", "-S", "--", *asked], capture_output=True,
                                 text=True, timeout=120).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        for line in out.splitlines():
            _pkg, _, path = line.partition(": ")
            path = path.strip()
            if path in asked:
                owned.add(asked[path])
    return owned


# --------------------------------------------------------------------------- #
# the ledger                                                                  #
# --------------------------------------------------------------------------- #
@dataclass
class Ledger:
    packages: list = field(default_factory=list)   # installed by a run, not there before
    upgraded: list = field(default_factory=list)   # [name, old, new]: stay as they are
    dkms: list = field(default_factory=list)
    modules: list = field(default_factory=list)    # loaded by a run (gone at the next boot anyway)
    files: list = field(default_factory=list)      # created, and not owned by a package
    dirs: list = field(default_factory=list)       # created source / DKMS trees
    config: dict = field(default_factory=dict)     # path -> base64 of what it held before
    runs: list = field(default_factory=list)       # [{"at", "kind", "target"}]
    interrupted: bool = False                      # part of this came from a run that was killed

    def empty(self) -> bool:
        return not (self.packages or self.dkms or self.files or self.dirs or self.config
                    or self.modules)

    def lasting(self) -> bool:
        """Anything a restart would not clear."""
        return bool(self.packages or self.dkms or self.files or self.dirs or self.config)

    def to_json(self) -> dict:
        return {"version": VERSION, "packages": self.packages, "upgraded": self.upgraded,
                "dkms": self.dkms, "modules": self.modules, "files": self.files,
                "dirs": self.dirs, "config": self.config, "runs": self.runs,
                "interrupted": self.interrupted}

    @classmethod
    def from_json(cls, raw) -> "Ledger":
        """Read a ledger, keeping only entries that are what they should be.
        The file is root's, but undo deletes what it names, so it is checked
        anyway: a name that is not a package name, a path outside the places a
        driver install writes to, is dropped here and never reaches a command."""
        led = cls()
        if not isinstance(raw, dict):
            return led

        def strs(key):
            v = raw.get(key)
            return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []
        led.packages = sorted({p for p in strs("packages") if _PKG.match(p)})
        led.dkms = sorted({d for d in strs("dkms") if _DKMS.match(d) and ".." not in d})
        led.modules = sorted({m for m in strs("modules") if valid_module(m)})
        led.files = sorted({f for f in strs("files") if allowed_file(f)})
        led.dirs = sorted({d for d in strs("dirs") if allowed_dir(d)})
        cfg = raw.get("config")
        if isinstance(cfg, dict):
            for path, b64 in sorted(cfg.items()):
                if (allowed_file(path) and path.startswith("/etc/") and isinstance(b64, str)
                        and len(b64) <= MAX_CONFIG * 2):
                    try:
                        base64.b64decode(b64, validate=True)
                    except ValueError:
                        continue
                    led.config[path] = b64
        up = raw.get("upgraded")
        if isinstance(up, list):
            for item in up:
                if (isinstance(item, list) and len(item) == 3
                        and all(isinstance(x, str) for x in item) and _PKG.match(item[0])):
                    led.upgraded.append([item[0], item[1][:64], item[2][:64]])
        runs = raw.get("runs")
        if isinstance(runs, list):
            for r in runs[-50:]:
                if isinstance(r, dict):
                    led.runs.append({"at": str(r.get("at", ""))[:32], "kind": str(r.get("kind", ""))[:16],
                                     "target": str(r.get("target", ""))[:64]})
        led.interrupted = bool(raw.get("interrupted", False))
        return led


def difference(before: Picture, after: Picture, *, owned: Callable[[list], set] = dpkg_owned) -> Ledger:
    """What appeared between two pictures."""
    led = Ledger()
    led.packages = sorted(p for p in after.packages if p not in before.packages and _PKG.match(p))
    led.upgraded = sorted([p, before.packages[p], after.packages[p]] for p in after.packages
                          if p in before.packages and before.packages[p] != after.packages[p]
                          and _PKG.match(p))
    led.dkms = sorted(d for d in set(after.dkms) - set(before.dkms) if _DKMS.match(d))
    led.modules = sorted(m for m in set(after.modules) - set(before.modules) if valid_module(m))
    new_files = sorted(f for f in set(after.files) - set(before.files) if allowed_file(f))
    new_dirs = sorted(d for d in set(after.dirs) - set(before.dirs) if allowed_dir(d))
    mine = owned(new_files + new_dirs) if (new_files or new_dirs) else set()
    led.files = [f for f in new_files if f not in mine]
    led.dirs = [d for d in new_dirs if d not in mine]
    for path, b64 in sorted(before.config.items()):
        if after.config.get(path) != b64 and allowed_file(path):
            # changed, or deleted: what it held before is what undo puts back
            led.config[path] = b64
    return led


def merge(into: Ledger, new: Ledger) -> Ledger:
    out = Ledger()
    out.packages = sorted(set(into.packages) | set(new.packages))
    out.dkms = sorted(set(into.dkms) | set(new.dkms))
    out.modules = sorted(set(into.modules) | set(new.modules))
    out.files = sorted(set(into.files) | set(new.files))
    out.dirs = sorted(set(into.dirs) | set(new.dirs))
    seen = {u[0] for u in into.upgraded}
    out.upgraded = list(into.upgraded) + [u for u in new.upgraded if u[0] not in seen]
    # The first picture of a file is the one from before AirDriver touched it.
    # A file AirDriver itself created has no "before": undo deletes it.
    out.config = dict(new.config)
    out.config.update(into.config)
    for path in list(out.config):
        if path in out.files:
            del out.config[path]
    out.runs = (into.runs + new.runs)[-50:]
    out.interrupted = into.interrupted or new.interrupted
    return out


# --------------------------------------------------------------------------- #
# files                                                                       #
# --------------------------------------------------------------------------- #
def _path(name: str, state: Optional[str] = None) -> str:
    return os.path.join(state or state_dir(), name)


def _read_json(path: str):
    try:
        return json.loads(open(path).read())
    except (OSError, ValueError):
        return None


def _write(path: str, text: str, mode: int) -> None:
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp.")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load(state: Optional[str] = None) -> Ledger:
    return Ledger.from_json(_read_json(_path("ledger.json", state)))


def pending(state: Optional[str] = None) -> Optional[tuple]:
    """(picture, meta) of a run that began and has not been settled."""
    raw = _read_json(_path("pending.json", state))
    if not isinstance(raw, dict) or not isinstance(raw.get("before"), dict):
        return None
    meta = raw.get("meta") if isinstance(raw.get("meta"), dict) else {}
    return Picture.from_json(raw["before"]), meta


def effective(state: Optional[str] = None, *, now: Callable[[], Picture] = take,
              owned: Callable[[list], set] = dpkg_owned, interrupted: bool = True) -> Ledger:
    """The ledger as it will be once any unsettled run is settled. The panel
    asks without root and the run asks as root; both must see the same thing.
    Seen from outside a run, an unsettled picture means the run was killed."""
    led = load(state)
    pend = pending(state)
    if pend is None:
        return led
    before, meta = pend
    extra = difference(before, now(), owned=owned)
    extra.runs = [_run_entry(meta)]
    extra.interrupted = interrupted and not extra.empty()
    return merge(led, extra)


def _run_entry(meta: dict) -> dict:
    return {"at": str(meta.get("at", ""))[:32], "kind": str(meta.get("kind", ""))[:16],
            "target": str(meta.get("target", "") or "")[:64]}


def begin(kind: str, target: Optional[str], state: Optional[str] = None, *,
          now: Callable[[], Picture] = take, owned: Callable[[list], set] = dpkg_owned) -> Picture:
    """Before a run changes anything: settle any killed run, then take and
    keep the picture this run will be measured against."""
    settle(state, now=now, owned=owned, interrupted=True)
    before = now()
    meta = {"at": datetime.datetime.now().replace(microsecond=0).isoformat(),
            "kind": kind, "target": target or ""}
    _write(_path("pending.json", state),
           json.dumps({"version": VERSION, "meta": meta, "before": before.to_json()}), 0o644)
    return before


def settle(state: Optional[str] = None, *, now: Callable[[], Picture] = take,
           owned: Callable[[list], set] = dpkg_owned, interrupted: bool = False) -> Ledger:
    """Write down what the unsettled run added. Called by the run itself when
    it ends, however it ends; and with `interrupted` by the next run, for one
    that was killed before it could."""
    led = effective(state, now=now, owned=owned, interrupted=interrupted)
    if pending(state) is not None:
        save(led, state)
        try:
            os.unlink(_path("pending.json", state))
        except OSError:
            pass
    return led


def save(led: Ledger, state: Optional[str] = None, *, owned: Callable[[list], set] = dpkg_owned) -> None:
    if led.empty() and not led.upgraded:
        forget(state, keep_proofs=True)
        return
    _write(_path("ledger.json", state), json.dumps(led.to_json(), indent=1, sort_keys=True), 0o644)
    _write(_path("undo.sh", state), undo_script(led, owned=owned), 0o755)


def forget(state: Optional[str] = None, *, keep_proofs: bool = False) -> None:
    """Remove AirDriver's own records. With nothing left, the directory goes too."""
    d = state or state_dir()
    names = ["ledger.json", "pending.json", "undo.sh"] + ([] if keep_proofs else ["proofs.json"])
    for n in names:
        try:
            os.unlink(os.path.join(d, n))
        except OSError:
            pass
    try:
        os.rmdir(d)          # only if empty
    except OSError:
        pass


# --------------------------------------------------------------------------- #
# what is still there                                                         #
# --------------------------------------------------------------------------- #
def still_there(led: Ledger, *, packages: Optional[dict] = None,
                modules: Optional[list] = None) -> Ledger:
    """The ledger, less whatever has already gone by other means."""
    pk = installed_packages() if packages is None else packages
    loaded = set(loaded_modules() if modules is None else modules)
    out = Ledger(upgraded=list(led.upgraded), runs=list(led.runs), interrupted=led.interrupted)
    out.packages = [p for p in led.packages if p in pk]
    out.dkms = [d for d in led.dkms if os.path.isdir(os.path.join("/var/lib/dkms", d))]
    out.modules = [m for m in led.modules if m in loaded]
    out.files = [f for f in led.files if os.path.lexists(f)]
    out.dirs = [d for d in led.dirs if os.path.lexists(d)]
    for path, b64 in led.config.items():
        try:
            same = base64.b64encode(open(path, "rb").read()).decode() == b64
        except OSError:
            same = False
        if not same:
            out.config[path] = b64
    return out


def summary(led: Ledger) -> dict:
    return {"packages": len(led.packages), "drivers": len(led.dkms),
            "files": len(led.files) + len(led.dirs), "config": len(led.config),
            "modules": len(led.modules), "lasting": led.lasting(),
            "interrupted": led.interrupted,
            "runs": len(led.runs), "last": led.runs[-1]["at"] if led.runs else ""}


# --------------------------------------------------------------------------- #
# the part a package purge can do                                             #
# --------------------------------------------------------------------------- #
def undo_script(led: Ledger, *, owned: Callable[[list], set] = dpkg_owned) -> str:
    """A shell script, every command spelled out, that removes what is in the
    ledger and does not belong to a package. The package's purge runs it: by
    then the bridge is gone, and dpkg cannot remove other packages while it is
    itself running, so those are named at the end with the command to use."""
    q = shlex.quote
    lines = ["#!/bin/sh",
             "# Written by AirDriver CZ; rewritten after every run. Run by 'apt purge airdriver-cz'.",
             "# It removes what AirDriver added to this system that no package owns."]
    src = {d: f"/usr/src/{d.replace('/', '-')}" for d in led.dkms}
    packaged = owned(list(src.values())) if src else set()
    for d in led.dkms:
        if src[d] in packaged:
            continue          # an installed package's driver: it goes with the package
        lines.append(f"dkms remove {q(d)} --all >/dev/null 2>&1 || true")
    for path, b64 in sorted(led.config.items()):
        lines.append(f"printf %s {q(b64)} | base64 -d > {q(path)} 2>/dev/null || true")
    # While packages AirDriver installed are still here, a built module or a
    # firmware file may be one of theirs (a -dkms package builds its module in
    # a maintainer script; dpkg does not list it). Those are left for the
    # package's own removal. Settings files and the source trees of drivers no
    # package owns are AirDriver's alone and always go.
    mine_always = set()
    for d in led.dkms:
        if src[d] not in packaged:
            mine_always.add(src[d])
            mine_always.add("/var/lib/dkms/" + d.split("/")[0])
    left = []
    for f in led.files:
        if f.startswith("/etc/") or not led.packages:
            lines.append(f"rm -f -- {q(f)}")
        else:
            left.append(f)
    for d in led.dirs:
        # A source tree a package ships is listed by dpkg and never got into
        # the ledger; one that is here is a build's own. A DKMS tree is made
        # by dkms for packaged drivers too, so it waits unless it is ours.
        if d in mine_always or not led.packages or d.startswith("/usr/src/"):
            lines.append(f"rm -rf -- {q(d)}")
        else:
            left.append(d)
    if led.dkms or led.files or led.dirs:
        lines.append("command -v depmod >/dev/null 2>&1 && depmod -a >/dev/null 2>&1 || true")
    if any(p.startswith("/etc/udev/rules.d/") for p in list(led.files) + list(led.config)):
        lines.append("command -v udevadm >/dev/null 2>&1 && udevadm control --reload >/dev/null 2>&1 || true")
    if left:
        lines.append("echo 'These were made while a driver was installed and may belong to the packages below,'")
        lines.append("echo 'so they are left for the package removal. Delete any that remain afterwards:'")
        for p in left[:40]:
            lines.append(f"echo '  {p}'")
    if led.packages:
        pk = " ".join(q(p) for p in led.packages)
        lines.append("echo 'AirDriver CZ also installed these packages. A package removal cannot'")
        lines.append("echo 'remove other packages, so they are still here:'")
        lines.append(f"echo '  {' '.join(led.packages)}'")
        lines.append(f"echo 'To remove them:  sudo apt-get purge {pk}'")
    lines.append("exit 0")
    return "\n".join(lines) + "\n"
