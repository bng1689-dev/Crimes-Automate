"""SQLite storage for CRIMES web app — history + monthly summaries + users + billing."""
import hashlib
import re
import secrets
import sqlite3
import threading
from datetime import datetime


def mask_id(nid):
    """ปิดข้อมูลเลขบัตรประชาชน — แสดงประมาณ 30% (ตัวหน้า) ปิดที่เหลือ ~70% ด้วย X
    เช่น 3101501909804 -> 3101XXXXXXXXX (13 หลัก แสดง 4 ปิด 9)"""
    s = str(nid or "").strip()
    digits = re.sub(r"\D", "", s)
    if not digits:
        return s
    show = max(1, round(len(digits) * 0.3))
    if show >= len(digits):
        return digits
    return digits[:show] + "X" * (len(digits) - show)


_ID_SALT_CACHE = ""


def _id_salt():
    """secret ประจำเครื่อง (จาก config.json ซึ่งเป็นคนละไฟล์กับ data.db) ใช้ salt แฮชเลขบัตร
    ป้องกันการถอดกลับด้วย brute-force กรณี data.db หลุดแต่ไม่ได้ config.json"""
    global _ID_SALT_CACHE
    if _ID_SALT_CACHE:
        return _ID_SALT_CACHE
    try:
        import json
        from config import CONFIG_PATH
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        _ID_SALT_CACHE = str(cfg.get("secret_key", "") or "")
    except Exception:
        _ID_SALT_CACHE = ""
    return _ID_SALT_CACHE


def _hash_id(full_digits):
    """แฮชเลขบัตร (salted) สำหรับนับจำนวนไม่ซ้ำ — ไม่เก็บเลขเต็ม และถอดกลับไม่ได้ง่าย"""
    if not full_digits:
        return ""
    return hashlib.sha256((_id_salt() + "|" + full_digits).encode("utf-8")).hexdigest()

from config import DB_PATH  # ฐานข้อมูล SQLite ที่จัดเก็บเอง (กำหนดที่ backend/config.py)

_lock = threading.Lock()
_ITERATIONS = 200_000


def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    with get_conn() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS searches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                ym TEXT NOT NULL,
                account TEXT,
                file TEXT,
                row INTEGER,
                national_id TEXT,
                outcome TEXT,
                case_count INTEGER DEFAULT 0,
                detail TEXT,
                user_id INTEGER DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_searches_ym ON searches(ym);
            CREATE INDEX IF NOT EXISTS idx_searches_account ON searches(account);

            CREATE TABLE IF NOT EXISTS runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started TEXT,
                ended TEXT,
                account TEXT,
                files TEXT,
                total INTEGER DEFAULT 0,
                found INTEGER DEFAULT 0,
                notfound INTEGER DEFAULT 0,
                errors INTEGER DEFAULT 0,
                status TEXT,
                user_id INTEGER DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                salt TEXT NOT NULL,
                display_name TEXT DEFAULT '',
                role TEXT DEFAULT 'member',
                permissions TEXT DEFAULT '{}',
                active INTEGER DEFAULT 1,
                created_at TEXT
            );

            CREATE TABLE IF NOT EXISTS billing_config (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                rate_per_name REAL DEFAULT 0.0
            );
            INSERT OR IGNORE INTO billing_config(id, rate_per_name) VALUES(1, 0.0);

            CREATE TABLE IF NOT EXISTS meta (
                k TEXT PRIMARY KEY,
                v TEXT
            );

            CREATE TABLE IF NOT EXISTS teams (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                rate_per_name REAL,
                created_at TEXT
            );

            CREATE TABLE IF NOT EXISTS team_members (
                team_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                PRIMARY KEY (team_id, user_id),
                FOREIGN KEY (team_id) REFERENCES teams(id),
                FOREIGN KEY (user_id) REFERENCES users(id)
            );

            CREATE TABLE IF NOT EXISTS billing_adjust (
                user_id INTEGER NOT NULL,
                ym TEXT NOT NULL,
                adj_count INTEGER,
                adj_amount REAL,
                note TEXT,
                updated_at TEXT,
                PRIMARY KEY (user_id, ym)
            );

            CREATE TABLE IF NOT EXISTS secure_config (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                code_hash TEXT,
                code_salt TEXT,
                updated_at TEXT
            );
            INSERT OR IGNORE INTO secure_config(id) VALUES(1);

            CREATE TABLE IF NOT EXISTS file_formats (
                sig TEXT PRIMARY KEY,
                id_col TEXT,
                out_col TEXT,
                start_row INTEGER,
                headers TEXT,
                hits INTEGER DEFAULT 1,
                updated_at TEXT
            );

            CREATE TABLE IF NOT EXISTS summary_adjust (
                ym TEXT PRIMARY KEY,
                total INTEGER,
                found INTEGER,
                notfound INTEGER,
                error INTEGER,
                cases INTEGER,
                note TEXT,
                updated_at TEXT
            );

            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                user_id INTEGER DEFAULT 0,
                username TEXT,
                action TEXT NOT NULL,
                detail TEXT,
                ip TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts);
            """
        )
        _maybe_add_column(c, "searches", "user_id", "INTEGER DEFAULT 0")
        _maybe_add_column(c, "runs", "user_id", "INTEGER DEFAULT 0")
        _maybe_add_column(c, "users", "rate_per_name", "REAL")
        _maybe_add_column(c, "teams", "rate_per_name", "REAL")
        # ครั้งเดียว: ย้ายอัตราค่าบริการเริ่มต้นเดิม (7.0) → ค่าเริ่มต้นใหม่ 0 บาท
        # เฉพาะเครื่องที่ยังไม่เคยตั้งเอง (ยังเป็น 7.0 พอดี) · ตั้งเองไว้แล้วไม่แตะ
        done = c.execute("SELECT v FROM meta WHERE k='rate_default_zero'").fetchone()
        if not done:
            c.execute("UPDATE billing_config SET rate_per_name=0 WHERE id=1 AND rate_per_name=7.0")
            c.execute("INSERT OR REPLACE INTO meta(k, v) VALUES('rate_default_zero', '1')")
        # ---- ปิดข้อมูลเลขบัตร: เก็บ hash ไว้นับจำนวน + ปิดบังเลขที่เก็บ (ไม่เก็บเลขเต็ม) ----
        _maybe_add_column(c, "searches", "id_hash", "TEXT")
        # แถวเก่าที่ยังไม่ปิดบัง (id_hash ว่าง) → คำนวณ hash จากเลขเต็มเดิม แล้วปิดบังเลขทันที
        for r in c.execute("SELECT id, national_id FROM searches WHERE id_hash IS NULL").fetchall():
            full = re.sub(r"\D", "", str(r["national_id"] or ""))
            c.execute("UPDATE searches SET id_hash=?, national_id=? WHERE id=?",
                      (_hash_id(full), mask_id(r["national_id"]), r["id"]))


def _maybe_add_column(conn, table, col, typedef):
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    if col not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typedef}")


# ──────────────── audit log (เหตุการณ์สำคัญด้านความปลอดภัย/การจัดการ) ────────────────

def log_audit(action, detail="", user_id=0, username="", ip=""):
    """บันทึกเหตุการณ์สำคัญ (ล็อกอิน/ออก, อัปเดตโปรแกรม, ล้างข้อมูล, จัดการสมาชิก, ตั้งรหัสยืนยัน)

    best-effort — ห้าม throw ออกไปทำให้การกระทำหลักล้ม
    """
    now = datetime.now().isoformat(timespec="seconds")
    try:
        with _lock, get_conn() as c:
            c.execute(
                "INSERT INTO audit_log(ts,user_id,username,action,detail,ip) VALUES(?,?,?,?,?,?)",
                (now, int(user_id or 0), username or "", str(action),
                 str(detail or "")[:500], str(ip or "")[:64]),
            )
    except Exception:
        pass


def get_audit_log(limit=200, offset=0):
    """ดึงรายการ audit ล่าสุดก่อน (ใหม่→เก่า)"""
    with get_conn() as c:
        rows = c.execute(
            "SELECT id,ts,user_id,username,action,detail,ip FROM audit_log "
            "ORDER BY id DESC LIMIT ? OFFSET ?",
            (int(limit), int(offset)),
        ).fetchall()
    return [dict(r) for r in rows]


# ──────────────── user management ────────────────

def _hash_pw(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                               bytes.fromhex(salt), _ITERATIONS).hex()


def create_user(username, password, display_name="", role="member"):
    salt = secrets.token_hex(16)
    pw_hash = _hash_pw(password, salt)
    now = datetime.now().isoformat(timespec="seconds")
    with _lock, get_conn() as c:
        c.execute(
            "INSERT INTO users(username,password_hash,salt,display_name,role,created_at)"
            " VALUES(?,?,?,?,?,?)",
            (username, pw_hash, salt, display_name, role, now),
        )
        return c.execute("SELECT last_insert_rowid()").fetchone()[0]


def verify_user(username, password):
    with get_conn() as c:
        row = c.execute(
            "SELECT * FROM users WHERE username=? AND active=1", (username,)
        ).fetchone()
    if not row:
        return None
    expected = row["password_hash"]
    got = _hash_pw(password, row["salt"])
    if secrets.compare_digest(expected, got):
        return dict(row)
    return None


def get_user(user_id):
    with get_conn() as c:
        row = c.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    return dict(row) if row else None


def list_users():
    with get_conn() as c:
        rows = c.execute(
            "SELECT id,username,display_name,role,active,created_at,rate_per_name FROM users ORDER BY id"
        ).fetchall()
    return [dict(r) for r in rows]


def update_user(user_id, **fields):
    allowed = {"display_name", "role", "active", "permissions", "rate_per_name"}
    sets = []
    vals = []
    for k, v in fields.items():
        if k in allowed:
            sets.append(f"{k}=?")
            vals.append(v)
    if not sets:
        return
    vals.append(user_id)
    with _lock, get_conn() as c:
        c.execute(f"UPDATE users SET {','.join(sets)} WHERE id=?", vals)


def change_user_password(user_id, new_password):
    salt = secrets.token_hex(16)
    pw_hash = _hash_pw(new_password, salt)
    with _lock, get_conn() as c:
        c.execute("UPDATE users SET password_hash=?,salt=? WHERE id=?",
                  (pw_hash, salt, user_id))


def delete_user(user_id):
    """ลบสมาชิกออกจากระบบจริง พร้อมถอดออกจากทุกทีม"""
    with _lock, get_conn() as c:
        c.execute("DELETE FROM team_members WHERE user_id=?", (user_id,))
        c.execute("DELETE FROM users WHERE id=?", (user_id,))


def count_super_admins(exclude_id=None):
    q = "SELECT COUNT(*) n FROM users WHERE role='super_admin' AND active=1"
    args = ()
    if exclude_id is not None:
        q += " AND id<>?"
        args = (exclude_id,)
    with get_conn() as c:
        r = c.execute(q, args).fetchone()
    return r["n"]


def has_any_user():
    with get_conn() as c:
        r = c.execute("SELECT COUNT(*) n FROM users").fetchone()
    return r["n"] > 0


# ──────────────── รหัสยืนยัน (สำหรับล้างทั้งหมด/แก้ไขจำนวน) ────────────────

def set_action_code(code):
    """ตั้ง/ลบรหัสยืนยัน (code ว่าง = ลบรหัส)"""
    now = datetime.now().isoformat(timespec="seconds")
    with _lock, get_conn() as c:
        if not code:
            c.execute("UPDATE secure_config SET code_hash=NULL, code_salt=NULL, updated_at=? WHERE id=1", (now,))
        else:
            salt = secrets.token_hex(16)
            c.execute("UPDATE secure_config SET code_hash=?, code_salt=?, updated_at=? WHERE id=1",
                      (_hash_pw(code, salt), salt, now))


def has_action_code():
    with get_conn() as c:
        r = c.execute("SELECT code_hash FROM secure_config WHERE id=1").fetchone()
    return bool(r and r["code_hash"])


def verify_action_code(code):
    if not code:
        return False
    with get_conn() as c:
        r = c.execute("SELECT code_hash, code_salt FROM secure_config WHERE id=1").fetchone()
    if not r or not r["code_hash"]:
        return False
    return secrets.compare_digest(r["code_hash"], _hash_pw(code, r["code_salt"]))


# ──────────────── ล้างข้อมูล ────────────────

def clear_search_history(user_id=None):
    """ล้างประวัติการค้น — ถ้าระบุ user_id ลบเฉพาะของคนนั้น, ไม่ระบุ=ลบทั้งหมด"""
    with _lock, get_conn() as c:
        if user_id:
            c.execute("DELETE FROM searches WHERE user_id=?", (user_id,))
            c.execute("DELETE FROM runs WHERE user_id=?", (user_id,))
            c.execute("DELETE FROM billing_adjust WHERE user_id=?", (user_id,))
        else:
            c.execute("DELETE FROM searches")
            c.execute("DELETE FROM runs")
            c.execute("DELETE FROM billing_adjust")
            c.execute("DELETE FROM summary_adjust")
            c.execute("DELETE FROM sqlite_sequence WHERE name IN ('searches','runs')")


def clear_all_data():
    """ล้างข้อมูลการค้นทั้งระบบ (เก็บ users/teams/config/รหัส)"""
    clear_search_history(user_id=None)


# ──────────────── billing ────────────────

def get_billing_rate():
    with get_conn() as c:
        r = c.execute("SELECT rate_per_name FROM billing_config WHERE id=1").fetchone()
    return r["rate_per_name"] if r else 0.0


def set_billing_rate(rate):
    with _lock, get_conn() as c:
        c.execute("UPDATE billing_config SET rate_per_name=? WHERE id=1", (rate,))


def get_adjust(user_id, ym):
    with get_conn() as c:
        r = c.execute(
            "SELECT adj_count, adj_amount, note FROM billing_adjust WHERE user_id=? AND ym=?",
            (user_id, ym),
        ).fetchone()
    return dict(r) if r else None


def set_adjust(user_id, ym, adj_count=None, adj_amount=None, note=""):
    """ตั้ง/ลบค่าแก้ไขจำนวนค้น & ยอดเงิน รายคนต่อเดือน (None = ใช้ค่าคำนวณจริง)"""
    now = datetime.now().isoformat(timespec="seconds")
    with _lock, get_conn() as c:
        if adj_count is None and adj_amount is None and not note:
            c.execute("DELETE FROM billing_adjust WHERE user_id=? AND ym=?", (user_id, ym))
        else:
            c.execute(
                "INSERT INTO billing_adjust(user_id,ym,adj_count,adj_amount,note,updated_at)"
                " VALUES(?,?,?,?,?,?)"
                " ON CONFLICT(user_id,ym) DO UPDATE SET"
                " adj_count=excluded.adj_count, adj_amount=excluded.adj_amount,"
                " note=excluded.note, updated_at=excluded.updated_at",
                (user_id, ym, adj_count, adj_amount, note, now),
            )


def _apply_adjust(user_id, ym, raw_count, rate):
    """คืน (count, amount, adjusted_bool, note) หลังใช้ override ถ้ามี"""
    adj = get_adjust(user_id, ym)
    count = raw_count
    amount = round(raw_count * rate, 2)
    adjusted = False
    note = ""
    if adj:
        note = adj.get("note") or ""
        if adj.get("adj_count") is not None:
            count = adj["adj_count"]
            amount = round(count * rate, 2)
            adjusted = True
        if adj.get("adj_amount") is not None:
            amount = round(adj["adj_amount"], 2)
            adjusted = True
    return count, amount, adjusted, note


def effective_rate_for_user(user_id, team_rate=None):
    """อัตราที่ใช้จริง: เฉพาะคน > เฉพาะทีม > ทั่วไป"""
    user = get_user(user_id) if user_id else None
    if user and user.get("rate_per_name") is not None:
        return user["rate_per_name"]
    if team_rate is not None:
        return team_rate
    return get_billing_rate()


def billing_daily(ym, user_id=None, rate_override=None):
    rate = rate_override if rate_override is not None else effective_rate_for_user(user_id)
    with get_conn() as c:
        if user_id:
            rows = c.execute(
                "SELECT substr(ts,1,10) d, COUNT(*) cnt"
                " FROM searches WHERE ym=? AND user_id=? GROUP BY d ORDER BY d",
                (ym, user_id),
            ).fetchall()
        else:
            rows = c.execute(
                "SELECT substr(ts,1,10) d, COUNT(*) cnt"
                " FROM searches WHERE ym=? GROUP BY d ORDER BY d", (ym,),
            ).fetchall()
    return [{"date": r["d"], "count": r["cnt"], "amount": round(r["cnt"] * rate, 2)} for r in rows]


def billing_monthly_summary(ym):
    with get_conn() as c:
        rows = c.execute(
            "SELECT user_id, COUNT(*) cnt FROM searches WHERE ym=? GROUP BY user_id",
            (ym,),
        ).fetchall()
        # รวม user ที่ถูกตั้ง override สำหรับเดือนนี้ แม้ไม่มีการค้นจริง
        adj_ids = [r["user_id"] for r in c.execute(
            "SELECT user_id FROM billing_adjust WHERE ym=?", (ym,)).fetchall()]
    raw = {r["user_id"]: r["cnt"] for r in rows}
    for uid in adj_ids:
        raw.setdefault(uid, 0)
    global_rate = get_billing_rate()
    result = []
    for user_id, cnt in sorted(raw.items(), key=lambda x: x[0] or 0):
        user = get_user(user_id) if user_id else None
        rate = effective_rate_for_user(user_id)
        count, amount, adjusted, note = _apply_adjust(user_id, ym, cnt, rate)
        result.append({
            "user_id": user_id,
            "username": user["username"] if user else "(ระบบ)",
            "display_name": user["display_name"] if user else "",
            "count": count,
            "raw_count": cnt,
            "rate": rate,
            "global_rate": global_rate,
            "amount": amount,
            "adjusted": adjusted,
            "note": note,
        })
    return result


def billing_user_monthly(ym, user_id):
    rate = effective_rate_for_user(user_id)
    daily = billing_daily(ym, user_id, rate_override=rate)
    raw_count = sum(d["count"] for d in daily)
    total_count, total_amount, adjusted, note = _apply_adjust(user_id, ym, raw_count, rate)
    return {
        "daily": daily,
        "total_count": total_count,
        "raw_count": raw_count,
        "total_amount": total_amount,
        "rate": rate,
        "adjusted": adjusted,
        "note": note,
    }


# ──────────────── teams ────────────────

def create_team(name, rate_per_name=None):
    now = datetime.now().isoformat(timespec="seconds")
    with _lock, get_conn() as c:
        c.execute("INSERT INTO teams(name, rate_per_name, created_at) VALUES(?,?,?)",
                  (name, rate_per_name, now))
        return c.execute("SELECT last_insert_rowid()").fetchone()[0]


def get_team(team_id):
    with get_conn() as c:
        row = c.execute("SELECT * FROM teams WHERE id=?", (team_id,)).fetchone()
    return dict(row) if row else None


def list_teams():
    with get_conn() as c:
        teams = c.execute("SELECT * FROM teams ORDER BY id").fetchall()
    result = []
    for t in teams:
        members = _team_members(t["id"])
        result.append({
            "id": t["id"], "name": t["name"],
            "rate_per_name": t["rate_per_name"],
            "created_at": t["created_at"], "members": members,
        })
    return result


def teams_for_user(user_id):
    """คืนรายการทีมที่ผู้ใช้คนนี้เป็นสมาชิก"""
    with get_conn() as c:
        rows = c.execute(
            "SELECT t.id FROM team_members tm"
            " JOIN teams t ON t.id=tm.team_id WHERE tm.user_id=? ORDER BY t.id",
            (user_id,),
        ).fetchall()
    return [r["id"] for r in rows]


def _team_members(team_id):
    with get_conn() as c:
        rows = c.execute(
            "SELECT u.id, u.username, u.display_name, u.rate_per_name"
            " FROM team_members tm"
            " JOIN users u ON u.id=tm.user_id WHERE tm.team_id=?", (team_id,)
        ).fetchall()
    return [dict(r) for r in rows]


def update_team(team_id, name=None, rate_per_name="__skip__"):
    sets, vals = [], []
    if name is not None:
        sets.append("name=?"); vals.append(name)
    if rate_per_name != "__skip__":
        sets.append("rate_per_name=?"); vals.append(rate_per_name)
    if not sets:
        return
    vals.append(team_id)
    with _lock, get_conn() as c:
        c.execute(f"UPDATE teams SET {','.join(sets)} WHERE id=?", vals)


def delete_team(team_id):
    with _lock, get_conn() as c:
        c.execute("DELETE FROM team_members WHERE team_id=?", (team_id,))
        c.execute("DELETE FROM teams WHERE id=?", (team_id,))


def set_team_members(team_id, user_ids):
    with _lock, get_conn() as c:
        c.execute("DELETE FROM team_members WHERE team_id=?", (team_id,))
        for uid in user_ids:
            c.execute("INSERT OR IGNORE INTO team_members(team_id, user_id) VALUES(?,?)",
                      (team_id, uid))


def team_billing(team_id, ym):
    team = get_team(team_id)
    members = _team_members(team_id)
    if not members or not team:
        return {"members": [], "daily_all": [], "total_count": 0, "total_amount": 0,
                "per_person": 0, "rate": get_billing_rate(), "team_rate": None}
    team_rate = team.get("rate_per_name")
    global_rate = get_billing_rate()
    member_data = []
    total_amount = 0
    total_count = 0
    for m in members:
        rate = effective_rate_for_user(m["id"], team_rate)
        with get_conn() as c:
            days = c.execute(
                "SELECT substr(ts,1,10) d, COUNT(*) cnt"
                " FROM searches WHERE ym=? AND user_id=? GROUP BY d ORDER BY d",
                (ym, m["id"]),
            ).fetchall()
        daily = [{"date": r["d"], "count": r["cnt"], "amount": round(r["cnt"] * rate, 2)}
                 for r in days]
        raw_cnt = sum(d["count"] for d in daily)
        cnt, amt, adjusted, note = _apply_adjust(m["id"], ym, raw_cnt, rate)
        total_count += cnt
        total_amount += amt
        member_data.append({
            "user_id": m["id"],
            "username": m["username"],
            "display_name": m["display_name"],
            "rate": rate,
            "count": cnt,
            "raw_count": raw_cnt,
            "amount": round(amt, 2),
            "adjusted": adjusted,
            "note": note,
            "daily": daily,
        })
    total_amount = round(total_amount, 2)
    n = len(members)
    per_person = round(total_amount / n, 2) if n else 0
    return {
        "members": member_data,
        "total_count": total_count,
        "total_amount": total_amount,
        "per_person": per_person,
        "member_count": n,
        "rate": global_rate,
        "team_rate": team_rate,
    }


# ──────────────── การเรียนรู้/จดจำรูปแบบไฟล์ ────────────────

def get_file_format(sig):
    """คืน mapping ที่จำไว้สำหรับลายเซ็นรูปแบบไฟล์นี้ (id_col/out_col/start_row) หรือ None"""
    if not sig:
        return None
    with get_conn() as c:
        r = c.execute("SELECT * FROM file_formats WHERE sig=?", (sig,)).fetchone()
    return dict(r) if r else None


def save_file_format(sig, id_col, out_col, start_row, headers=""):
    """บันทึก/อัปเดตรูปแบบไฟล์ที่เรียนรู้ (นับ hits เพิ่มขึ้นเมื่อเจอซ้ำ)"""
    if not sig:
        return
    now = datetime.now().isoformat(timespec="seconds")
    with _lock, get_conn() as c:
        c.execute(
            "INSERT INTO file_formats(sig,id_col,out_col,start_row,headers,hits,updated_at)"
            " VALUES(?,?,?,?,?,1,?)"
            " ON CONFLICT(sig) DO UPDATE SET"
            " id_col=excluded.id_col, out_col=excluded.out_col,"
            " start_row=excluded.start_row, headers=excluded.headers,"
            " hits=file_formats.hits+1, updated_at=excluded.updated_at",
            (sig, id_col, out_col, start_row, headers, now),
        )


def list_file_formats():
    with get_conn() as c:
        rows = c.execute("SELECT * FROM file_formats ORDER BY hits DESC, updated_at DESC").fetchall()
    return [dict(r) for r in rows]


# ──────────────── existing functions ────────────────

def log_search(account, file, row, national_id, outcome, case_count=0, detail="", user_id=0):
    now = datetime.now()
    # ปิดข้อมูล: เก็บเลขบัตรแบบปิดบัง 70% + เก็บ hash (salted) ไว้นับจำนวน (ไม่เก็บเลขเต็มลงฐานข้อมูล)
    full = re.sub(r"\D", "", str(national_id or ""))
    id_hash = _hash_id(full)
    masked = mask_id(national_id)
    with _lock, get_conn() as c:
        c.execute(
            "INSERT INTO searches(ts,ym,account,file,row,national_id,outcome,case_count,detail,user_id,id_hash)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (now.isoformat(timespec="seconds"), now.strftime("%Y-%m"),
             account, file, row, masked, outcome, case_count, detail[:500], user_id, id_hash),
        )


def start_run(account, files, user_id=0):
    now = datetime.now().isoformat(timespec="seconds")
    with _lock, get_conn() as c:
        cur = c.execute(
            "INSERT INTO runs(started,account,files,status,user_id) VALUES(?,?,?,?,?)",
            (now, account, files, "running", user_id),
        )
        return cur.lastrowid


def finish_run(run_id, total, found, notfound, errors, status="done"):
    now = datetime.now().isoformat(timespec="seconds")
    with _lock, get_conn() as c:
        c.execute(
            "UPDATE runs SET ended=?,total=?,found=?,notfound=?,errors=?,status=? WHERE id=?",
            (now, total, found, notfound, errors, status, run_id),
        )


def get_summary_adjust(ym):
    """คืนค่าที่ Super Admin แก้ไขจำนวนสรุปรายเดือนไว้ (หรือ None ถ้าไม่มี)"""
    with get_conn() as c:
        r = c.execute(
            "SELECT total,found,notfound,error,cases,note FROM summary_adjust WHERE ym=?",
            (ym,),
        ).fetchone()
    return dict(r) if r else None


def set_summary_adjust(ym, total=None, found=None, notfound=None, error=None, cases=None, note=""):
    """ตั้ง/ลบค่าแก้ไขจำนวนสรุปรายเดือน (ทุกช่อง None และไม่มี note = ลบ กลับไปใช้ค่าจริง)"""
    now = datetime.now().isoformat(timespec="seconds")
    with _lock, get_conn() as c:
        if all(v is None for v in (total, found, notfound, error, cases)) and not note:
            c.execute("DELETE FROM summary_adjust WHERE ym=?", (ym,))
        else:
            c.execute(
                "INSERT INTO summary_adjust(ym,total,found,notfound,error,cases,note,updated_at)"
                " VALUES(?,?,?,?,?,?,?,?)"
                " ON CONFLICT(ym) DO UPDATE SET total=excluded.total, found=excluded.found,"
                " notfound=excluded.notfound, error=excluded.error, cases=excluded.cases,"
                " note=excluded.note, updated_at=excluded.updated_at",
                (ym, total, found, notfound, error, cases, note, now),
            )


def month_totals(ym):
    with get_conn() as c:
        rows = c.execute(
            "SELECT outcome, COUNT(*) n, COALESCE(SUM(case_count),0) cc"
            " FROM searches WHERE ym=? GROUP BY outcome", (ym,)
        ).fetchall()
    out = {"found": 0, "notfound": 0, "error": 0, "cases": 0, "total": 0}
    for r in rows:
        out[r["outcome"]] = r["n"]
        out["total"] += r["n"]
        if r["outcome"] == "found":
            out["cases"] = r["cc"]
    # ใช้ค่าที่ Super Admin แก้ไขทับ (ถ้ามี) — เก็บค่าจริงไว้ใน raw/adjusted เพื่ออ้างอิง
    adj = get_summary_adjust(ym)
    if adj:
        out["raw"] = {k: out[k] for k in ("total", "found", "notfound", "error", "cases")}
        out["adjusted"] = True
        out["note"] = adj.get("note") or ""
        for k in ("total", "found", "notfound", "error", "cases"):
            if adj.get(k) is not None:
                out[k] = adj[k]
    return out


def month_by_account(ym):
    with get_conn() as c:
        rows = c.execute(
            "SELECT COALESCE(account,'(ไม่ระบุ)') account,"
            " SUM(outcome='found') found, SUM(outcome='notfound') notfound,"
            " SUM(outcome='error') error, COUNT(*) total"
            " FROM searches WHERE ym=? GROUP BY account ORDER BY total DESC", (ym,)
        ).fetchall()
    return [dict(r) for r in rows]


def daily_series(ym):
    with get_conn() as c:
        rows = c.execute(
            "SELECT substr(ts,1,10) d, SUM(outcome='found') found, COUNT(*) total"
            " FROM searches WHERE ym=? GROUP BY d ORDER BY d", (ym,)
        ).fetchall()
    return [dict(r) for r in rows]


def available_months():
    with get_conn() as c:
        rows = c.execute(
            "SELECT DISTINCT ym FROM searches ORDER BY ym DESC"
        ).fetchall()
    return [r["ym"] for r in rows]


def recent_searches(limit=50):
    with get_conn() as c:
        rows = c.execute(
            "SELECT ts,account,file,row,national_id,outcome,case_count,detail"
            " FROM searches ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def recent_runs(limit=20):
    with get_conn() as c:
        rows = c.execute(
            "SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def overall_stats():
    with get_conn() as c:
        r = c.execute(
            "SELECT COUNT(*) total, SUM(outcome='found') found,"
            " SUM(outcome='notfound') notfound, SUM(outcome='error') error"
            " FROM searches"
        ).fetchone()
    return dict(r) if r else {}


def count_searched_ids(file_pattern):
    # นับจำนวนรายชื่อไม่ซ้ำจาก hash (คงถูกต้องแม้เลขบัตรถูกปิดบัง), สำรองด้วย national_id
    with get_conn() as c:
        r = c.execute(
            "SELECT COUNT(DISTINCT COALESCE(NULLIF(id_hash,''), national_id)) n"
            " FROM searches WHERE file LIKE ?",
            (f"%{file_pattern}%",),
        ).fetchone()
    return r["n"] if r else 0


def last_result_for(national_id):
    """ดึงผลค้นล่าสุดที่ 'พบคดี' ของเลขบัตรนี้ (จับคู่ด้วย id_hash แบบ salted) —
    ใช้เป็นตัวช่วยกรอกในช่องทางสำรอง (โหมดกรอกมือ). คืน dict {ts,outcome,case_count,detail}
    หรือ None ถ้าไม่เคยค้นพบ. เลขบัตรเต็มไม่ถูกเก็บ แต่ hash เป็น deterministic จึงจับคู่ได้"""
    full = re.sub(r"\D", "", str(national_id or ""))
    if not full:
        return None
    h = _hash_id(full)
    if not h:
        return None
    with get_conn() as c:
        r = c.execute(
            "SELECT ts,outcome,case_count,detail FROM searches"
            " WHERE id_hash=? AND outcome='found' ORDER BY id DESC LIMIT 1",
            (h,),
        ).fetchone()
    return dict(r) if r else None
