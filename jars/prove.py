"""Wreck a real PostgreSQL database four ways and see what each set of habits brings back.

A month of real earthquakes goes in one at a time. Two nights before the trouble, and again the night before, a full
copy is taken. A second server follows along, and every change is written to a separate folder as it happens. Then the
database is lost, and each way back is really tried. Needs the PostgreSQL programs: python -m jars.prove
"""

import csv
import itertools
import json
import os
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
BIN = max(Path("/usr/lib/postgresql").glob("*/bin"), key=lambda p: int(p.parent.name), default=Path("/usr/bin"))
WHEN = ["2026-10-05T09:30", "2026-10-17T15:40", "2026-10-29T22:10"]
HABITS = ("nightly", "journal", "twin", "away", "tested")
DISASTERS = ("disk", "delete", "ransom", "damaged")
AS = ["runuser", "-u", "postgres", "--"] if hasattr(os, "geteuid") and os.geteuid() == 0 else []


def call(tool, *args, ok=True, **more):
    out = subprocess.run([*AS, str(BIN / tool), *map(str, args)], capture_output=True, text=True, cwd="/", **more)
    if ok and out.returncode:
        raise RuntimeError(f"{tool}: {out.stderr or out.stdout}")
    return out


class Server:
    def __init__(self, folder, port):
        self.folder, self.port = folder, port

    def sql(self, text):
        out = call("psql", "-h", self.folder.parent, "-p", self.port, "-d", "postgres", "-qAtX", "-v", "ON_ERROR_STOP=1", "-f", "-", input=text)
        return out.stdout.strip()

    def start(self, ok=True):
        return call("pg_ctl", "-D", self.folder, "-l", self.folder.parent / f"{self.folder.name}.log", "-w", "-t", "20",
                    "-o", f"-p {self.port} -k {self.folder.parent} -c listen_addresses=''", "start", ok=ok)

    def kill(self):
        call("pg_ctl", "-D", self.folder, "-m", "immediate", "-w", "stop", ok=False)

    def count(self):
        return int(self.sql("select count(*) from quakes;"))


def insert(rows):
    return "".join(f"insert into quakes values ('{r['id']}', '{r['time']}');\n" for r in rows)


def copy_folder(source, target):
    subprocess.run([*AS, "cp", "-a", str(source), str(target)], check=True)


def restore(place, name, base, journal, stop_before, port):
    """Bring one copy back to life, on its own or with every change since, and count what's in it."""
    folder = place / name
    copy_folder(base, folder)
    server = Server(folder, port)
    if journal:
        # The last piece was still being written when everything stopped.
        lines = f"restore_command = 'cp {journal}/%f %p || cp {journal}/%f.partial %p'\nrecovery_target_action = 'promote'\n"
        if stop_before:
            lines += f"recovery_target_xid = '{stop_before}'\nrecovery_target_inclusive = off\n"
        subprocess.run([*AS, "sh", "-c", f"cat >> {folder}/postgresql.auto.conf; touch {folder}/recovery.signal"], input=lines, text=True, check=True)
    server.start()
    try:
        while server.sql("select pg_is_in_recovery();") == "t":
            time.sleep(0.1)
        return server.count()
    finally:
        server.kill()


def scenario(rows, moment, oops):
    """Live through the days before one disaster. Returns how many records each way back really gives."""
    place = Path(tempfile.mkdtemp(prefix="jars-", dir="/tmp"))
    if AS:
        shutil.chown(place, "postgres")
    main, twin = Server(place / "main", 6543), Server(place / "twin", 6544)
    call("initdb", "-D", main.folder, "-A", "trust", "--wal-segsize=1", "-N")
    main_conf = "wal_level = replica\nmax_wal_senders = 8\nfsync = off\nfull_page_writes = on\nmin_wal_size = 8MB\n"
    subprocess.run([*AS, "sh", "-c", f"cat >> {main.folder}/postgresql.conf"], input=main_conf, text=True, check=True)
    midnight = moment.replace(hour=0, minute=0)
    before, first, last = midnight - timedelta(days=1), [], []
    old = [r for r in rows if r["at"] < before]
    first = [r for r in rows if before <= r["at"] < midnight]
    last = [r for r in rows if midnight <= r["at"] < moment]
    journal = None
    try:
        main.start()
        connect = ["-h", place, "-p", main.port]
        main.sql("create table quakes (id text primary key, time timestamptz);")
        subprocess.run([*AS, "mkdir", str(place / "journal")], check=True)
        call("pg_receivewal", *connect, "-S", "journal", "--create-slot")
        journal = subprocess.Popen([*AS, str(BIN / "pg_receivewal"), *map(str, connect), "-S", "journal", "-D", str(place / "journal"), "--synchronous"], cwd="/", stderr=subprocess.DEVNULL)
        call("pg_basebackup", *connect, "-D", twin.folder, "-R", "-X", "stream", "-c", "fast")
        twin.start()
        main.sql("begin;" + insert(old) + "commit;")
        call("pg_basebackup", *connect, "-D", place / "night1", "-X", "stream", "-c", "fast")
        main.sql(insert(first))
        call("pg_basebackup", *connect, "-D", place / "night2", "-X", "stream", "-c", "fast")
        call("pg_verifybackup", place / "night2")
        copy_folder(place / "night2", place / "away")
        main.sql(insert(last))
        xid = None
        if oops:
            xid = main.sql("begin; select pg_current_xact_id(); delete from quakes; commit;").split()[0]
        end = main.sql("select pg_current_wal_lsn();")
        while True:
            seen = main.sql(f"select count(*) from pg_stat_replication where flush_lsn >= '{end}'::pg_lsn;")
            if int(seen) >= 2:
                break
            time.sleep(0.05)
        main.kill()
        journal.wait(timeout=20) if journal.poll() is not None else journal.terminate()
        journal.wait(timeout=20)
        found = {}
        # The twin copies everything, mistakes included.
        call("pg_ctl", "-D", twin.folder, "-w", "promote")
        found["twin"] = twin.count()
        twin.kill()
        port = 6550
        for base in ("night1", "night2", "away"):
            found[base] = restore(place, "try-" + base, place / base, None, None, port)
            if base != "away":
                found[base + "+journal"] = restore(place, "try-j-" + base, place / base, place / "journal", xid, port)
        # Damage last night's copy: a few bytes, in the middle of the table itself.
        copy_folder(place / "night2", place / "damaged")
        table = max((place / "damaged/base").rglob("*"), key=lambda p: p.stat().st_size if p.is_file() and p.name.isdigit() else -1)
        with open(table, "r+b") as file:
            file.seek(4096)
            file.write(b"spoiled jam")
        found["damaged copy is caught"] = call("pg_verifybackup", place / "damaged", ok=False).returncode != 0
        return found
    finally:
        if journal and journal.poll() is None:
            journal.kill()
        for server in (main, twin):
            server.kill()
        shutil.rmtree(place, ignore_errors=True)


def best(habits, disaster, calm, oops):
    """Try everything these habits leave you with after a disaster and keep the best result."""
    has = dict(zip(HABITS, habits))
    found = oops if disaster == "delete" else calm
    ways = []
    if disaster == "ransom":  # Everything plugged in is gone.
        if has["nightly"] and has["away"]:
            ways.append(found["away"])
        return max(ways, default=0)
    if has["twin"]:
        ways.append(found["twin"])
    if has["nightly"]:
        spoiled = disaster == "damaged" and not has["tested"]
        night = "night1" if spoiled else "night2"
        ways.append(found[night])
        if has["journal"]:
            ways.append(found[night + "+journal"])
    return max(ways, default=0)


def main():
    with open(ROOT / "sources/usgs-2026-10.csv", encoding="utf-8", newline="") as file:
        rows = [{"id": r["id"], "time": r["time"], "at": datetime.fromisoformat(r["time"])} for r in csv.DictReader(file)]
    rows.sort(key=lambda r: r["at"])
    proof = {}
    for text in WHEN:
        moment = datetime.fromisoformat(text).replace(tzinfo=timezone.utc)
        calm, oops = scenario(rows, moment, False), scenario(rows, moment, True)
        print(text, calm, oops, flush=True)
        assert calm["damaged copy is caught"] and oops["damaged copy is caught"]
        proof[text] = {
            "there": sum(r["at"] < moment for r in rows),
            "back": {d: {"".join("1" if x else "0" for x in h): best(h, d, calm, oops) for h in itertools.product((False, True), repeat=5)} for d in DISASTERS},
        }
    (HERE / "proof.json").write_text(json.dumps(proof, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
