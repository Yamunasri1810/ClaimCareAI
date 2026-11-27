import json
import sqlite3
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
DB = ROOT / "claims.db"


def conn():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def init(reset=False):
    with conn() as c:
        if reset:
            c.executescript("DROP TABLE IF EXISTS claims; DROP TABLE IF EXISTS audit_log;")
        c.executescript("""CREATE TABLE IF NOT EXISTS claims(id TEXT PRIMARY KEY, patient TEXT, hospital TEXT, scenario TEXT, stage TEXT, owner TEXT,
            pending_action TEXT, delay_reason TEXT, updated_at TEXT, analysis TEXT);
            CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, claim_id TEXT, actor TEXT, action TEXT, comment TEXT, ai_recommendation TEXT);""")
        for folder in (ROOT / "data" / "claims", ROOT / "uploaded"):
            for p in sorted(folder.glob("*.json")):
                d = json.loads(p.read_text())
                c.execute("INSERT OR IGNORE INTO claims VALUES(?,?,?,?,?,?,?,?,?,NULL)", (d["id"], d["patient"], d["hospital"], d["scenario"], "Submitted", "Hospital", "Run document check", "None", now()))


def register(d):
    with conn() as c:
        c.execute("INSERT OR IGNORE INTO claims VALUES(?,?,?,?,?,?,?,?,?,NULL)", (d["id"], d["patient"], d["hospital"], d["scenario"], "Submitted", "Hospital", "Run document check", "None", now()))


def audit(claim_id, actor, action, comment="", rec=""):
    with conn() as c:
        c.execute("INSERT INTO audit_log(ts,claim_id,actor,action,comment,ai_recommendation) VALUES(?,?,?,?,?,?)", (now(), claim_id, actor, action, comment, rec))


def set_state(claim_id, st, analysis=None):
    with conn() as c:
        if analysis is not None:
            c.execute("UPDATE claims SET analysis=? WHERE id=?", (json.dumps(analysis), claim_id))
        c.execute("UPDATE claims SET stage=?, owner=?, pending_action=?, delay_reason=?, updated_at=? WHERE id=?",
                  (st["stage"], st["owner"], st["pending_action"], st["delay_reason"], now(), claim_id))


def list_claims():
    with conn() as c:
        return [dict(r) | {"analysis": None} for r in c.execute("SELECT * FROM claims ORDER BY id")]


def get_claim(claim_id):
    with conn() as c:
        r = c.execute("SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["analysis"] = json.loads(d["analysis"]) if d["analysis"] else None
        d["audit"] = [dict(a) for a in c.execute("SELECT * FROM audit_log WHERE claim_id=? ORDER BY id", (claim_id,))]
        return d
