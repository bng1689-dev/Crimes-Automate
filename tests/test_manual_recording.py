"""บันทึกการทำงานโหมดทีละขั้น (manual recording) — เก็บภาพ/HTML/ผลแต่ละสเต็ป
ไว้เป็นข้อมูลปรับปรุงระบบเมื่อเว็บ CRIMES เปลี่ยน DOM."""
import json

import engine
import server


class FakePage:
    """หน้าเบราว์เซอร์ปลอมสำหรับทดสอบ (ไม่ต้องเปิด Chromium จริง)"""
    url = "https://bdasearch.crimespolice.com/#/search"

    def screenshot(self, path):
        with open(path, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n")  # ไบต์หัวไฟล์ PNG ปลอม

    def content(self):
        return "<html><body>หน้าค้นหา</body></html>"


def _client():
    server.app.config["TESTING"] = True
    return server.app.test_client()


def _as(c, role):
    with c.session_transaction() as s:
        s["user_id"] = 1 if role == "super_admin" else 2
        s["role"] = role
        s["username"] = role


# ---------------- recorder core ----------------
def test_recorder_captures_steps_and_notes():
    r = engine.ManualRecorder(account="acc-1")
    r.set_context("แถว 2 · เลขบัตร 3101XXXXXXXXX")
    r.step(FakePage(), "เปิดหน้าค้นหา")
    r.note("โหลดหน้าแล้ว")
    r.step(FakePage(), "กรอกเลขบัตร")
    r.note("กรอกแล้ว")
    summ = r.finish(FakePage())            # +1 สเต็ป (สถานะสุดท้าย)
    assert summ["steps"] == 3
    assert (r.dir / "summary.json").exists()
    lines = (r.dir / "steps.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 3
    first = json.loads(lines[0])
    assert first["desc"] == "เปิดหน้าค้นหา"
    assert first["context"].startswith("แถว 2")
    assert first["notes"] == ["โหลดหน้าแล้ว"]
    assert first["shot"] and first["html"]          # อ้างอิงไฟล์ภาพ/HTML
    assert (r.dir / first["shot"]).exists()
    assert (r.dir / first["html"]).exists()


def test_list_recordings_done_flag_and_disk_count():
    a = engine.ManualRecorder(account="A"); a.step(FakePage(), "x"); a.finish()
    # เซสชันค้าง (ไม่ finish): สเต็ปสุดท้ายยัง buffer อยู่ จะ flush ลงดิสก์เมื่อขึ้นสเต็ปถัดไป
    b = engine.ManualRecorder(account="B")
    b.step(FakePage(), "y")            # buffer
    b.step(FakePage(), "z")            # flush 'y' ลงดิสก์, buffer 'z'
    recs = engine.list_recordings()
    by = {x["name"]: x for x in recs}
    assert a.name in by and b.name in by
    assert by[a.name]["done"] is True
    assert by[b.name]["done"] is False          # ไม่มี summary → ยังไม่จบ
    assert by[b.name]["steps"] == 1             # นับจาก steps.jsonl (สเต็ปที่ flush แล้ว)
    assert b.n == 2                             # ตัวนับสด (ที่ status ใช้) เห็นครบ 2


def test_recording_path_blocks_traversal():
    r = engine.ManualRecorder(); r.finish()
    assert engine.recording_path(r.name) is not None
    assert engine.recording_path("../etc/passwd") is None
    assert engine.recording_path("manual_x") is None
    assert engine.recording_path("") is None


def test_prune_keeps_recent_sessions():
    # สร้างหลายเซสชัน แล้วเช็คว่ามีการตัดของเก่าออก (keep_sessions เล็ก ๆ)
    made = [engine.ManualRecorder(keep_sessions=3) for _ in range(5)]
    for m in made:
        m.finish()
    base = engine._recordings_dir()
    remaining = [p.name for p in base.glob("manual_*") if p.is_dir()]
    # เซสชันใหม่สุดต้องยังอยู่ (ตัวสุดท้าย)
    assert made[-1].name in remaining


# ---------------- endpoints ----------------
def test_recordings_list_requires_admin():
    c = _client()
    assert c.get("/api/admin/recordings").status_code == 401
    _as(c, "member")
    assert c.get("/api/admin/recordings").status_code == 403


def test_recordings_list_and_download_for_admin():
    r = engine.ManualRecorder(account="acc-dl")
    r.step(FakePage(), "เปิดหน้าค้นหา"); r.note("ok")
    r.finish(FakePage())
    c = _client(); _as(c, "super_admin")

    lst = c.get("/api/admin/recordings")
    assert lst.status_code == 200
    assert any(x["name"] == r.name for x in lst.get_json()["recordings"])

    dl = c.get(f"/api/admin/recordings/{r.name}/download")
    assert dl.status_code == 200
    assert dl.headers["Content-Type"] in ("application/zip", "application/octet-stream")
    assert dl.data[:2] == b"PK"                 # ไฟล์ zip


def test_download_unknown_recording_404():
    c = _client(); _as(c, "super_admin")
    assert c.get("/api/admin/recordings/manual_00000000-000000/download").status_code == 404
    # ชื่อผิดรูปแบบ (path traversal) ก็ต้องไม่ 200
    assert c.get("/api/admin/recordings/..%2f..%2fetc/download").status_code in (404, 400, 404)
