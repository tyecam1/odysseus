#!/usr/bin/env python3
"""Laptop controller for /ingest: gate check -> resumable transfer -> lab-side pipeline -> short report.

The laptop only transfers and queries. All parsing, model calls and storage happen on the registered lab host.
Usage: ingest.py ZIP [--synthetic] [--status IMPORT_ID] [--limit N]
"""
import argparse, hashlib, json, re, shlex, subprocess, sys
from pathlib import Path

LAB = "agent@dmem-hp-z2-tower-g9-workstation-desktop-pc.tail171792.ts.net"  # resolve via `am where` if this changes
REPO = "/home/agent/projects/odysseus-aoteru"   # data dir + venv
CODE = "/home/agent/aoteru-worktrees/odysseus/chatgpt-ingest-20261104"  # until PR #218 merges; then use REPO
PY = f"{REPO}/venv/bin/python"
RUN = f"cd {CODE} && ODYSSEUS_DATA_DIR={REPO}/data PYTHONPATH={CODE} {PY} -m src.chatgpt_ingest"
SSH = ["ssh", "-o", "BatchMode=yes", LAB]
ID_REAL = re.compile(r"[0-9a-f]{12}")            # the id of a real import is the first 12 hex digits of the ZIP's SHA-256
ID_SYNTHETIC = re.compile(r"[a-z0-9-]{1,40}")    # fixture runs (--synthetic) may use a short readable id


def ssh(cmd):
    r = subprocess.run(SSH + [cmd], capture_output=True, text=True)
    return r.returncode, r.stdout.strip(), r.stderr.strip()[-300:]


def fail(message, **extra):
    print(json.dumps({"ok": False, "error": message, **extra}))
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("zip", nargs="?")
    ap.add_argument("--synthetic", action="store_true")
    ap.add_argument("--status")
    ap.add_argument("--digest", help="build/print the path of the ranked review digest for IMPORT_ID")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    flag = " --synthetic" if a.synthetic else ""
    shape = ID_SYNTHETIC if a.synthetic else ID_REAL
    for given in (a.digest, a.status):
        if given and not shape.fullmatch(given):
            return fail("invalid import id")
    for given, command in ((a.digest, "digest"), (a.status, "report")):
        if given:
            rc, out, _ = ssh(f"{RUN} {command} --import-id {given}{flag}")
            print(out or json.dumps({"ok": False, "error": "remote command failed", "rc": rc}))
            return 0 if rc == 0 else 1
    if not a.zip:
        return fail("zip path required")
    z = Path(a.zip)
    if not z.is_file():
        return fail("zip not found")
    rc, out, err = ssh(f"{RUN} gate")
    gate = json.loads(out) if rc == 0 and out.startswith("{") else {"gate_a": False}
    if not gate.get("gate_a") and not a.synthetic:
        print(json.dumps({"ok": False, "blocked": "Gate A (institutional lab-host privacy decision) not recorded; nothing transferred",
                          "record_at": gate.get("path")})); return 2
    h = hashlib.sha256()
    with z.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 22), b""):
            h.update(chunk)
    import_id = h.hexdigest()[:12]
    inbox = "/home/agent/data/ingestion/chatgpt-inbox"
    dest = f"{inbox}/{import_id}.zip"
    rc, _, _ = ssh(f"mkdir -p {inbox} && chmod 700 {inbox}")
    if rc != 0:
        return fail("could not prepare the lab inbox", rc=rc)
    rc, size, _ = ssh(f"stat -c %s {dest} 2>/dev/null || echo 0")
    if rc != 0:
        return fail("could not read the lab copy", rc=rc)
    total = z.stat().st_size
    off = int(size) if size.isdigit() and int(size) <= total else 0
    if off and off == total:      # a complete-looking copy is only kept if its hash matches
        rc, remote_hash, _ = ssh(f"sha256sum {dest} | cut -c1-12")
        if rc != 0 or remote_hash != import_id:
            off = 0
    if off == 0:
        rc, _, _ = ssh(f"rm -f {dest}")
        if rc != 0:
            return fail("could not clear the partial lab copy", rc=rc)
    with z.open("rb") as fh:
        fh.seek(off)
        append = shlex.quote(f"cat >> {dest}")
        r = subprocess.run(SSH + [f"umask 077; flock -n {dest}.lock sh -c {append}"], stdin=fh)  # resumes from the remote size on rerun
    if r.returncode != 0:
        print(json.dumps({"ok": False, "error": "transfer failed or another transfer holds this import; rerun to resume", "import_id": import_id})); return 1
    rc, remote_hash, _ = ssh(f"sha256sum {dest} | cut -c1-12")
    if rc != 0 or remote_hash != import_id:
        rm_rc, _, _ = ssh(f"rm -f {dest}")       # a corrupt copy of the right size would otherwise never be re-sent
        return fail("hash mismatch after transfer; the lab copy was deleted, rerun" if rm_rc == 0 else "hash mismatch after transfer and the lab copy could not be deleted")
    lim = f" --limit {a.limit}" if a.limit else ""
    log = f"{inbox}/{import_id}.log"
    inner = f"{RUN} run --zip {dest} --import-id {import_id}{flag}{lim}"
    rc, _, _ = ssh(f"nohup sh -c {shlex.quote(inner)} > {log} 2>&1 < /dev/null &")
    if rc != 0:
        return fail("could not start the lab run", rc=rc, import_id=import_id)
    print(json.dumps({"ok": True, "started": import_id, "log": log, "status": f"ingest.py --status {import_id}"})); return 0


sys.exit(main())
