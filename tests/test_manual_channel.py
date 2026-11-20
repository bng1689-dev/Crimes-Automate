"""ช่องทางสำรอง (โหมดกรอกมือ) — แปลงผลที่กรอกเป็น case-dict, ดึงผลเดิมจากประวัติ,
และผ่าน pipeline ของ worker (เขียน Excel + ลงประวัติ) เหมือนช่องทางอัตโนมัติ."""
import threading
import time

import openpyxl

import db
import engine
import server  # noqa: F401 — การ import ทำให้ db.init_db() ถูกเรียก (สร้างตาราง searches)
import worker


# ---------------- engine.manual_cases_from_entry ----------------
def test_manual_cases_maps_charge_and_year():
    entry = {"cases": [
        {"charge": "1) ตัวการครอบครองเพื่อจำหน่าย ซึ่งยาเสพติดให้โทษประเภท 1 โดยไม่ได้รับอนุญาต",
         "year": "2562"},
        {"charge": "ลักทรัพย์", "case_no": "12/2563"},   # ปีดึงจากเลขคดี
    ]}
    cases = engine.manual_cases_from_entry(entry, "1103100652123")
    assert len(cases) == 2
    # ตัดเลขลำดับนำหน้า "1) " ออก
    assert cases[0]["charge"].startswith("ตัวการครอบครองเพื่อจำหน่าย")
    assert "1)" not in cases[0]["charge"]
    assert cases[0]["year"] == "2562"
    assert cases[1]["year"] == "2563"          # ดึงจาก "12/2563"
    # ทุกคดี = ผู้ต้องหา, ไม่ถูกข้าม, table_id = เลขที่ค้น (กันไฮไลต์แดง)
    for c in cases:
        assert c["skip"] is False
        assert c["status"] == "ผู้ต้องหา"
        assert c["table_id"] == "1103100652123"


def test_manual_cases_drops_empty_charge_and_formats_like_engine():
    entry = {"cases": [
        {"charge": "  ", "year": "2560"},          # ว่าง → ตัดทิ้ง
        {"charge": "2. เสพยาเสพติด", "year": "2564"},
    ]}
    cases = engine.manual_cases_from_entry(entry, "1234567890123")
    assert len(cases) == 1
    assert cases[0]["charge"] == "เสพยาเสพติด"
    # จัดรูปแบบแบบเดียวกับ worker.fmt() → "คดีที่1 <ข้อหา> ปี<ปี>"
    text = "/ ".join(f"คดีที่{i+1} {c['charge']} ปี{c['year']}" for i, c in enumerate(cases))
    assert text == "คดีที่1 เสพยาเสพติด ปี2564"


def test_manual_cases_empty_entry():
    assert engine.manual_cases_from_entry({}, "x") == []
    assert engine.manual_cases_from_entry({"cases": []}, "x") == []


# ---------------- db.last_result_for ----------------
def test_last_result_for_returns_latest_found():
    nid = "1101700230001"
    db.log_search("acc", "f.xlsx", 2, nid, "found", 1, "คดีที่1 ลักทรัพย์ ปี2560")
    time.sleep(0.01)
    db.log_search("acc", "f.xlsx", 5, nid, "found", 2, "คดีที่1 ฉ้อโกง ปี2565")
    got = db.last_result_for(nid)
    assert got is not None
    assert got["outcome"] == "found"
    assert got["detail"] == "คดีที่1 ฉ้อโกง ปี2565"       # อันล่าสุด


def test_last_result_for_ignores_notfound_and_missing():
    nid = "1101700230999"
    db.log_search("acc", "f.xlsx", 2, nid, "notfound", 0, "-")
    assert db.last_result_for(nid) is None               # ไม่นับ notfound
    assert db.last_result_for("9999999999999") is None   # ไม่เคยค้น
    assert db.last_result_for("") is None


# ---------------- worker: ช่องทางกรอกมือครบวงจร ----------------
def _wait_manual_row(mgr, row, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if mgr.awaiting_manual and mgr.row == row:
            return True
        time.sleep(0.02)
    return False


def _make_xlsx(path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"] = "เลขบัตร"; ws["B1"] = "ชื่อ"; ws["C1"] = "นามสกุล"; ws["D1"] = "ผลคดี"
    ws["A2"] = "1103100652123"; ws["B2"] = "สมัคร"; ws["C2"] = "สุภาพันธ์"
    ws["A3"] = "1101700230777"
    ws["A4"] = "1101700230888"
    wb.save(path)


def test_manual_channel_writes_excel_and_history(tmp_path, monkeypatch):
    xlsx = tmp_path / "manual.xlsx"
    _make_xlsx(xlsx)
    job = {"path": str(xlsx), "id_col": "A", "out_col": "D",
           "name_col": "B", "surname_col": "C", "start_row": 2}

    mgr = worker.RunManager()
    mgr.reset()
    mgr.channel = "manual"
    mgr.account = "tester"
    # กันไม่ให้เขียนไฟล์ผลไปโฟลเดอร์ Downloads จริงระหว่างเทสต์
    monkeypatch.setattr(mgr, "_save_to_downloads", lambda *a, **k: None)

    t = threading.Thread(target=mgr._process_file, args=(None, job), daemon=True)
    t.start()

    # แถว 2: บันทึกผล 2 คดี + ตรวจว่า name hint ถูกดึงจากไฟล์
    assert _wait_manual_row(mgr, 2), "worker ไม่เข้าสู่สถานะรอกรอกมือ (แถว 2)"
    assert mgr.manual_national_id == "1103100652123"
    assert "สมัคร" in mgr.manual_name and "สุภาพันธ์" in mgr.manual_name
    mgr.submit_manual({"cases": [
        {"charge": "1) ตัวการครอบครองเพื่อจำหน่าย ซึ่งยาเสพติดให้โทษประเภท 1 โดยไม่ได้รับอนุญาต",
         "year": "2562"},
        {"charge": "ลักทรัพย์", "case_no": "34/2563"},
    ]})

    # แถว 3: ไม่พบคดี
    assert _wait_manual_row(mgr, 3), "ไม่เข้าสู่แถว 3"
    mgr.manual_notfound()

    # แถว 4: ข้าม
    assert _wait_manual_row(mgr, 4), "ไม่เข้าสู่แถว 4"
    mgr.manual_skip()

    t.join(timeout=5)
    assert not t.is_alive(), "worker thread ไม่จบ"

    # ตรวจไฟล์ผล
    wb = openpyxl.load_workbook(xlsx)
    ws = wb.active
    d2 = ws["D2"].value or ""
    assert d2.startswith("คดีที่1 ตัวการครอบครองเพื่อจำหน่าย")
    assert "ปี2562" in d2
    assert "คดีที่2 ลักทรัพย์ ปี2563" in d2      # ปีดึงจากเลขคดี 34/2563
    assert (ws["D3"].value or "").strip() == "-"  # ไม่พบคดี
    assert ws["D4"].value in (None, "")           # ข้าม → ไม่เขียน

    # ตรวจประวัติ (DB) — พบ 1, ไม่พบ 1, ไม่มีแถวของการข้าม
    assert mgr.found == 1 and mgr.notfound == 1
    prev = db.last_result_for("1103100652123")
    assert prev and prev["outcome"] == "found"
    assert "ตัวการครอบครองเพื่อจำหน่าย" in prev["detail"]


def test_manual_stop_unblocks_wait(tmp_path, monkeypatch):
    xlsx = tmp_path / "manual2.xlsx"
    _make_xlsx(xlsx)
    job = {"path": str(xlsx), "id_col": "A", "out_col": "D", "start_row": 2}

    mgr = worker.RunManager()
    mgr.reset()
    mgr.channel = "manual"
    mgr.account = "tester"
    monkeypatch.setattr(mgr, "_save_to_downloads", lambda *a, **k: None)

    t = threading.Thread(target=mgr._process_file, args=(None, job), daemon=True)
    t.start()
    assert _wait_manual_row(mgr, 2)
    mgr.stop()                       # ต้องปลดล็อกการรอกรอกมือ แล้ว thread จบ
    t.join(timeout=5)
    assert not t.is_alive()


# ---------------- Part 0: ความปลอดภัย/ correctness ตามรีวิว PR #21 ----------------
def test_manual_stop_returns_none_not_notfound():
    """[P1] กด Stop ระหว่างรอกรอก → _manual_search_one ต้องคืน None (หยุด) ไม่ใช่ [] (ไม่พบคดี)"""
    mgr = worker.RunManager()
    mgr.reset()
    mgr.channel = "manual"
    out = {}

    def run():
        out["r"] = mgr._manual_search_one(2, "1103100652123", "")

    t = threading.Thread(target=run, daemon=True)
    t.start()
    end = time.time() + 3
    while time.time() < end and not mgr.awaiting_manual:
        time.sleep(0.02)
    assert mgr.awaiting_manual
    mgr.stop()                       # stop() ปลด _manual_event โดยไม่ได้ตั้งผล
    t.join(timeout=3)
    assert out["r"] is None          # ต้องเป็น None ไม่ใช่ []


def _client():
    server.app.config["TESTING"] = True
    return server.app.test_client()


def test_manual_endpoints_require_run_owner():
    """[P1] เฉพาะเจ้าของรอบ (current_user_id) + ต้องกำลังรอกรอก จึงเรียก endpoint กรอกมือได้"""
    mgr = worker.manager
    mgr.reset()
    mgr.awaiting_manual = True
    mgr.current_user_id = 1           # เจ้าของรอบ = user 1
    c = _client()
    # user 2 (ไม่ใช่เจ้าของ) → 403 ทั้ง 3 endpoint
    with c.session_transaction() as s:
        s["user_id"] = 2; s["role"] = "member"; s["username"] = "other"
    assert c.post("/api/run/manual", json={"cases": []}).status_code == 403
    assert c.post("/api/run/manual-notfound").status_code == 403
    assert c.post("/api/run/manual-skip").status_code == 403
    # เจ้าของ (user 1) ผ่าน
    with c.session_transaction() as s:
        s["user_id"] = 1; s["role"] = "member"; s["username"] = "owner"
    assert c.post("/api/run/manual-skip").status_code == 200
    # ไม่มีรอบรอกรอก (awaiting_manual=False) → แม้เจ้าของก็ 403
    mgr.awaiting_manual = False
    assert c.post("/api/run/manual-skip").status_code == 403
    mgr.reset()


def test_status_masks_manual_fields_for_non_owner():
    """[P1] /api/status ปิดบัง manual_national_id/name/suggestion ให้ผู้ที่ไม่ใช่เจ้าของรอบ"""
    mgr = worker.manager
    mgr.reset()
    mgr.awaiting_manual = True
    mgr.current_user_id = 1
    mgr.manual_national_id = "1103100652123"
    mgr.manual_name = "สมัคร สุภาพันธ์"
    mgr.manual_suggestion = "คดีที่1 ลักทรัพย์ ปี2560"
    c = _client()
    with c.session_transaction() as s:
        s["user_id"] = 2; s["role"] = "member"; s["username"] = "other"
    st = c.get("/api/status").get_json()
    assert st["manual_national_id"] != "1103100652123" and "X" in st["manual_national_id"]
    assert st["manual_name"] == "" and st["manual_suggestion"] == ""
    # เจ้าของเห็นเต็ม
    with c.session_transaction() as s:
        s["user_id"] = 1
    st2 = c.get("/api/status").get_json()
    assert st2["manual_national_id"] == "1103100652123"
    assert st2["manual_name"] == "สมัคร สุภาพันธ์"
    mgr.reset()
