#!/usr/bin/env python3
"""Turn a connected Android phone's storage into one HTML page.

usage: build.py [serial]

The serial is what `adb devices` prints, either a USB serial or host:port for
wireless adb. Without it, the single authorized device is used. The result is
written to index.html next to this script, using viewer.html as the template.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict

ROOT = "/storage/emulated/0"
HERE = os.path.dirname(os.path.abspath(__file__))


def size_str(n):
    """n in bytes -> human readable, binary units like WinDirStat."""
    units = ["B", "KiB", "MiB", "GiB", "TiB"]
    f = float(n)
    i = 0
    while f >= 1024 and i < len(units) - 1:
        f /= 1024.0
        i += 1
    if i == 0:
        return "%d B" % n
    return "%.1f %s" % (f, units[i])


def write_text(path, text):
    """Write UTF-8 with LF endings, so Windows and Linux output match."""
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def find_adb():
    exe = shutil.which("adb")
    if not exe:
        raise SystemExit("adb was not found. Install Android platform-tools and put adb on PATH.")
    return exe


def adb_run(adb, serial, args):
    """Run adb, optionally against one device. Returns (stdout, stderr, code).

    Text is decoded as UTF-8 and stripped of CR so the same parsing works on
    Windows, where adb shell output ends lines with CRLF.

    ADB_BURST_MODE is set on every call so a server this run starts gets burst
    mode. A server that is already running keeps the setting it was started
    with, since adb only reads the variable at server startup.
    """
    cmd = [adb]
    if serial:
        cmd += ["-s", serial]
    cmd += args
    env = dict(os.environ, ADB_BURST_MODE="1")
    proc = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out = proc.stdout.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "")
    err = proc.stderr.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "")
    return out, err, proc.returncode


def pick_device(adb, wanted):
    if wanted:
        return wanted
    out, err, _ = adb_run(adb, None, ["devices"])
    devices = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            devices.append(parts[0])
    if not devices:
        listing = out.strip() or err.strip() or "(no output)"
        raise SystemExit("no authorized device found. Check the cable, enable USB "
                         "debugging, and accept the prompt on the phone.\n\n" + listing)
    if len(devices) > 1:
        raise SystemExit("several devices connected, pass one as the argument:\n  "
                         + "\n  ".join(devices))
    return devices[0]


def check_device(adb, serial):
    out, err, _ = adb_run(adb, serial, ["get-state"])
    if out.strip() != "device":
        detail = (err or out).strip() or "no response"
        raise SystemExit("device '%s' is not ready. adb says: %s" % (serial, detail))


def collect(adb, serial, work):
    """Dump everything the page needs into work, using only adb."""
    print("device: %s" % serial)
    props, _, _ = adb_run(adb, serial, ["shell",
        "getprop ro.product.manufacturer; getprop ro.product.model; "
        "getprop ro.product.device; getprop ro.build.version.release; id -u"])
    lines = [line.strip() for line in props.splitlines()]
    lines += [""] * (5 - len(lines))
    manufacturer, model, codename, release, uid = lines[:5]
    if manufacturer and model and not model.startswith(manufacturer):
        model = (manufacturer + " " + model).strip()
    write_text(os.path.join(work, "device.json"), json.dumps({
        "model": model,
        "codename": codename,
        "release": release,
        "rooted": uid == "0",
    }))

    print("reading diskstats")
    out, err, _ = adb_run(adb, serial, ["shell", "dumpsys diskstats"])
    if not out.strip():
        raise SystemExit("`dumpsys diskstats` returned nothing: %s" % (err.strip() or "no output"))
    write_text(os.path.join(work, "diskstats.txt"), out)

    print("reading free space")
    out, err, _ = adb_run(adb, serial, ["shell", "df -k /data"])
    write_text(os.path.join(work, "df.txt"), out)

    print("walking %s, this can take a while" % ROOT)
    out, err, code = adb_run(adb, serial, ["shell", "du -ak %s" % ROOT])
    if not out.strip():
        raise SystemExit("the `du` walk returned nothing: %s" % (err.strip() or "no output"))
    if code != 0:
        print("note: some directories were unreadable and were skipped")
    write_text(os.path.join(work, "du_sdcard.txt"), out)
    write_text(os.path.join(work, "du_errors.txt"), err)

    out, err, _ = adb_run(adb, serial, ["shell", "find %s -type d" % ROOT])
    write_text(os.path.join(work, "dirs.txt"), out)


def parse_diskstats(path):
    """Per-app and volume figures from `dumpsys diskstats`.

    Missing sections are tolerated. A ROM that omits them yields zeros and no
    per-package entries instead of a crash.
    """
    text = read_text(path)

    def arr(key):
        m = re.search(r"^%s: \[(.*?)\]" % re.escape(key), text, re.M | re.S)
        if not m:
            return []
        body = m.group(1).strip()
        return [int(x) for x in body.split(",")] if body else []

    m = re.search(r"^Package Names: \[(.*?)\]", text, re.M | re.S)
    pkgs = re.findall(r'"([^"]+)"', m.group(1)) if m else []
    apps = arr("App Sizes")
    data = arr("App Data Sizes")
    cache = arr("Cache Sizes")

    entries = []
    if len(pkgs) == len(apps) == len(data) == len(cache):
        for p, a, d, c in zip(pkgs, apps, data, cache):
            entries.append({"pkg": p, "apk": a, "data": d, "cache": c})
        entries.sort(key=lambda e: e["data"], reverse=True)

    total = free = None
    m = re.search(r"^Data-Free: (\d+)K / (\d+)K total", text, re.M)
    if m:
        free, total = int(m.group(1)), int(m.group(2))

    return {"total": total, "free": free, "entries": entries}


def parse_df(path):
    """Return (total_kib, free_kib) from `df -k /data`, or None."""
    try:
        lines = read_text(path).splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        parts = line.split()
        if len(parts) >= 6 and parts[-1] == "/data":
            try:
                total, free = int(parts[1]), int(parts[3])
            except ValueError:
                continue
            if total > 0:
                return total, free
    return None


def read_device(path):
    """Return (model, one-line description) from device.json, with defaults."""
    info = {}
    try:
        info = json.loads(read_text(path))
    except (OSError, ValueError):
        pass
    model = str(info.get("model") or "").strip() or "Android device"
    codename = str(info.get("codename") or "").strip()
    release = str(info.get("release") or "").strip()
    rooted = info.get("rooted") is True

    bits = [model + (" (%s)" % codename if codename else "")]
    if release:
        bits.append("Android " + release)
    bits.append("rooted" if rooted else "non-rooted")
    return model, ", ".join(bits)


def parse_du(path, dirs_path):
    """Parse `du -ak` output into a nested tree. Sizes are KiB.

    `du` prints directories and files in the same format, so the directory set
    comes from a separate `find -type d` pass. If that pass is missing, any
    path with children is still promoted to a directory, which leaves only
    empty directories looking like files.
    """
    nodes = {}
    try:
        dirs = {line.rstrip("\n") for line in read_text(dirs_path).splitlines()
                if line.startswith(ROOT)}
    except OSError:
        dirs = set()

    def mk(p):
        if p in nodes:
            return nodes[p]
        node = {"name": p.rsplit("/", 1)[-1], "path": p, "size": 0,
                "isDir": p in dirs, "children": []}
        nodes[p] = node
        return node

    root = mk(ROOT)
    root["isDir"] = True
    for line in read_text(path).splitlines():
        if not line:
            continue
        sz, _, p = line.partition("\t")
        if not p.startswith(ROOT):
            continue
        node = mk(p)
        node["size"] = int(sz) * 1024
        if p == ROOT:
            continue
        parent = mk(p.rsplit("/", 1)[0])
        parent["children"].append(node)

    # Drop the children list from leaves so the viewer treats them as files
    # and does not try to expand them.
    for node in nodes.values():
        if node["children"]:
            node["isDir"] = True
            node["children"].sort(key=lambda c: c["size"], reverse=True)
        else:
            node.pop("children", None)

    root["name"] = ROOT
    return root


def add_meta(node):
    """Add child/file counts bottom-up. Returns (files, dirs)."""
    if node.get("isDir"):
        files = 0
        dirs = 0
        for c in node.get("children", []):
            f, d = add_meta(c)
            files += f
            dirs += d
        node["nFiles"] = files
        node["nDirs"] = dirs
        return files, dirs + 1
    node["nFiles"] = 1
    node["nDirs"] = 0
    return 1, 0


def find_node(node, path):
    if node["path"] == path:
        return node
    for child in node.get("children", []):
        hit = find_node(child, path)
        if hit:
            return hit
    return None


def external_app_sizes(sdcard):
    """Map package -> bytes held in Android/data.

    `dumpsys diskstats` includes these external app dirs in "App Data Size"
    (verified: com.google.ai.edge.gallery reports 3.4 GiB internally while
    Android/data/com.google.ai.edge.gallery holds 3.45 GiB). Android/media is
    not included, so it is left alone.
    """
    ext = defaultdict(int)
    node = find_node(sdcard, ROOT + "/Android/data")
    if node:
        for child in node.get("children", []):
            ext[child["name"]] += child["size"]
    return ext


def load_labels(path):
    """Package -> friendly name. Cosmetic only, so any problem means raw names."""
    try:
        data = json.loads(read_text(path))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): str(v) for k, v in data.items() if isinstance(v, str) and v.strip()}


def make_app_branch(label, entries, key, labels):
    """One synthetic folder holding per-package sizes for a single metric."""
    kids = []
    for e in entries:
        if e[key] <= 0:
            continue
        name = labels.get(e["pkg"], e["pkg"])
        kids.append({
            "name": name,
            "pkg": e["pkg"] if name != e["pkg"] else "",
            "path": "/data/%s/%s" % (key, e["pkg"]),
            "size": e[key],
            "isDir": True,
            "synthetic": True,
            "nFiles": 0,
            "nDirs": 0,
            "children": [],
        })
    kids.sort(key=lambda c: c["size"], reverse=True)
    return {
        "name": label,
        "path": "/data/" + key,
        "size": sum(k["size"] for k in kids),
        "isDir": True,
        "synthetic": True,
        "children": kids,
        "nFiles": len(kids),
        "nDirs": 0,
    }


def build_page(data_dir, out_html):
    ds = parse_diskstats(os.path.join(data_dir, "diskstats.txt"))
    total, free = ds["total"], ds["free"]
    if not total:
        alt = parse_df(os.path.join(data_dir, "df.txt"))
        if alt:
            total, free = alt
    if not total:
        raise SystemExit("could not read /data capacity: no Data-Free line and no df.txt")

    sdcard = parse_du(os.path.join(data_dir, "du_sdcard.txt"),
                      os.path.join(data_dir, "dirs.txt"))
    add_meta(sdcard)
    model, device_line = read_device(os.path.join(data_dir, "device.json"))
    labels = load_labels(os.path.join(HERE, "labels.json"))

    used_bytes = (total - free) * 1024

    sdcard_node = dict(sdcard)
    sdcard_node["name"] = "Shared storage  /storage/emulated/0"

    # Strip external app dirs out of "App Data Size" so branches do not overlap.
    ext = external_app_sizes(sdcard)
    internal_entries = []
    for e in ds["entries"]:
        e2 = dict(e)
        e2["data"] = max(0, e["data"] - ext.get(e["pkg"], 0))
        internal_entries.append(e2)

    kids = [sdcard_node]
    if ds["entries"]:
        branches = [
            make_app_branch("App data (internal, /data/data)", internal_entries, "data", labels),
            make_app_branch("App bundles (.apk/.split, /data/app)", ds["entries"], "apk", labels),
            make_app_branch("App cache (/data/data/*/cache)", ds["entries"], "cache", labels),
        ]
        kids.extend(b for b in branches if b["size"] > 0)

    unaccounted = max(0, used_bytes - sum(k["size"] for k in kids))
    if unaccounted > 0:
        kids.append({
            "name": "Unaccounted (outside shared storage, needs root)",
            "path": "/data/<unreadable>",
            "size": unaccounted,
            "isDir": True,
            "synthetic": True,
            "nFiles": 0,
            "nDirs": 0,
            "children": [],
        })
    kids.sort(key=lambda c: c["size"], reverse=True)

    # The volume total is authoritative, but the per-app figures come from a
    # snapshot that can briefly add up to more than it. Keep the tree internally
    # consistent by taking the larger of the two as the root size.
    known = sum(k["size"] for k in kids)
    root_size = max(used_bytes, known)

    root = {
        "name": "%s  /data" % model,
        "path": "/data",
        "size": root_size,
        "isDir": True,
        "synthetic": True,
        "children": kids,
        "nFiles": sdcard_node["nFiles"],
        "nDirs": sdcard_node["nDirs"],
    }

    warnings = [
        "Shared storage comes from a full `du` walk of /storage/emulated/0 (1 KiB block granularity).",
        "App data, bundle and cache totals come from `dumpsys diskstats`. Android/data is subtracted from app data so those bytes are not counted twice.",
        "App bundle sizes include preinstalled APKs that also exist on the read-only system partition.",
        "Anything under /data outside shared storage needs root to read; the gap shows as Unaccounted.",
    ]
    if not ds["entries"]:
        warnings.append("This device reported no per-package sizes, so app data, bundles and cache are left out.")
    if known > used_bytes:
        warnings.append("App sizes come from a `dumpsys` snapshot that can lag the volume totals, so the branches add up to slightly more than Used.")
    du_errors = os.path.join(data_dir, "du_errors.txt")
    if os.path.exists(du_errors) and os.path.getsize(du_errors) > 0:
        warnings.append("Some directories under shared storage could not be read; they are missing from the tree.")

    data = {
        "title": model,
        "device": device_line,
        "totalBytes": total * 1024,
        "freeBytes": free * 1024,
        "usedBytes": used_bytes,
        "root": root,
        "warnings": warnings,
    }

    blob = json.dumps(data, separators=(",", ":"))
    tpl = read_text(os.path.join(HERE, "viewer.html"))
    if "__DATA__" not in tpl:
        raise SystemExit("viewer.html has no __DATA__ placeholder")
    write_text(out_html, tpl.replace("__DATA__", blob.replace("</", "<\\/")))

    print("wrote", out_html)
    print("total %.1f GiB, used %.1f GiB, free %.1f GiB"
          % (total / 1048576.0, (total - free) / 1048576.0, free / 1048576.0))
    print("shared storage %.1f GiB (du)" % (sdcard["size"] / 1073741824.0))
    print("files %d, dirs %d" % (sdcard_node["nFiles"], sdcard_node["nDirs"]))
    print("top packages by internal data:")
    for e in internal_entries[:12]:
        print("  %-46s apk=%-10s data=%-10s cache=%s"
              % (e["pkg"], size_str(e["apk"]), size_str(e["data"]), size_str(e["cache"])))


def main():
    try:
        sys.stdout.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass

    args = sys.argv[1:]
    if args and args[0] in ("-h", "--help"):
        print(__doc__.strip())
        return
    if len(args) > 1:
        raise SystemExit("usage: build.py [serial]")

    adb = find_adb()
    serial = pick_device(adb, args[0] if args else "")
    check_device(adb, serial)

    work = tempfile.mkdtemp(prefix="andirstat-")
    try:
        collect(adb, serial, work)
        print("building")
        build_page(work, os.path.join(HERE, "index.html"))
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
