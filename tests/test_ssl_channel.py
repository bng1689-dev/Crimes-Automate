"""ช่องทางสำรอง (อัตโนมัติ) ssl.crimespolice.com — ตรรกะ orchestration/mapping
(helper ที่คุยกับเบราว์เซอร์ถูก monkeypatch เพราะ selector ต้องตรวจกับ DOM จริงอีกที)."""
import openpyxl
import pytest

import engine
import server  # noqa: F401 — การ import ทำให้ db.init_db() ถูกเรียก
import worker


class _FakePage:
    url = "https://ssl.crimespolice.com/index.html"

    def goto(self, *a, **k):
        pass

    def wait_for_load_state(self, *a, **k):
        pass

    def wait_for_selector(self, *a, **k):
        pass


def _patch_ssl(monkeypatch, rows, details):
    """แทนที่ helper ที่แตะเบราว์เซอร์ทั้งหมด เหลือแต่ตรรกะการวนอ่าน/คัด/แปลงผล"""
    monkeypatch.setattr(engine, "sleep_range", lambda *a, **k: None)
    monkeypatch.setattr(engine, "_ssl_find_id_input", lambda p: "#id")
    monkeypatch.setattr(engine, "_ssl_clear_form", lambda p: None)
    monkeypatch.setattr(engine, "_ssl_fill_first", lambda *a, **k: True)
    monkeypatch.setattr(engine, "_ssl_ensure_criminal_source", lambda *a, **k: None)
    monkeypatch.setattr(engine, "_ssl_click_search", lambda p: True)
    monkeypatch.setattr(engine, "confirm_search_reason", lambda *a, **k: True)
    monkeypatch.setattr(engine, "wait_for_results", lambda *a, **k: None)
    monkeypatch.setattr(engine, "_ssl_read_rows", lambda p: rows)
    monkeypatch.setattr(engine, "_ssl_open_detail", lambda *a, **k: True)
    _it = iter(details)
    monkeypatch.setattr(engine, "_ssl_read_detail", lambda p: next(_it, {}))
    monkeypatch.setattr(engine, "_ssl_close_detail", lambda p: True)
    monkeypatch.setattr(engine, "_ssl_go_to_next_page", lambda p: False)   # เทสต์เดิม = หน้าเดียว


def test_ssl_keeps_suspect_reads_full_charge_and_year(monkeypatch):
    rows = [
        {"id": "1103100652123", "personStatus": "ผู้ต้องหา", "caseNo": "1646/2562",
         "charge": "ตัวการ ครอบครองเพื่อจำหน่าย"},          # ข้อหาย่อจากตาราง
        {"id": "1103100652123", "personStatus": "ผู้เสียหาย", "caseNo": "99/2560",
         "charge": "อื่น ๆ"},                                # ไม่ใช่ผู้ต้องหา → ข้าม
    ]
    details = [{"charge": "1) ตัวการครอบครองเพื่อจำหน่าย ซึ่งยาเสพติดให้โทษประเภท 1 โดยไม่ได้รับอนุญาต",
                "caseNo": "1646/2562"}]
    _patch_ssl(monkeypatch, rows, details)

    cases = engine.search_one_id_ssl(_FakePage(), "1103100652123")
    kept = [c for c in cases if not c.get("skip")]
    assert len(kept) == 1
    c = kept[0]
    # ข้อหาเต็มจากหน้ารายละเอียด (ตัด "1) " นำหน้า) มาแทนข้อหาย่อในตาราง
    assert c["charge"].startswith("ตัวการครอบครองเพื่อจำหน่าย ซึ่งยาเสพติด")
    assert "1)" not in c["charge"]
    assert c["year"] == "2562"                 # ดึงจากเลขคดี 1646/2562
    assert c["status"] == "ผู้ต้องหา"
    assert c["table_id"] == "1103100652123"
    # แถวผู้เสียหายถูกทำเครื่องหมายข้าม
    assert any(x.get("skip") and x.get("status") == "ผู้เสียหาย" for x in cases)

    # จัดรูปแบบแบบเดียวกับ worker.fmt()
    text = "/ ".join(f"คดีที่{i+1} {x['charge']} ปี{x['year']}" for i, x in enumerate(kept))
    assert text.startswith("คดีที่1 ตัวการครอบครองเพื่อจำหน่าย")
    assert "ปี2562" in text


def test_ssl_no_results(monkeypatch):
    _patch_ssl(monkeypatch, [], [])
    assert engine.search_one_id_ssl(_FakePage(), "1234567890123") == []


def test_ssl_year_falls_back_to_detail_caseno(monkeypatch):
    rows = [{"id": "1234567890123", "personStatus": "ผู้ต้องหา", "caseNo": "", "charge": ""}]
    details = [{"charge": "ลักทรัพย์", "caseNo": "77/2564"}]
    _patch_ssl(monkeypatch, rows, details)
    kept = [c for c in engine.search_one_id_ssl(_FakePage(), "1234567890123") if not c["skip"]]
    assert kept[0]["year"] == "2564"          # ไม่มีปีในตาราง → ใช้เลขคดีจากหน้ารายละเอียด
    assert kept[0]["charge"] == "ลักทรัพย์"


def test_ssl_dom_changed_raises(monkeypatch):
    monkeypatch.setattr(engine, "sleep_range", lambda *a, **k: None)
    monkeypatch.setattr(engine, "_ssl_find_id_input", lambda p: None)     # ไม่พบช่องเลขบัตร
    monkeypatch.setattr(engine, "capture_diagnostics", lambda *a, **k: None)
    with pytest.raises(RuntimeError):
        engine.search_one_id_ssl(_FakePage(), "1234567890123")


def test_row_name_parts_splits_name_and_surname():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A2"] = "1103100652123"; ws["B2"] = "สมัคร"; ws["C2"] = "สุภาพันธ์"
    mgr = worker.RunManager()
    assert mgr._row_name_parts(ws, 2, {"name_col": "B", "surname_col": "C"}) == ("สมัคร", "สุภาพันธ์")
    assert mgr._row_name_parts(ws, 2, {}) == ("", "")            # ไม่มีคอลัมน์
    assert mgr._row_name_hint(ws, 2, {"name_col": "B", "surname_col": "C"}) == "สมัคร สุภาพันธ์"


def _patch_ssl_paged(monkeypatch, pages, details, nexts):
    """เหมือน _patch_ssl แต่ป้อนผลหลายหน้า (iterator) + ควบคุมการไปหน้าถัดไป"""
    _pg = iter(pages)
    _dt = iter(details)
    _nx = iter(nexts)
    monkeypatch.setattr(engine, "sleep_range", lambda *a, **k: None)
    monkeypatch.setattr(engine, "_ssl_find_id_input", lambda p: "#id")
    monkeypatch.setattr(engine, "_ssl_clear_form", lambda p: None)
    monkeypatch.setattr(engine, "_ssl_fill_first", lambda *a, **k: True)
    monkeypatch.setattr(engine, "_ssl_ensure_criminal_source", lambda *a, **k: None)
    monkeypatch.setattr(engine, "_ssl_click_search", lambda p: True)
    monkeypatch.setattr(engine, "confirm_search_reason", lambda *a, **k: True)
    monkeypatch.setattr(engine, "wait_for_results", lambda *a, **k: None)
    monkeypatch.setattr(engine, "_ssl_read_rows", lambda p: next(_pg, []))
    monkeypatch.setattr(engine, "_ssl_open_detail", lambda *a, **k: True)
    monkeypatch.setattr(engine, "_ssl_read_detail", lambda p: next(_dt, {}))
    monkeypatch.setattr(engine, "_ssl_close_detail", lambda p: True)
    monkeypatch.setattr(engine, "_ssl_go_to_next_page", lambda p: next(_nx, False))


def test_ssl_paginates_across_pages(monkeypatch):
    page1 = [{"id": "111", "personStatus": "ผู้ต้องหา", "caseNo": "1/2560", "charge": "a"}]
    page2 = [{"id": "222", "personStatus": "ผู้ต้องหา", "caseNo": "2/2561", "charge": "b"}]
    details = [{"charge": "คดีหน้าหนึ่ง", "caseNo": "1/2560"},
               {"charge": "คดีหน้าสอง", "caseNo": "2/2561"}]
    _patch_ssl_paged(monkeypatch, [page1, page2], details, [True, False])  # ไปหน้า 2 แล้วจบ

    kept = [c for c in engine.search_one_id_ssl(_FakePage(), "111") if not c["skip"]]
    assert len(kept) == 2                                  # เก็บคดีจากทั้ง 2 หน้า
    assert kept[0]["year"] == "2560" and kept[1]["year"] == "2561"
    assert kept[0]["charge"] == "คดีหน้าหนึ่ง" and kept[1]["charge"] == "คดีหน้าสอง"


def test_ssl_pagination_stops_on_duplicate_page(monkeypatch):
    # 'ไปหน้าถัดไป' คืน True เสมอ แต่ตารางคืนหน้าเดิมซ้ำ → ต้องหยุดด้วย signature-ซ้ำ (ไม่วนไม่รู้จบ)
    same = {"id": "111", "personStatus": "ผู้ต้องหา", "caseNo": "1/2560", "charge": "a"}
    monkeypatch.setattr(engine, "sleep_range", lambda *a, **k: None)
    monkeypatch.setattr(engine, "_ssl_find_id_input", lambda p: "#id")
    monkeypatch.setattr(engine, "_ssl_clear_form", lambda p: None)
    monkeypatch.setattr(engine, "_ssl_fill_first", lambda *a, **k: True)
    monkeypatch.setattr(engine, "_ssl_ensure_criminal_source", lambda *a, **k: None)
    monkeypatch.setattr(engine, "_ssl_click_search", lambda p: True)
    monkeypatch.setattr(engine, "confirm_search_reason", lambda *a, **k: True)
    monkeypatch.setattr(engine, "wait_for_results", lambda *a, **k: None)
    monkeypatch.setattr(engine, "_ssl_read_rows", lambda p: [dict(same)])   # หน้าเดิมซ้ำทุกครั้ง
    monkeypatch.setattr(engine, "_ssl_open_detail", lambda *a, **k: True)
    monkeypatch.setattr(engine, "_ssl_read_detail", lambda p: {"charge": "x", "caseNo": "1/2560"})
    monkeypatch.setattr(engine, "_ssl_close_detail", lambda p: True)
    monkeypatch.setattr(engine, "_ssl_go_to_next_page", lambda p: True)     # อ้างว่ามีหน้าถัดไปเสมอ

    kept = [c for c in engine.search_one_id_ssl(_FakePage(), "111") if not c["skip"]]
    assert len(kept) == 1                                  # ประมวลผลหน้าแรกครั้งเดียวแล้วหยุด
