"""Database safety tooling for poker.db: backups, fingerprints, spot checks.

Nothing here ever writes to poker.db. The live database is only ever opened
read-only (sqlite URI ``mode=ro``); all output goes to the vault folder,
which lives OUTSIDE the project so agents working in the repo don't touch it.

Vault location (first match wins):
  1. --vault PATH
  2. POKER_DB_VAULT environment variable
  3. %OneDrive%\\PokerDBVault   (synced to the cloud, has version history)
  4. %USERPROFILE%\\PokerDBVault

Vault layout:
  backups\\poker_YYYYMMDD.db     SQLite online-backup copies (marked read-only)
  hashes.csv                    SHA-256 fingerprint of every backup
  spotchecks\\spotcheck_*.txt    output of tools/spotcheck.sql over time
  logs\\                         output of scheduled runs

Commands:
  python tools/db_safety.py backup     back up, fingerprint, log the hash
  python tools/db_safety.py verify     re-hash every backup, flag any change
  python tools/db_safety.py snapshot   run spotcheck.sql, save, diff vs last
  python tools/db_safety.py ro-copy    make a read-only copy for agents
  python tools/db_safety.py monthly    verify + backup + snapshot (scheduled)

SHA-256 values match PowerShell:  Get-FileHash -Algorithm SHA256 <file>
"""

from __future__ import annotations

import argparse
import csv
import difflib
import hashlib
import os
import sqlite3
import stat
import sys
from datetime import datetime
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB = PROJECT_DIR / "poker.db"
SPOTCHECK_SQL = Path(__file__).resolve().parent / "spotcheck.sql"
DEFAULT_RO_COPY = PROJECT_DIR / "poker_readonly.db"
HASH_FIELDS = ["recorded_at", "file", "sha256", "bytes", "source_sha256"]


# ---------------------------------------------------------------- helpers

def default_vault() -> Path:
    env = os.environ.get("POKER_DB_VAULT")
    if env:
        return Path(env)
    onedrive = os.environ.get("OneDrive")
    if onedrive and Path(onedrive).is_dir():
        return Path(onedrive) / "PokerDBVault"
    return Path.home() / "PokerDBVault"


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().upper()  # same casing as Get-FileHash


def connect_readonly(db_path: Path) -> sqlite3.Connection:
    """Open a SQLite file read-only. Any write raises an error."""
    if not db_path.exists():
        raise FileNotFoundError(db_path)
    uri = db_path.resolve().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True)


def make_readonly(path: Path) -> None:
    os.chmod(path, stat.S_IREAD)  # sets the Windows read-only attribute


def load_hashes(vault: Path) -> list[dict]:
    log = vault / "hashes.csv"
    if not log.exists():
        return []
    with open(log, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def append_hash(vault: Path, row: dict) -> None:
    log = vault / "hashes.csv"
    new = not log.exists()
    with open(log, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=HASH_FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)


# ---------------------------------------------------------------- commands

def cmd_backup(db: Path, vault: Path) -> int:
    backups = vault / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    target = backups / f"poker_{now:%Y%m%d}.db"
    if target.exists():
        target = backups / f"poker_{now:%Y%m%d_%H%M%S}.db"

    src = connect_readonly(db)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)  # SQLite online backup API, same as the .backup command
    finally:
        dst.close()
        src.close()

    check = connect_readonly(target)
    try:
        result = check.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        check.close()
    if result != "ok":
        print(f"ERROR: backup failed integrity_check: {result}", file=sys.stderr)
        return 2

    make_readonly(target)
    digest = sha256_of(target)
    append_hash(vault, {
        "recorded_at": now.isoformat(timespec="seconds"),
        "file": target.name,
        "sha256": digest,
        "bytes": target.stat().st_size,
        "source_sha256": sha256_of(db),
    })
    print(f"Backup OK: {target}")
    print(f"  SHA-256 {digest}")
    return 0


def cmd_verify(vault: Path) -> int:
    rows = load_hashes(vault)
    if not rows:
        print("No backups recorded yet.")
        return 0
    bad = 0
    for r in rows:
        f = vault / "backups" / r["file"]
        if not f.exists():
            print(f"MISSING  {r['file']}")
            bad += 1
        elif sha256_of(f) != r["sha256"]:
            print(f"CHANGED  {r['file']}  (recorded {r['sha256'][:12]}...)")
            bad += 1
        else:
            print(f"ok       {r['file']}")
    if bad:
        print(f"\nWARNING: {bad} backup(s) missing or modified since they were made.")
        return 1
    print(f"\nAll {len(rows)} backup(s) match their recorded fingerprints.")
    return 0


def run_spotcheck(db: Path) -> str:
    sql = SPOTCHECK_SQL.read_text(encoding="utf-8")
    conn = connect_readonly(db)
    lines = []
    try:
        # Drop comment lines first (they may contain ';'), then split on ';'
        # at statement ends. The queries have no ';' inside string literals.
        code = "\n".join(l for l in sql.splitlines()
                         if not l.strip().startswith("--"))
        for body in (s.strip() for s in code.split(";")):
            if not body:
                continue
            for section, item, value in conn.execute(body):
                lines.append(f"{section:<7} {item:<28} {value}")
    finally:
        conn.close()
    return "\n".join(lines) + "\n"


def cmd_snapshot(db: Path, vault: Path) -> int:
    out_dir = vault / "spotchecks"
    out_dir.mkdir(parents=True, exist_ok=True)
    previous = sorted(out_dir.glob("spotcheck_*.txt"))
    text = run_spotcheck(db)
    target = out_dir / f"spotcheck_{datetime.now():%Y%m%d_%H%M%S}.txt"
    target.write_text(text, encoding="utf-8")
    print(f"Spot check saved: {target}")
    if not previous:
        print("First spot check; nothing to compare against yet.")
        return 0
    prev_text = previous[-1].read_text(encoding="utf-8")
    if prev_text == text:
        print(f"No change since {previous[-1].name}.")
        return 0
    print(f"CHANGED since {previous[-1].name}:")
    sys.stdout.writelines(difflib.unified_diff(
        prev_text.splitlines(True), text.splitlines(True),
        previous[-1].name, target.name, n=0))
    print("If you didn't add a session, investigate before trusting the data.")
    return 1


def cmd_ro_copy(db: Path, dest: Path) -> int:
    if dest.exists():
        os.chmod(dest, stat.S_IWRITE)
        dest.unlink()
    src = connect_readonly(db)
    dst = sqlite3.connect(dest)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    make_readonly(dest)
    print(f"Read-only analysis copy: {dest}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["backup", "verify", "snapshot", "ro-copy", "monthly"])
    p.add_argument("--db", type=Path, default=DEFAULT_DB)
    p.add_argument("--vault", type=Path, default=None)
    p.add_argument("--dest", type=Path, default=DEFAULT_RO_COPY,
                   help="destination for ro-copy")
    a = p.parse_args()
    vault = a.vault or default_vault()
    vault.mkdir(parents=True, exist_ok=True)
    print(f"Database: {a.db}\nVault:    {vault}\n")

    if a.command == "backup":
        return cmd_backup(a.db, vault)
    if a.command == "verify":
        return cmd_verify(vault)
    if a.command == "snapshot":
        return cmd_snapshot(a.db, vault)
    if a.command == "ro-copy":
        return cmd_ro_copy(a.db, a.dest)
    # monthly: check old backups first, then add a new one, then spot check
    rc_verify = cmd_verify(vault)
    print()
    rc_backup = cmd_backup(a.db, vault)
    print()
    rc_snap = cmd_snapshot(a.db, vault)
    return max(rc_verify, rc_backup, rc_snap)


if __name__ == "__main__":
    sys.exit(main())
