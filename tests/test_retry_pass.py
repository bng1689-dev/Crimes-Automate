"""Retry pass อัตโนมัติใน GUI worker — ลองซ้ำแถวที่ error 'ชั่วคราว' หนึ่งรอบท้ายไฟล์
(ข้าม permanent error เช่น DOM เปลี่ยน)."""
import openpyxl

import engine
import server  # noqa: F401 — init db
import worker


def _make_xlsx(path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"] = "เลขบัตร"; ws["D1"] = "ผล"
    ws["A2"] = "1103100652123"
    wb.save(path)


def _mgr(monkeypatch):
    mgr = worker.RunManager()
    mgr.reset()
    mgr.channel = "auto"
    mgr.account = "tester"
    monkeypatch.setattr(mgr, "_save_to_downloads", lambda *a, **k: None)
    monkeypatch.setattr(engine, "sleep_range", lambda *a, **k: None)
    monkeypatch.setattr(engine, "capture_diagnostics", lambda *a, **k: None)
    return mgr


def test_retry_fixes_transient_error(tmp_path, monkeypatch):
    xlsx = tmp_path / "r.xlsx"
    _make_xlsx(xlsx)
    job = {"path": str(xlsx), "id_col": "A", "out_col": "D", "start_row": 2}
    mgr = _mgr(monkeypatch)

    calls = {"n": 0}

    def fake_search(page, nid, pause=None, note=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("timeout ชั่วคราว")          # retryable
        return [{"skip": False, "charge": "ลักทรัพย์", "year": "2560", "table_id": nid}]
    monkeypatch.setattr(engine, "search_one_id", fake_search)

    mgr._process_file(None, job)

    ws = openpyxl.load_workbook(xlsx).active
    assert (ws["D2"].value or "").startswith("คดีที่1 ลักทรัพย์ ปี2560")   # retry แก้ได้
    assert calls["n"] == 2                                # ค้น 2 ครั้ง (แรก error, retry สำเร็จ)
    assert mgr.errors == 0 and mgr.found == 1             # counter ถูกปรับกลับถูกต้อง


def test_permanent_error_not_retried(tmp_path, monkeypatch):
    xlsx = tmp_path / "p.xlsx"
    _make_xlsx(xlsx)
    job = {"path": str(xlsx), "id_col": "A", "out_col": "D", "start_row": 2}
    mgr = _mgr(monkeypatch)

    calls = {"n": 0}

    def fake_search(page, nid, pause=None, note=None):
        calls["n"] += 1
        raise RuntimeError("หน้าค้นหา CRIMES เปลี่ยนไป — ไม่พบช่องกรอกเลขบัตร")   # permanent
    monkeypatch.setattr(engine, "search_one_id", fake_search)

    mgr._process_file(None, job)

    ws = openpyxl.load_workbook(xlsx).active
    assert (ws["D2"].value or "").startswith("ERROR")     # คง ERROR
    assert calls["n"] == 1                                # ไม่ retry (permanent)
    assert mgr.errors == 1


def test_manual_channel_never_retries(tmp_path, monkeypatch):
    # ช่องทางกรอกมือไม่มี retry sweep (บล็อกรอผู้ใช้) — ยืนยันว่า guard channel!=manual ทำงาน
    xlsx = tmp_path / "m.xlsx"
    _make_xlsx(xlsx)
    job = {"path": str(xlsx), "id_col": "A", "out_col": "D", "start_row": 2}
    mgr = _mgr(monkeypatch)
    mgr.channel = "manual"

    # ให้ _manual_search_one โยน error (ไม่บล็อก) เพื่อดูว่าไม่มี retry
    calls = {"n": 0}

    def boom(*a, **k):
        calls["n"] += 1
        raise RuntimeError("timeout ชั่วคราว")
    monkeypatch.setattr(mgr, "_manual_search_one", boom)

    mgr._process_file(None, job)
    assert calls["n"] == 1                                # เรียกครั้งเดียว ไม่ retry
    assert mgr.errors == 1
