"""CRIMES Search — เว็บแอปควบคุมการค้นอัตโนมัติ (รันบนเครื่องผู้ใช้)
ระบบสมาชิก Super Admin + Member พร้อมระบบคิดค่าใช้จ่าย
"""
import hashlib
import json
import re
import shutil
import sys
import tempfile
import threading
import urllib.request
import zipfile
from datetime import timedelta
from functools import wraps
from pathlib import Path
from urllib.parse import urlparse

from flask import Flask, jsonify, redirect, request, send_file, session
from werkzeug.utils import secure_filename

# ให้ backend/ อยู่บน import path เสมอ (รองรับทั้ง `python backend/server.py` และ `python -m backend.server`)
sys.path.insert(0, str(Path(__file__).resolve().parent))

import config  # noqa: E402
import auth  # noqa: E402
import db  # noqa: E402
import engine  # noqa: E402  (เครื่องมือค้นอัตโนมัติ — เดิมชื่อ crimes_auto)
from worker import manager  # noqa: E402

UPLOAD_DIR = config.UPLOAD_DIR

# ล็อกกันการ "เริ่มรอบใหม่" ทำงานซ้อนกัน (กดปุ่มซ้ำเร็ว ๆ)
_reset_lock = threading.Lock()
# ล็อกกันการอัปเดตออนไลน์ทำงานซ้อนกัน (กันไฟล์เสียหายจากการก๊อปทับพร้อมกัน)
_update_lock = threading.Lock()

# ตัวเรียกรีสตาร์ทแอป — desktop.py จะตั้งค่าให้เมื่อรันเป็นโปรแกรมเดสก์ท็อป
# (รันแบบเซิร์ฟเวอร์เปล่าจะเป็น None → ไม่รีสตาร์ทอัตโนมัติ ให้ผู้ใช้เปิดใหม่เอง)
RESTART_HOOK = None


def _trigger_restart():
    try:
        if callable(RESTART_HOOK):
            RESTART_HOOK()
    except Exception as e:
        print("restart hook error:", e)

# frontend แยกโฟลเดอร์ — ชี้ Flask ไปที่ ../frontend
app = Flask(
    __name__,
    template_folder=str(config.TEMPLATE_DIR),
    static_folder=str(config.STATIC_DIR),
)
app.secret_key = auth.get_secret_key()
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024  # 64MB
# อายุของ session แบบ "จดจำการเข้าใช้งาน" (เมื่อผู้ใช้เลือกจดจำรหัส CRIMES AUTO)
app.permanent_session_lifetime = timedelta(days=30)

db.init_db()


# ---------------- auth helpers ----------------
def login_required(f):
    @wraps(f)
    def wrap(*a, **k):
        if not session.get("user_id"):
            if request.path.startswith("/api/"):
                return jsonify({"error": "unauthorized"}), 401
            return redirect("/")
        return f(*a, **k)
    return wrap


def admin_required(f):
    @wraps(f)
    def wrap(*a, **k):
        if not session.get("user_id"):
            if request.path.startswith("/api/"):
                return jsonify({"error": "unauthorized"}), 401
            return redirect("/")
        if session.get("role") != "super_admin":
            return jsonify({"error": "ไม่มีสิทธิ์ (ต้องเป็น Super Admin)"}), 403
        return f(*a, **k)
    return wrap


def current_user():
    uid = session.get("user_id")
    if uid:
        return db.get_user(uid)
    return None


def _client_ip():
    fwd = request.headers.get("X-Forwarded-For", "")
    return (fwd.split(",")[0].strip() if fwd else request.remote_addr) or ""


def _audit(action, detail="", username=None):
    """บันทึก audit — ใช้ผู้ใช้ปัจจุบันใน session เว้นแต่ส่ง username มาเอง (เช่น login ล้มเหลว)"""
    db.log_audit(
        action, detail,
        user_id=session.get("user_id") or 0,
        username=username if username is not None else (session.get("username") or ""),
        ip=_client_ip(),
    )


@app.after_request
def no_cache(resp):
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    return resp


# ---------------- pages ----------------
@app.route("/")
def index():
    # เสิร์ฟ Single-Page HTML ไฟล์เดียว — การ login/setup จัดการฝั่ง client ผ่าน JSON API
    return send_file(config.FRONTEND_DIR / "index.html")


# ---------------- API: auth (สำหรับ Single-Page HTML) ----------------
# หมายเหตุ: การ setup/login/logout ทำผ่าน JSON API ด้านล่างทั้งหมด
# (SPA เรียก /api/setup, /api/login, /api/logout) — ไม่มีหน้า HTML ฝั่งเซิร์ฟเวอร์แล้ว
@app.route("/api/auth/state")
def api_auth_state():
    return jsonify({
        "configured": auth.is_configured(),
        "authed": bool(session.get("user_id")),
    })


@app.route("/api/login", methods=["POST"])
def api_login():
    if not auth.is_configured():
        return jsonify({"error": "ยังไม่ได้ตั้งค่าระบบ"}), 400
    data = request.json or {}
    username = (data.get("username") or "").strip()
    pw = data.get("password", "")
    user = db.verify_user(username, pw)
    if not user:
        _audit("login_failed", f"username={username}", username=username)
        return jsonify({"error": "ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง"}), 401
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["role"] = user["role"]
    session["display_name"] = user["display_name"]
    # จดจำการเข้าใช้งาน CRIMES AUTO ถ้าผู้ใช้เลือก (คงล็อกอินได้นานตาม permanent_session_lifetime)
    session.permanent = bool(data.get("remember"))
    _audit("login", f"role={user['role']}")
    return jsonify({"ok": True})


@app.route("/api/setup", methods=["POST"])
def api_setup():
    if auth.is_configured():
        return jsonify({"error": "ระบบถูกตั้งค่าแล้ว"}), 400
    data = request.json or {}
    username = (data.get("username") or "").strip()
    pw = data.get("password", "")
    pw2 = data.get("password2", "")
    display = (data.get("display_name") or "").strip()
    if not username or len(username) < 3:
        return jsonify({"error": "ชื่อผู้ใช้อย่างน้อย 3 ตัวอักษร"}), 400
    if len(pw) < 6:
        return jsonify({"error": "รหัสผ่านอย่างน้อย 6 ตัว"}), 400
    if pw != pw2:
        return jsonify({"error": "รหัสผ่านไม่ตรงกัน"}), 400
    uid = db.create_user(username, pw, display_name=display, role="super_admin")
    session["user_id"] = uid
    session["username"] = username
    session["role"] = "super_admin"
    session["display_name"] = display
    session.permanent = False
    _audit("setup_superadmin", f"username={username}")
    return jsonify({"ok": True})


@app.route("/api/logout", methods=["POST"])
def api_logout():
    _audit("logout")
    session.clear()
    return jsonify({"ok": True})


# ---------------- helper: ตรวจรหัสยืนยัน ----------------
def _check_action_code(data):
    """คืน None ถ้าผ่าน, หรือ (response, status) ถ้าไม่ผ่าน"""
    if not db.has_action_code():
        return jsonify({"error": "Super Admin ยังไม่ได้ตั้งรหัสยืนยัน (ตั้งที่หน้าตั้งค่า)"}), 400
    if not db.verify_action_code((data or {}).get("code", "")):
        return jsonify({"error": "รหัสยืนยันไม่ถูกต้อง"}), 403
    return None


# ---------------- API: รหัสยืนยัน ----------------
@app.route("/api/action-code/state")
@login_required
def api_action_code_state():
    return jsonify({"has_code": db.has_action_code()})


@app.route("/api/admin/action-code", methods=["POST"])
@admin_required
def api_set_action_code():
    data = request.json or {}
    code = (data.get("code") or "").strip()
    if code and len(code) < 4:
        return jsonify({"error": "รหัสอย่างน้อย 4 ตัว"}), 400
    db.set_action_code(code)
    _audit("set_action_code", "cleared" if not code else "updated")
    return jsonify({"ok": True, "has_code": db.has_action_code()})


# ---------------- API: ล้างข้อมูล ----------------
@app.route("/api/clear/searches", methods=["POST"])
@login_required
def api_clear_searches():
    """ล้างประวัติการค้น — สมาชิก: ของตัวเอง / Super Admin: ทั้งระบบ"""
    if session.get("role") == "super_admin":
        db.clear_search_history(user_id=None)
        scope = "all"
    else:
        db.clear_search_history(user_id=session.get("user_id"))
        scope = "self"
    _audit("clear_searches", f"scope={scope}")
    return jsonify({"ok": True, "scope": scope})


@app.route("/api/clear/all", methods=["POST"])
@login_required
def api_clear_all():
    """ล้างทุกอย่าง (ประวัติ+คิว+ไฟล์อัปโหลด) — ต้องใส่รหัสยืนยัน"""
    data = request.json or {}
    err = _check_action_code(data)
    if err:
        return err
    db.clear_all_data()
    engine.save_queue([])
    removed = 0
    for f in config.UPLOAD_DIR.glob("*.xlsx"):
        try:
            f.unlink()
            removed += 1
        except OSError:
            pass
    _audit("clear_all", f"uploads_removed={removed}")
    return jsonify({"ok": True, "uploads_removed": removed})


# ---------------- API: queue & upload ----------------
@app.route("/api/queue")
@login_required
def api_queue():
    jobs = engine.load_queue()
    for j in jobs:
        p = Path(j["path"])
        total = _file_info(p, j.get("id_col", "B"),
                           start_row=int(j.get("start_row", 2) or 2),
                           end_row=j.get("end_row"))
        searched = db.count_searched_ids(p.name)
        j["total_rows"] = total or 0
        j["searched"] = searched
        j["done"] = (total is not None and total > 0 and searched >= total)
    return jsonify(jobs)


@app.route("/api/upload", methods=["POST"])
@login_required
def api_upload():
    if "file" not in request.files:
        return jsonify({"error": "ไม่มีไฟล์"}), 400
    f = request.files["file"]
    if not f.filename:
        return jsonify({"error": "ไม่มีไฟล์"}), 400
    if not f.filename.lower().endswith(".xlsx"):
        return jsonify({"error": "ต้องเป็นไฟล์ .xlsx"}), 400
    safe = secure_filename(f.filename) or "upload.xlsx"
    if not safe.lower().endswith(".xlsx"):
        safe += ".xlsx"
    dest = UPLOAD_DIR / f.filename.replace("/", "_").replace("\\", "_")
    try:
        f.save(dest)
    except Exception:
        dest = UPLOAD_DIR / safe
        f.save(dest)

    # ── นำเข้าไฟล์แบบอัจฉริยะ: จำรูปแบบไฟล์ที่เคยเจอ + ตรวจจับคอลัมน์เลขบัตร 13 หลักอัตโนมัติ ──
    # ลำดับความสำคัญของคอลัมน์:  ระบุเอง(manual) > รูปแบบที่จำไว้(learned) > ตรวจจับ(detected)
    manual_id = (request.form.get("id_col") or "").strip().upper()
    manual_out = (request.form.get("out_col") or "").strip().upper()
    manual_name_col = (request.form.get("name_col") or "").strip().upper()
    manual_surname_col = (request.form.get("surname_col") or "").strip().upper()
    sr_form = request.form.get("start_row")
    er = request.form.get("end_row")

    # ลายเซ็นรูปแบบไฟล์จากหัวตาราง + สิ่งที่เคยเรียนรู้ไว้
    signature, headers = None, {}
    try:
        signature, headers = engine.read_header_signature(dest)
    except Exception:
        signature, headers = None, {}
    learned = db.get_file_format(signature) if signature else None

    detected = None
    source = "manual"          # manual | learned | detected
    id_col = manual_id
    out_col = manual_out
    start_row = None
    if sr_form:
        try:
            start_row = int(sr_form)
        except ValueError:
            start_row = None

    # เติมจากรูปแบบที่จำไว้ก่อน (ถ้าผู้ใช้ไม่ได้ระบุเอง)
    if learned and (not id_col or not out_col or start_row is None):
        if not manual_id:
            source = "learned"
        id_col = id_col or (learned.get("id_col") or "")
        out_col = out_col or (learned.get("out_col") or "")
        if start_row is None and learned.get("start_row"):
            start_row = learned["start_row"]

    # ยังไม่มีคอลัมน์เลขบัตร → ตรวจจับอัตโนมัติ (หาเลข 13 หลัก)
    if not id_col:
        try:
            detected = engine.detect_columns(dest)
        except Exception:
            detected = None
        if detected:
            source = "detected"
            id_col = detected["id_col"]
            out_col = out_col or detected["out_col"]
            if start_row is None:
                start_row = detected.get("start_row")

    if not id_col:
        # ตรวจไม่พบและไม่เคยจำ — ลบไฟล์ที่เพิ่งอัปโหลด แล้วแจ้งผู้ใช้
        try:
            dest.unlink()
        except OSError:
            pass
        return jsonify({"error": (
            "ตรวจไม่พบคอลัมน์เลขบัตรประชาชน 13 หลักในไฟล์นี้ — "
            "โปรดตรวจสอบว่ามีคอลัมน์เลขบัตร 13 หลัก หรือระบุคอลัมน์เองในตัวเลือกขั้นสูง")}), 400

    out_col = out_col or "F"
    if start_row is None:
        start_row = 2

    job = {
        "path": str(dest).replace("\\", "/"),
        "id_col": id_col,
        "out_col": out_col,
        "no_year": request.form.get("no_year") == "true",
        "start_row": start_row,
    }
    if er:
        try:
            job["end_row"] = int(er)
        except ValueError:
            pass

    # คอลัมน์ชื่อ/นามสกุล (ไม่บังคับ) — ไว้เติมช่องค้นในโหมดกรอกมือ (ช่องทางสำรอง)
    name_col = manual_name_col or (detected.get("name_col") if detected else "") or ""
    surname_col = manual_surname_col or (detected.get("surname_col") if detected else "") or ""
    # ตรวจจากหัวตารางเสมอ (รวมกรณี learned format ที่ไม่ได้เรียก detect_columns → detected เป็น None)
    if (not name_col or not surname_col) and headers:
        try:
            n2, s2 = engine.pick_name_cols_by_letter(headers)
            name_col = name_col or (n2 or "")
            surname_col = surname_col or (s2 or "")
        except Exception:
            pass
    if name_col:
        job["name_col"] = name_col
    if surname_col:
        job["surname_col"] = surname_col

    # เรียนรู้/จดจำรูปแบบไฟล์นี้ไว้ (ทั้งจากการตรวจจับอัตโนมัติและการที่ผู้ใช้ระบุเอง)
    if signature:
        try:
            headers_txt = json.dumps(headers, ensure_ascii=False)
        except Exception:
            headers_txt = ""
        db.save_file_format(signature, id_col, out_col, start_row, headers_txt)

    jobs = engine.load_queue()
    norm = str(dest.resolve()).replace("\\", "/")
    jobs = [j for j in jobs
            if str(Path(j["path"]).resolve()).replace("\\", "/") != norm]
    jobs.append(job)
    engine.save_queue(jobs)
    info = _file_info(dest, job["id_col"])
    return jsonify({"ok": True, "job": job, "rows": info,
                    "detected": detected, "source": source,
                    "remembered": bool(learned)})


def _file_info(path, id_col, start_row=2, end_row=None):
    # นับจำนวนเลขบัตรในไฟล์แบบเดียวกับที่ worker ค้นจริง (worker._count_rows):
    # เริ่มที่ start_row (1 ถ้าไฟล์ไม่มีหัวตาราง, 2 ถ้ามี) และหยุดที่ช่องว่างแรก/end_row
    try:
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True)
        ws = wb.active
        col = engine.col_letter_to_num(id_col)
        n = 0
        r = int(start_row or 2)
        while True:
            if end_row is not None and r > end_row:
                break
            v = ws.cell(r, col).value
            if v is None or str(v).strip() == "":
                break
            n += 1
            r += 1
        wb.close()
        return n
    except Exception:
        return None


@app.route("/api/queue/remove", methods=["POST"])
@login_required
def api_queue_remove():
    idx = (request.json or {}).get("index")
    jobs = engine.load_queue()
    if isinstance(idx, int) and 1 <= idx <= len(jobs):
        jobs.pop(idx - 1)
        engine.save_queue(jobs)
    return jsonify({"ok": True, "queue": jobs})


@app.route("/api/queue/clear", methods=["POST"])
@login_required
def api_queue_clear():
    engine.save_queue([])
    return jsonify({"ok": True})


# ---------------- API: run control ----------------
@app.route("/api/run/start", methods=["POST"])
@login_required
def api_run_start():
    data = request.json or {}
    select = data.get("select")
    account = (data.get("account") or auth.load_config().get("account") or "").strip()
    jobs = engine.load_queue()
    if not jobs:
        return jsonify({"error": "คิวว่าง"}), 400
    if select:
        jobs = [jobs[i - 1] for i in select if 1 <= i <= len(jobs)]
    if not jobs:
        return jsonify({"error": "ไม่ได้เลือกไฟล์"}), 400
    manager.current_user_id = session.get("user_id", 0)
    speed = auth.load_config().get("search_speed", engine.DEFAULT_SPEED)
    step_mode = bool(data.get("step_mode"))
    # ช่องทางค้น: auto = เว็บหลัก bdasearch (ดีฟอลต์) · ssl = เว็บสำรอง ssl.crimespolice.com
    # (อัตโนมัติ) · manual = กรอกมือ (ช่องทางสำรอง)
    channel = (data.get("channel") or "auto").strip().lower()
    if channel not in ("auto", "ssl", "manual"):
        channel = "auto"
    ssl_use_name = bool(data.get("ssl_use_name"))   # ช่องทาง ssl: ค้นด้วยชื่อ-นามสกุลด้วย
    # บันทึกสเต็ป: ถ้าไม่ส่ง record มา ให้ตามค่า step_mode (โหมดทีละขั้น=บันทึกอัตโนมัติ)
    record = data.get("record")
    record = bool(record) if record is not None else None
    ok, msg = manager.start(jobs, account, speed=speed, step_mode=step_mode,
                            record=record, channel=channel, ssl_use_name=ssl_use_name)
    return jsonify({"ok": ok, "message": msg}), (200 if ok else 409)


@app.route("/api/run/confirm-login", methods=["POST"])
@login_required
def api_confirm_login():
    manager.confirm_login()
    return jsonify({"ok": True})


@app.route("/api/run/step", methods=["POST"])
@login_required
def api_run_step():
    """โหมดทีละขั้น: สั่งทำขั้นต่อไป"""
    manager.next_step()
    return jsonify({"ok": True})


@app.route("/api/run/auto", methods=["POST"])
@login_required
def api_run_auto():
    """สลับจากโหมดทีละขั้นเป็นอัตโนมัติ (เดินต่อเองจนจบ)"""
    manager.set_auto()
    return jsonify({"ok": True})


def _manual_owner_ok():
    """เฉพาะเจ้าของรอบกรอกมือปัจจุบัน + ต้องกำลังรอกรอกอยู่จริง จึงโต้ตอบได้
    (manager เป็น singleton ทั้งเครื่อง — กันสมาชิกคนอื่นเขียนผลลงงานของเจ้าของรอบ)"""
    return bool(manager.awaiting_manual
                and manager.current_user_id
                and session.get("user_id") == manager.current_user_id)


@app.route("/api/run/manual", methods=["POST"])
@login_required
def api_run_manual():
    """ช่องทางสำรอง (กรอกมือ): บันทึกผลของแถวปัจจุบันตามที่ผู้ใช้กรอก
    body = {"cases": [{"charge": str, "year": str?, "case_no": str?}, ...]}"""
    if not _manual_owner_ok():
        return jsonify({"error": "ไม่มีสิทธิ์ หรือไม่มีรายการที่กำลังรอกรอก"}), 403
    manager.submit_manual(request.json or {})
    return jsonify({"ok": True})


@app.route("/api/run/manual-notfound", methods=["POST"])
@login_required
def api_run_manual_notfound():
    """ช่องทางสำรอง: ทำเครื่องหมาย 'ไม่พบคดี' ให้แถวปัจจุบัน"""
    if not _manual_owner_ok():
        return jsonify({"error": "ไม่มีสิทธิ์ หรือไม่มีรายการที่กำลังรอกรอก"}), 403
    manager.manual_notfound()
    return jsonify({"ok": True})


@app.route("/api/run/manual-skip", methods=["POST"])
@login_required
def api_run_manual_skip():
    """ช่องทางสำรอง: ข้ามแถวปัจจุบัน (ไม่เขียนผล)"""
    if not _manual_owner_ok():
        return jsonify({"error": "ไม่มีสิทธิ์ หรือไม่มีรายการที่กำลังรอกรอก"}), 403
    manager.manual_skip()
    return jsonify({"ok": True})


@app.route("/api/run/close-browser", methods=["POST"])
@login_required
def api_run_close_browser():
    """ปิดเบราว์เซอร์ที่เปิดค้างอยู่หลังทำงานเสร็จ"""
    manager.close_browser()
    return jsonify({"ok": True})


@app.route("/api/run/stop", methods=["POST"])
@login_required
def api_run_stop():
    manager.stop()
    return jsonify({"ok": True})


@app.route("/api/run/reset", methods=["POST"])
@login_required
def api_run_reset():
    """เริ่มรอบใหม่ — ล้างคิว + ลบไฟล์อัปโหลดที่ค้างอยู่ + รีเซ็ตสถานะให้พร้อมรับไฟล์ใหม่

    ประวัติการค้นทั้งหมด (ในฐานข้อมูล) ยังถูกเก็บไว้เหมือนเดิม ไม่ถูกลบ
    ปลอดภัยต่อการกดซ้ำหลายครั้ง (serialize ด้วย _reset_lock + ไม่โยน 500)
    """
    with _reset_lock:
        if manager.is_busy():
            return jsonify({"error": "มีงานกำลังทำงานอยู่ — โปรดหยุดก่อนเริ่มรอบใหม่"}), 409
        removed = 0
        try:
            jobs = engine.load_queue()
            up_dir = str(config.UPLOAD_DIR.resolve())
            for j in jobs:
                try:
                    p = Path(j["path"]).resolve()
                    # ลบเฉพาะไฟล์สำเนาในโฟลเดอร์ uploads เท่านั้น (ไม่แตะไฟล์ต้นฉบับของผู้ใช้)
                    if str(p).startswith(up_dir) and p.exists():
                        p.unlink()
                        removed += 1
                except OSError:
                    pass
            engine.save_queue([])
        except Exception:
            # กันไม่ให้เกิด 500 หากคิว/ไฟล์ถูกแตะพร้อมกัน — คิวถูกล้างด้วย reset_round อยู่ดี
            pass
        ok, msg = manager.reset_round()
        if not ok:
            return jsonify({"error": msg}), 409
    return jsonify({"ok": True, "uploads_removed": removed})


# ---------------- API: โหมด recon (ดัก network เพื่อเก็บสเปก API ของ CRIMES) ----------------
# เว็บที่อนุญาตให้ดัก — ทั้งคู่อยู่โดเมน crimespolice.com (เว็บทางการของ CRIMES)
_RECON_URLS = {"ssl": engine.SSL_SEARCH_URL, "bdasearch": engine.SEARCH_URL}


def _recon_domain_ok(url):
    """อนุญาตเฉพาะโดเมน crimespolice.com (กันเผลอสั่งเปิด/ดักโดเมนอื่น)"""
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return False
    return host == "crimespolice.com" or host.endswith(".crimespolice.com")


@app.route("/api/recon/start", methods=["POST"])
@login_required
def api_recon_start():
    """เปิดเบราว์เซอร์ + ดัก XHR/Fetch ระหว่างผู้ใช้ล็อกอิน+ค้นเอง เพื่อเก็บสเปก API
    body = {"site": "ssl"|"bdasearch"}"""
    data = request.json or {}
    site = (data.get("site") or "ssl").strip().lower()
    url = _RECON_URLS.get(site)
    if not url or not _recon_domain_ok(url):
        return jsonify({"error": "เว็บไม่ถูกต้อง (รองรับเฉพาะ ssl / bdasearch)"}), 400
    manager.current_user_id = session.get("user_id", 0)
    account = (auth.load_config().get("account") or "").strip()
    ok, msg = manager.start_recon(url, account)
    return jsonify({"ok": ok, "message": msg}), (200 if ok else 409)


@app.route("/api/recon/stop", methods=["POST"])
@login_required
def api_recon_stop():
    """หยุดดัก network — เขียนไฟล์ JSON + ปิดเบราว์เซอร์"""
    manager.stop_recon()
    return jsonify({"ok": True})


@app.route("/api/recon/download-last")
@login_required
def api_recon_download_last():
    """ดาวน์โหลดไฟล์ recon ล่าสุด (ผู้เก็บดาวน์โหลดเองได้ — ไม่บังคับ Super Admin)"""
    p = engine.recon_path(manager.last_recon)
    if not p:
        return jsonify({"error": "ยังไม่มีไฟล์ recon — เริ่มดัก network แล้วกดหยุดก่อน"}), 404
    _audit("download_recon", f"name={manager.last_recon}")
    return send_file(p, as_attachment=True, download_name=manager.last_recon)


@app.route("/api/status")
@login_required
def api_status():
    st = manager.status()
    # ปิดบังข้อมูลอ่อนไหวของรอบกรอกมือ ให้เห็นเฉพาะเจ้าของรอบ (manager เป็น singleton ทั้งเครื่อง)
    if st.get("awaiting_manual") and session.get("user_id") != manager.current_user_id:
        st["manual_national_id"] = db.mask_id(st.get("manual_national_id", ""))
        st["manual_name"] = ""
        st["manual_suggestion"] = ""
    return jsonify(st)


# ---------------- API: analytics ----------------
@app.route("/api/summary")
@login_required
def api_summary():
    months = db.available_months()
    ym = request.args.get("ym") or (months[0] if months else "")
    return jsonify({
        "ym": ym,
        "months": months,
        "totals": db.month_totals(ym) if ym else {},
        "by_account": db.month_by_account(ym) if ym else [],
        "daily": db.daily_series(ym) if ym else [],
        "overall": db.overall_stats(),
        "can_adjust": session.get("role") == "super_admin",
        "adjust": db.get_summary_adjust(ym) if ym else None,
    })


@app.route("/api/admin/summary/adjust", methods=["POST"])
@admin_required
def api_summary_adjust():
    """แก้ไขจำนวนสรุปบนแดชบอร์ด (ค้นทั้งหมด/พบ/ไม่พบ/ผิดพลาด/จำนวนคดี) รายเดือน
    เฉพาะ Super Admin + ต้องใส่รหัสยืนยัน (รหัสเดียวกับล้างข้อมูลทั้งหมด)
    """
    data = request.json or {}
    err = _check_action_code(data)
    if err:
        return err
    ym = (data.get("ym") or "").strip()
    if not ym:
        return jsonify({"error": "ไม่ระบุเดือน"}), 400

    def _num(v):
        if v is None or v == "":
            return None
        try:
            n = int(v)
            return n if n >= 0 else None
        except (ValueError, TypeError):
            return None

    fields = {k: _num(data.get(k)) for k in ("total", "found", "notfound", "error", "cases")}
    note = (data.get("note") or "").strip()
    db.set_summary_adjust(ym, note=note, **fields)
    return jsonify({"ok": True, "totals": db.month_totals(ym)})


@app.route("/api/recent")
@login_required
def api_recent():
    return jsonify({
        "searches": db.recent_searches(60),
        "runs": db.recent_runs(15),
    })


# ---------------- API: settings ----------------
@app.route("/api/settings", methods=["GET", "POST"])
@login_required
def api_settings():
    cfg = auth.load_config()
    if request.method == "POST":
        data = request.json or {}
        if "display_name" in data:
            new_dn = str(data["display_name"]).strip()
            cfg["display_name"] = new_dn
            uid = session.get("user_id")
            if uid:
                db.update_user(uid, display_name=new_dn)
                session["display_name"] = new_dn
        if "search_speed" in data:
            cfg["search_speed"] = engine.clamp_speed(data["search_speed"])
        # ค่าระดับระบบ (ชื่อหน่วยงาน / การผูกเครือข่าย / URL อัปเดต) — เฉพาะ Super Admin ตั้งได้
        # กันไม่ให้สมาชิกทั่วไปเปลี่ยน bind_host เป็น 0.0.0.0 (เปิดเซิร์ฟเวอร์ออกสู่เครือข่าย)
        is_admin = session.get("role") == "super_admin"
        if is_admin:
            if "account" in data:
                cfg["account"] = str(data["account"]).strip()
            if "bind_host" in data and data["bind_host"] in ("127.0.0.1", "0.0.0.0"):
                cfg["bind_host"] = data["bind_host"]
            if "port" in data:
                try:
                    cfg["port"] = int(data["port"])
                except (ValueError, TypeError):
                    pass
            if "update_url" in data:
                cfg["update_url"] = str(data["update_url"]).strip()
        auth.save_config(cfg)
    user = current_user()
    return jsonify({
        "display_name": user["display_name"] if user else cfg.get("display_name", ""),
        "account": cfg.get("account", ""),
        "bind_host": cfg.get("bind_host", "127.0.0.1"),
        "port": cfg.get("port", 8770),
        "search_speed": engine.clamp_speed(cfg.get("search_speed", engine.DEFAULT_SPEED)),
        "update_url": cfg.get("update_url", ""),
        "version": config.APP_VERSION,
    })


@app.route("/api/password", methods=["POST"])
@login_required
def api_password():
    data = request.json or {}
    uid = session.get("user_id")
    user = db.get_user(uid)
    if not user:
        return jsonify({"error": "ผู้ใช้ไม่พบ"}), 400
    check = db.verify_user(user["username"], data.get("current", ""))
    if not check:
        return jsonify({"error": "รหัสผ่านเดิมไม่ถูกต้อง"}), 400
    new = data.get("new", "")
    if len(new) < 6:
        return jsonify({"error": "รหัสใหม่อย่างน้อย 6 ตัว"}), 400
    db.change_user_password(uid, new)
    return jsonify({"ok": True})


@app.route("/api/download")
@login_required
def api_download():
    path = request.args.get("path", "")
    jobs = engine.load_queue()
    allowed = {str(Path(j["path"]).resolve()) for j in jobs}
    target = str(Path(path).resolve())
    if target not in allowed or not Path(target).exists():
        return jsonify({"error": "ไม่อนุญาต"}), 403
    p = Path(target)
    count = db.count_searched_ids(p.name)
    if count > 0:
        dl_name = f"{p.stem}({count}ชื่อ){p.suffix}"
    else:
        dl_name = p.name
    return send_file(target, as_attachment=True, download_name=dl_name)


# ---------------- API: version / update check ----------------
def _version_tuple(v):
    nums = [int(x) for x in re.findall(r"\d+", v or "")]
    return tuple(nums) if nums else (0,)


def _version_gt(a, b):
    """คืน True ถ้าเวอร์ชัน a ใหม่กว่า b (เทียบตัวเลขทีละส่วน)"""
    ta, tb = list(_version_tuple(a)), list(_version_tuple(b))
    n = max(len(ta), len(tb))
    ta += [0] * (n - len(ta))
    tb += [0] * (n - len(tb))
    return ta > tb


@app.route("/api/version")
@login_required
def api_version():
    """คืนเวอร์ชันปัจจุบัน + ตรวจสอบเวอร์ชันล่าสุดจาก manifest URL (ถ้าตั้งไว้)"""
    cfg = auth.load_config()
    url = (cfg.get("update_url") or "").strip()
    out = {
        "version": config.APP_VERSION,
        "latest": None,
        "update_available": False,
        "notes": "",
        "download_url": "",
        "checked": False,
        "error": "",
    }
    if url:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "CRIMES-AUTO-Updater"})
            with urllib.request.urlopen(req, timeout=5) as r:
                data = json.loads(r.read().decode("utf-8"))
            latest = str(data.get("version", "")).strip()
            out["latest"] = latest
            out["notes"] = str(data.get("notes", ""))[:500]
            out["download_url"] = str(data.get("url", ""))[:500]
            out["checked"] = True
            out["update_available"] = bool(latest) and _version_gt(latest, config.APP_VERSION)
        except Exception as e:
            out["error"] = str(e)[:150]
    return jsonify(out)


def _sha256_file(path, chunk=1 << 20):
    """คำนวณ SHA-256 ของไฟล์ (อ่านทีละบล็อก รองรับไฟล์ใหญ่)"""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(chunk), b""):
            h.update(blk)
    return h.hexdigest()


def _apply_update_from_zip(zippath, dest_app, expected_sha256=None):
    """แตกไฟล์ชุดอัปเดต แล้วก๊อปโฟลเดอร์ app ทับของเดิม (เก็บ data/uploads เดิมไว้)
    คืนเลขเวอร์ชันใหม่ที่ติดตั้ง

    expected_sha256: ถ้าระบุ (มาจากช่อง sha256 ใน manifest) จะตรวจ integrity ของไฟล์
    ก่อนแตก — ไม่ตรงจะยกเลิกทันที กันไฟล์อัปเดตถูกแก้ไข/สลับ/ดาวน์โหลดไม่ครบ
    """
    zippath = Path(zippath)
    # ตรวจ integrity ก่อนแตกไฟล์ (สำคัญ: กันการติดตั้งโค้ดที่ถูกดัดแปลง)
    if expected_sha256:
        actual = _sha256_file(zippath)
        if actual.lower() != str(expected_sha256).strip().lower():
            raise ValueError(
                "checksum (SHA-256) ของไฟล์อัปเดตไม่ตรงกับที่ประกาศใน manifest — "
                "ไฟล์อาจถูกแก้ไขหรือดาวน์โหลดไม่สมบูรณ์ · ยกเลิกการติดตั้งเพื่อความปลอดภัย")
    else:
        print("[update][!] manifest ไม่มีช่อง sha256 — ข้ามการตรวจ integrity "
              "(แนะนำให้ใส่ sha256 ของไฟล์ .zip ใน manifest เพื่อความปลอดภัย)")
    if not zipfile.is_zipfile(zippath):
        raise ValueError("ไฟล์ที่ดาวน์โหลดไม่ใช่ .zip (ตรวจลิงก์ดาวน์โหลดใน manifest)")
    exdir = zippath.parent / "ex"
    with zipfile.ZipFile(zippath) as z:
        z.extractall(exdir)
    # หาโฟลเดอร์ app ที่ถูกต้อง (มี VERSION + backend/server.py)
    app_src = None
    for cand in exdir.rglob("VERSION"):
        if (cand.parent / "backend" / "server.py").exists():
            app_src = cand.parent
            break
    if not app_src:
        raise ValueError("ไม่พบโฟลเดอร์ app ที่ถูกต้องในชุดอัปเดต")
    dest_app = Path(dest_app)
    for item in sorted(app_src.rglob("*")):
        rel = item.relative_to(app_src)
        parts = rel.parts
        if "__pycache__" in parts:
            continue
        # เก็บข้อมูลเดิมของเครื่อง (บัญชี/ประวัติ/ไฟล์อัปโหลด)
        if len(parts) >= 2 and parts[0] == "backend" and parts[1] in ("data", "uploads"):
            continue
        target = dest_app / rel
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)
    return (app_src / "VERSION").read_text(encoding="utf-8").strip()


@app.route("/api/update/apply", methods=["POST"])
@login_required
def api_update_apply():
    """อัปเดตออนไลน์ในตัว: ดาวน์โหลดชุดอัปเดตจาก manifest แล้วติดตั้งทับ (เก็บข้อมูลเดิม)
    ต้องปิด-เปิดโปรแกรมใหม่หลังอัปเดตเพื่อโหลดโค้ดใหม่
    """
    if manager.is_busy():
        return jsonify({"error": "มีงานค้นกำลังทำงานอยู่ — โปรดหยุดก่อนอัปเดต"}), 409
    # กันอัปเดตซ้อนกัน (กดปุ่มรัว/หลายแท็บ) — ไม่บล็อกรอ ถ้ามีตัวกำลังอัปเดตอยู่ให้แจ้งเลย
    if not _update_lock.acquire(blocking=False):
        return jsonify({"error": "กำลังอัปเดตอยู่แล้ว — โปรดรอสักครู่"}), 409
    try:
        cfg = auth.load_config()
        url = (cfg.get("update_url") or "").strip()
        if not url:
            return jsonify({"error": "ยังไม่ได้ตั้ง URL ตรวจสอบอัปเดต (ตั้งได้ที่หน้าตั้งค่า)"}), 400
        # ดึง manifest ล่าสุด
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "CRIMES-AUTO-Updater"})
            with urllib.request.urlopen(req, timeout=10) as r:
                manifest = json.loads(r.read().decode("utf-8"))
        except Exception as e:
            return jsonify({"error": f"ตรวจสอบอัปเดตออนไลน์ไม่ได้: {str(e)[:120]}"}), 502
        latest = str(manifest.get("version", "")).strip()
        dl = str(manifest.get("url", "")).strip()
        sha = str(manifest.get("sha256", "")).strip()
        if not latest or not _version_gt(latest, config.APP_VERSION):
            return jsonify({"error": "ใช้เวอร์ชันล่าสุดอยู่แล้ว"}), 400
        if not dl:
            return jsonify({"error": "manifest ไม่มีลิงก์ดาวน์โหลด (ช่อง url)"}), 400
        # ดาวน์โหลด + ติดตั้ง (ตรวจ SHA-256 ก่อนติดตั้งถ้า manifest ระบุ sha256)
        tmpdir = Path(tempfile.mkdtemp(prefix="crimes_upd_"))
        try:
            zp = tmpdir / "update.zip"
            req = urllib.request.Request(dl, headers={"User-Agent": "CRIMES-AUTO-Updater"})
            with urllib.request.urlopen(req, timeout=90) as r, open(zp, "wb") as f:
                shutil.copyfileobj(r, f)
            new_ver = _apply_update_from_zip(zp, config.PROJECT_DIR, expected_sha256=sha or None)
        except Exception as e:
            return jsonify({"error": f"อัปเดตไม่สำเร็จ: {str(e)[:180]}"}), 500
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        _audit("update_apply", f"{config.APP_VERSION} -> {new_ver}")
        # รีสตาร์ทอัตโนมัติ (ถ้ารันเป็นแอปเดสก์ท็อป) — หน่วง 1.5 วิให้ response ส่งถึงเบราว์เซอร์ก่อน
        restarting = callable(RESTART_HOOK)
        if restarting:
            threading.Timer(1.5, _trigger_restart).start()
        return jsonify({"ok": True, "version": new_ver, "restarting": restarting})
    finally:
        _update_lock.release()


# ---------------- API: user/session info ----------------
@app.route("/api/me")
@login_required
def api_me():
    user = current_user()
    if not user:
        return jsonify({"error": "unauthorized"}), 401
    return jsonify({
        "id": user["id"],
        "username": user["username"],
        "display_name": user["display_name"],
        "role": user["role"],
        "version": config.APP_VERSION,
    })


# ---------------- API: my billing (สมาชิกเห็นเฉพาะของตัวเอง + ทีมตัวเอง) ----------------
@app.route("/api/my/billing")
@login_required
def api_my_billing():
    uid = session.get("user_id")
    ym = request.args.get("ym", "")
    months = db.available_months()
    if not ym and months:
        ym = months[0]
    mine = db.billing_user_monthly(ym, uid) if ym else {"daily": [], "total_count": 0, "total_amount": 0, "rate": db.get_billing_rate()}
    teams = []
    for tid in db.teams_for_user(uid):
        if not ym:
            continue
        tb = db.team_billing(tid, ym)
        team = db.get_team(tid)
        # เผยเฉพาะข้อมูลรวมของทีม + ส่วนของผู้ใช้คนนี้ (ไม่เปิดยอดรายคนของเพื่อนร่วมทีม)
        me_row = next((m for m in tb["members"] if m["user_id"] == uid), None)
        teams.append({
            "id": tid,
            "name": team["name"] if team else "",
            "member_count": tb["member_count"],
            "total_count": tb["total_count"],
            "total_amount": tb["total_amount"],
            "per_person": tb["per_person"],
            "my_count": me_row["count"] if me_row else 0,
            "my_amount": me_row["amount"] if me_row else 0,
            "my_rate": me_row["rate"] if me_row else tb.get("team_rate") or tb["rate"],
        })
    return jsonify({"ym": ym, "months": months, "mine": mine, "teams": teams})


# ---------------- API: admin — member management ----------------
@app.route("/api/admin/members")
@admin_required
def api_admin_members():
    return jsonify(db.list_users())


@app.route("/api/admin/members", methods=["POST"])
@admin_required
def api_admin_member_create():
    data = request.json or {}
    username = (data.get("username") or "").strip()
    password = data.get("password", "")
    display_name = (data.get("display_name") or "").strip()
    role = data.get("role", "member")
    if not username or len(username) < 3:
        return jsonify({"error": "ชื่อผู้ใช้อย่างน้อย 3 ตัวอักษร"}), 400
    if len(password) < 6:
        return jsonify({"error": "รหัสผ่านอย่างน้อย 6 ตัว"}), 400
    if role not in ("super_admin", "member"):
        role = "member"
    try:
        uid = db.create_user(username, password, display_name=display_name, role=role)
        _audit("member_create", f"username={username} role={role} id={uid}")
        return jsonify({"ok": True, "id": uid})
    except Exception as e:
        if "UNIQUE" in str(e):
            return jsonify({"error": "ชื่อผู้ใช้นี้มีอยู่แล้ว"}), 400
        return jsonify({"error": str(e)}), 400


@app.route("/api/admin/members/<int:uid>", methods=["PUT"])
@admin_required
def api_admin_member_update(uid):
    data = request.json or {}
    target = db.get_user(uid)
    if not target:
        return jsonify({"error": "ไม่พบสมาชิก"}), 404
    # กัน Super Admin คนสุดท้ายถูกลดสิทธิ์/ปิดใช้งาน
    demote = ("role" in data and data["role"] == "member" and target["role"] == "super_admin")
    deactivate = ("active" in data and not data["active"] and target["active"])
    if (demote or deactivate) and db.count_super_admins(exclude_id=uid) == 0:
        return jsonify({"error": "ต้องมี Super Admin ที่ใช้งานได้อย่างน้อย 1 คน"}), 400
    fields = {}
    if "display_name" in data:
        fields["display_name"] = str(data["display_name"]).strip()
    if "role" in data and data["role"] in ("super_admin", "member"):
        fields["role"] = data["role"]
    if "active" in data:
        fields["active"] = 1 if data["active"] else 0
    if "rate_per_name" in data:
        v = data["rate_per_name"]
        fields["rate_per_name"] = float(v) if v is not None and v != "" else None
    if fields:
        db.update_user(uid, **fields)
    pw_changed = False
    if "password" in data and data["password"]:
        pw = data["password"]
        if len(pw) < 6:
            return jsonify({"error": "รหัสผ่านอย่างน้อย 6 ตัว"}), 400
        db.change_user_password(uid, pw)
        pw_changed = True
    changed = sorted(set(fields.keys()) | ({"password"} if pw_changed else set()))
    _audit("member_update", f"id={uid} fields={','.join(changed) or 'none'}")
    return jsonify({"ok": True})


@app.route("/api/admin/members/<int:uid>", methods=["DELETE"])
@admin_required
def api_admin_member_delete(uid):
    if uid == session.get("user_id"):
        return jsonify({"error": "ไม่สามารถลบบัญชีตัวเองได้"}), 400
    target = db.get_user(uid)
    if not target:
        return jsonify({"error": "ไม่พบสมาชิก"}), 404
    if target["role"] == "super_admin" and db.count_super_admins(exclude_id=uid) == 0:
        return jsonify({"error": "ลบไม่ได้ — ต้องมี Super Admin อย่างน้อย 1 คน"}), 400
    db.delete_user(uid)
    _audit("member_delete", f"id={uid} username={target['username']}")
    return jsonify({"ok": True})


@app.route("/api/admin/audit")
@admin_required
def api_admin_audit():
    """บันทึกการตรวจสอบ (audit log) — เหตุการณ์สำคัญด้านความปลอดภัย/การจัดการ (Super Admin)"""
    try:
        limit = min(max(int(request.args.get("limit", 200)), 1), 1000)
    except (TypeError, ValueError):
        limit = 200
    try:
        offset = max(int(request.args.get("offset", 0)), 0)
    except (TypeError, ValueError):
        offset = 0
    return jsonify({"entries": db.get_audit_log(limit=limit, offset=offset)})


# ---------------- API: admin — บันทึกโหมดทีละขั้น (ข้อมูลไว้ปรับปรุงระบบ) ----------------
@app.route("/api/admin/recordings")
@admin_required
def api_recordings_list():
    """รายการชุดบันทึกการทำงานโหมดทีละขั้น (ภาพ/HTML แต่ละสเต็ป) — Super Admin"""
    return jsonify({"recordings": engine.list_recordings()})


@app.route("/api/admin/recordings/<name>/download")
@admin_required
def api_recordings_download(name):
    """ดาวน์โหลดชุดบันทึกเป็นไฟล์ .zip (steps.jsonl + ภาพ/HTML แต่ละสเต็ป) — Super Admin"""
    d = engine.recording_path(name)
    if not d:
        return jsonify({"error": "ไม่พบชุดบันทึก"}), 404
    tmp = Path(tempfile.mkdtemp(prefix="crimes_rec_")) / (name + ".zip")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in sorted(d.glob("*")):
                if f.is_file():
                    zf.write(f, arcname=f"{name}/{f.name}")
    except Exception as e:
        return jsonify({"error": f"สร้างไฟล์ zip ไม่สำเร็จ: {str(e)[:120]}"}), 500
    _audit("download_recording", f"name={name}")
    return send_file(tmp, as_attachment=True, download_name=name + ".zip")


# ---------------- API: admin — billing ----------------
@app.route("/api/admin/billing/config", methods=["GET", "POST"])
@admin_required
def api_billing_config():
    if request.method == "POST":
        data = request.json or {}
        rate = data.get("rate_per_name")
        if rate is not None:
            try:
                rate = float(rate)
                if rate >= 0:
                    db.set_billing_rate(rate)
            except (ValueError, TypeError):
                pass
    return jsonify({"rate_per_name": db.get_billing_rate()})


@app.route("/api/admin/billing/summary")
@admin_required
def api_billing_summary():
    ym = request.args.get("ym", "")
    months = db.available_months()
    if not ym and months:
        ym = months[0]
    summary = db.billing_monthly_summary(ym) if ym else []
    total_amount = sum(s["amount"] for s in summary)
    total_count = sum(s["count"] for s in summary)
    return jsonify({
        "ym": ym,
        "months": months,
        "members": summary,
        "total_count": total_count,
        "total_amount": round(total_amount, 2),
        "rate": db.get_billing_rate(),
    })


@app.route("/api/admin/billing/export")
@admin_required
def api_billing_export():
    """ส่งออกสรุปการเงินรายเดือนเป็นไฟล์ Excel (.xlsx) ให้ดาวน์โหลด (Super Admin)"""
    import io

    import openpyxl
    from openpyxl.styles import Alignment, Font

    ym = request.args.get("ym", "")
    months = db.available_months()
    if not ym and months:
        ym = months[0]
    summary = db.billing_monthly_summary(ym) if ym else []

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "สรุปการเงิน"
    ws.append([f"สรุปการเงินประจำเดือน {ym or '(ทั้งหมด)'}"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([])
    headers = ["ลำดับ", "ชื่อผู้ใช้", "ชื่อที่แสดง", "จำนวนค้น",
               "อัตรา/ชื่อ (บาท)", "ยอดเงิน (บาท)", "หมายเหตุ"]
    ws.append(headers)
    for cell in ws[ws.max_row]:
        cell.font = Font(bold=True)
    for i, s in enumerate(summary, 1):
        note = (s.get("note") or "")
        if s.get("adjusted"):
            note = (note + " (ปรับยอด)").strip()
        ws.append([i, s["username"], s.get("display_name", ""), s["count"],
                   s["rate"], round(s["amount"], 2), note])
    total_count = sum(s["count"] for s in summary)
    total_amount = round(sum(s["amount"] for s in summary), 2)
    ws.append([])
    ws.append(["", "", "รวมทั้งหมด", total_count, "", total_amount, ""])
    for cell in ws[ws.max_row]:
        cell.font = Font(bold=True)
    ws["F1"].alignment = Alignment(horizontal="right")
    widths = [8, 18, 22, 12, 16, 16, 30]
    for idx, w in enumerate(widths, 1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(idx)].width = w

    bio = io.BytesIO()
    wb.save(bio)
    bio.seek(0)
    _audit("billing_export", f"ym={ym or 'all'} members={len(summary)}")
    return send_file(
        bio, as_attachment=True,
        download_name=f"สรุปการเงิน_{ym or 'all'}.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.route("/api/admin/billing/adjust/<int:uid>", methods=["POST"])
@admin_required
def api_billing_adjust(uid):
    """แก้ไขจำนวนค้น/ยอดเงิน รายคนต่อเดือน (เฉพาะ Super Admin + ต้องมีรหัสยืนยัน; ว่าง=กลับไปใช้ค่าจริง)"""
    data = request.json or {}
    err = _check_action_code(data)
    if err:
        return err
    ym = (data.get("ym") or "").strip()
    if not ym:
        return jsonify({"error": "ไม่ระบุเดือน"}), 400

    def _num(v, cast):
        if v is None or v == "":
            return None
        try:
            return cast(v)
        except (ValueError, TypeError):
            return None

    adj_count = _num(data.get("adj_count"), int)
    adj_amount = _num(data.get("adj_amount"), float)
    note = (data.get("note") or "").strip()
    if adj_count is not None and adj_count < 0:
        return jsonify({"error": "จำนวนค้นต้องไม่ติดลบ"}), 400
    if adj_amount is not None and adj_amount < 0:
        return jsonify({"error": "ยอดเงินต้องไม่ติดลบ"}), 400
    db.set_adjust(uid, ym, adj_count=adj_count, adj_amount=adj_amount, note=note)
    return jsonify({"ok": True, "billing": db.billing_user_monthly(ym, uid)})


@app.route("/api/admin/billing/detail/<int:uid>")
@admin_required
def api_billing_detail(uid):
    ym = request.args.get("ym", "")
    months = db.available_months()
    if not ym and months:
        ym = months[0]
    data = db.billing_user_monthly(ym, uid) if ym else {"daily": [], "total_count": 0, "total_amount": 0, "rate": db.get_billing_rate()}
    user = db.get_user(uid)
    data["username"] = user["username"] if user else ""
    data["display_name"] = user["display_name"] if user else ""
    data["ym"] = ym
    data["adjust"] = db.get_adjust(uid, ym) if ym else None
    return jsonify(data)


# ---------------- API: admin — teams ----------------
@app.route("/api/admin/teams")
@admin_required
def api_admin_teams():
    return jsonify(db.list_teams())


@app.route("/api/admin/teams", methods=["POST"])
@admin_required
def api_admin_team_create():
    data = request.json or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "กรุณาตั้งชื่อทีม"}), 400
    rate = data.get("rate_per_name")
    rate = float(rate) if rate is not None and rate != "" else None
    member_ids = data.get("member_ids", [])
    tid = db.create_team(name, rate_per_name=rate)
    if member_ids:
        db.set_team_members(tid, member_ids)
    return jsonify({"ok": True, "id": tid})


@app.route("/api/admin/teams/<int:tid>", methods=["PUT"])
@admin_required
def api_admin_team_update(tid):
    data = request.json or {}
    name = data.get("name")
    if name is not None:
        name = name.strip()
    rate = "__skip__"
    if "rate_per_name" in data:
        v = data["rate_per_name"]
        rate = float(v) if v is not None and v != "" else None
    db.update_team(tid, name=name, rate_per_name=rate)
    if "member_ids" in data:
        db.set_team_members(tid, data["member_ids"])
    return jsonify({"ok": True})


@app.route("/api/admin/teams/<int:tid>", methods=["DELETE"])
@admin_required
def api_admin_team_delete(tid):
    db.delete_team(tid)
    return jsonify({"ok": True})


@app.route("/api/admin/teams/<int:tid>/billing")
@admin_required
def api_admin_team_billing(tid):
    ym = request.args.get("ym", "")
    months = db.available_months()
    if not ym and months:
        ym = months[0]
    data = db.team_billing(tid, ym) if ym else {"members": [], "total_count": 0, "total_amount": 0, "per_person": 0, "rate": db.get_billing_rate()}
    data["ym"] = ym
    return jsonify(data)


def run_server(open_browser=True):
    cfg = auth.load_config()
    host = cfg.get("bind_host", "127.0.0.1")
    port = int(cfg.get("port", 8770))
    url = f"http://127.0.0.1:{port}"
    print(f"\n  CRIMES Web เปิดที่:  {url}")
    if host == "0.0.0.0":
        print("  [!] เปิดให้เครื่องอื่นในวง LAN เข้าถึงได้ — ระวังความปลอดภัย")
    print("  ปิดหน้าต่างนี้เพื่อหยุดเซิร์ฟเวอร์\n")
    if open_browser:
        import threading
        import webbrowser
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    try:
        from waitress import serve
        serve(app, host=host, port=port, threads=8)
    except ImportError:
        app.run(host=host, port=port, debug=False)


if __name__ == "__main__":
    run_server()
