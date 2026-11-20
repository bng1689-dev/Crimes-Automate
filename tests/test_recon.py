"""โหมด recon (ดัก network เก็บสเปก API ของ CRIMES) — ตรรกะควบคุม + redact + IO ไฟล์
เมธอด `_run_recon` ที่แตะเบราว์เซอร์จริงถูก monkeypatch — ทดสอบเฉพาะ orchestration/redact/IO
(ไม่เปิด Chromium ในเทสต์)."""
import json

import engine
import server  # noqa: F401 — การ import ทำให้ db.init_db() ถูกเรียก
import worker


# ---------------- ตรรกะควบคุม (ไม่เปิดเบราว์เซอร์จริง) ----------------
def test_is_busy_includes_recon():
    """โหมด recon ต้องถือว่า 'ไม่ว่าง' — กันงานค้น/recon ชนกัน (server เช็ก is_busy ก่อนเริ่ม)"""
    mgr = worker.RunManager()
    mgr.reset()
    assert not mgr.is_busy()
    mgr.state = "recon"
    assert mgr.is_busy()


def test_start_recon_blocked_while_running(monkeypatch):
    """เรียก start_recon ระหว่างมีงานค้นปกติกำลังทำงาน → ปฏิเสธ ไม่แตะ state ของงานที่รันอยู่"""
    mgr = worker.RunManager()
    mgr.reset()
    monkeypatch.setattr(mgr, "_run_recon", lambda url: None)
    mgr.state = "running"
    ok, _msg = mgr.start_recon(engine.SSL_SEARCH_URL, "tester")
    assert ok is False
    assert mgr.state == "running"


def test_start_recon_ok_when_idle(monkeypatch):
    """idle → start_recon สำเร็จ และส่ง url เข้า _run_recon ถูกตัว + ตั้ง account"""
    mgr = worker.RunManager()
    mgr.reset()
    seen = {}
    monkeypatch.setattr(mgr, "_run_recon", lambda url: seen.setdefault("url", url))
    ok, _msg = mgr.start_recon(engine.SSL_SEARCH_URL, "tester")
    assert ok is True
    if mgr.thread:
        mgr.thread.join(timeout=3)
    assert seen.get("url") == engine.SSL_SEARCH_URL
    assert mgr.account == "tester"


def test_stop_recon_sets_stop_and_close_event():
    """stop_recon ต้องตั้งทั้ง _stop และ _close_event เพื่อปลด pump loop ใน _run_recon ให้จบ"""
    mgr = worker.RunManager()
    mgr.reset()
    assert not mgr._stop and not mgr._close_event.is_set()
    mgr.stop_recon()
    assert mgr._stop is True
    assert mgr._close_event.is_set()


# ---------------- redact header ที่มีความลับ (สำคัญด้านความปลอดภัย) ----------------
def test_recon_redacts_sensitive_headers():
    """cookie/authorization/csrf ต้องถูกปิดบังเป็น '***' ก่อนเขียนไฟล์ · header ปกติไม่ถูกแตะ
    (กัน session token หลุดในไฟล์ recon ที่ผู้ใช้ส่งต่อให้ผู้พัฒนา)"""
    red = worker.RunManager._RECON_REDACT
    h = {
        "Cookie": "sessionid=secret-abc",
        "Authorization": "Bearer secret-token",
        "X-CSRF-Token": "csrf-123",
        "X-XSRF-TOKEN": "xsrf-456",
        "Set-Cookie": "a=b; HttpOnly",
        "Content-Type": "application/json",
        "Accept": "*/*",
    }
    out = worker.RunManager._redact_headers(h, red)
    assert out["Cookie"] == "***"
    assert out["Authorization"] == "***"
    assert out["X-CSRF-Token"] == "***"
    assert out["X-XSRF-TOKEN"] == "***"          # เทียบชื่อแบบ case-insensitive
    assert out["Set-Cookie"] == "***"
    assert out["Content-Type"] == "application/json"   # header ปกติคงเดิม
    assert out["Accept"] == "*/*"
    # ไม่มีค่าลับหลงเหลือใน values ที่เขียนลงไฟล์
    assert "secret-abc" not in "".join(str(v) for v in out.values())
    assert "secret-token" not in "".join(str(v) for v in out.values())


def test_redact_headers_handles_none():
    assert worker.RunManager._redact_headers(None, worker.RunManager._RECON_REDACT) == {}


# ---------------- save_recon / recon_path (เขียน/อ่านไฟล์ + กัน path traversal) ----------------
def test_save_recon_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "_recon_dir", lambda: tmp_path)
    entries = [{"url": "https://ssl.crimespolice.com/xas/", "method": "POST",
                "status": 200, "post_data": "id=1103100652123", "body": '{"cases":[]}'}]
    path = engine.save_recon(entries, "acct-1")
    assert path.exists()
    assert path.name.startswith("recon_") and path.suffix == ".json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["account"] == "acct-1"
    assert data["count"] == 1
    assert data["entries"] == entries
    assert "captured" in data


def test_recon_path_accepts_valid_and_rejects_traversal(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "_recon_dir", lambda: tmp_path)
    p = engine.save_recon([{"url": "x"}], "acct")
    # ชื่อถูกรูป + ไฟล์มีจริง → คืน path
    assert engine.recon_path(p.name) is not None
    # path traversal / ชื่อผิดรูป → None
    assert engine.recon_path("../data.db") is None
    assert engine.recon_path("../../etc/passwd") is None
    assert engine.recon_path("recon_bad.json") is None
    assert engine.recon_path("recon_20260809-120000.txt") is None
    assert engine.recon_path("") is None
    assert engine.recon_path(None) is None
    # ชื่อถูกรูปแต่ไม่มีไฟล์ → None
    assert engine.recon_path("recon_20990101-000000.json") is None


# ---------------- endpoints (ไม่เปิดเบราว์เซอร์จริง) ----------------
def _client():
    server.app.config["TESTING"] = True
    return server.app.test_client()


def _login(c, uid=1):
    with c.session_transaction() as s:
        s["user_id"] = uid
        s["role"] = "member"
        s["username"] = "u"


def test_recon_start_rejects_unknown_site():
    """เว็บที่ไม่รู้จัก → 400 (ก่อนแตะ manager — ไม่เปิดเบราว์เซอร์)"""
    worker.manager.reset()
    c = _client()
    _login(c)
    assert c.post("/api/recon/start", json={"site": "evil"}).status_code == 400
    worker.manager.reset()


def test_recon_start_conflict_when_busy():
    """เว็บถูกต้องแต่ manager ไม่ว่าง (กำลังค้น) → 409 (is_busy กันชน · ไม่เปิดเบราว์เซอร์)"""
    mgr = worker.manager
    mgr.reset()
    mgr.state = "running"
    c = _client()
    _login(c)
    assert c.post("/api/recon/start", json={"site": "ssl"}).status_code == 409
    mgr.reset()


def test_recon_download_last_404_when_none():
    """ยังไม่มีไฟล์ recon (last_recon ว่าง) → 404"""
    worker.manager.reset()
    c = _client()
    _login(c)
    assert c.get("/api/recon/download-last").status_code == 404
