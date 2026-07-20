"""หน่วยทดสอบตรรกะหลักของ engine ที่ไม่ต้องเปิดเบราว์เซอร์/เน็ต"""
import openpyxl
import pytest

import engine


# ---------------- normalize_id ----------------
def test_normalize_id_valid_13():
    assert engine.normalize_id("1100000000011") == ("1100000000011", False, False)


def test_normalize_id_zero_pads_short():
    norm, padded, invalid = engine.normalize_id("110000000006")  # 12 หลัก
    assert norm == "0110000000006"
    assert padded is True and invalid is False


def test_normalize_id_strips_nondigits_and_spaces():
    norm, padded, invalid = engine.normalize_id("  1-100-000-000-011 ")
    assert norm == "1100000000011" and invalid is False


def test_normalize_id_too_long_is_invalid():
    assert engine.normalize_id("12345678901234") == (None, False, True)


def test_normalize_id_empty_is_invalid():
    assert engine.normalize_id("")[2] is True
    assert engine.normalize_id("   ")[2] is True


def test_normalize_id_none_is_not_invalid_but_empty():
    # None = เซลล์ว่าง (จบแถว) — ไม่ถือว่า invalid
    assert engine.normalize_id(None) == (None, False, False)


# ---------------- col_letter_to_num ----------------
@pytest.mark.parametrize("letter,expected", [("A", 1), ("C", 3), ("Z", 26), ("AA", 27), ("aa", 27)])
def test_col_letter_to_num(letter, expected):
    assert engine.col_letter_to_num(letter) == expected


# ---------------- extract_year ----------------
def test_extract_year_found():
    assert engine.extract_year("397/2553") == "2553"


def test_extract_year_missing():
    assert engine.extract_year("no-year-here") == ""
    assert engine.extract_year("") == ""


# ---------------- _mask_id ----------------
def test_mask_id_hides_most_of_the_number():
    m = engine._mask_id("1100000000011")
    assert len(m) == 13
    assert m.startswith("1100")   # แสดง ~30% แรก
    assert m.endswith("X")        # ปิดที่เหลือ
    assert "X" in m


# ---------------- _checkbox_wrong ----------------
def test_checkbox_wrong_flags_only_incorrect():
    info = [
        {"i": 0, "label": "คดีอาญา", "checked": False},   # ต้องติ๊ก -> ผิด
        {"i": 1, "label": "คดีจราจร", "checked": True},    # ต้องไม่ติ๊ก -> ผิด
        {"i": 2, "label": "หมายแดง", "checked": False},    # ถูกแล้ว
        {"i": 3, "label": "คดีอาญา", "checked": True},     # ต้องติ๊ก -> ถูกแล้ว
    ]
    assert engine._checkbox_wrong(info) == [0, 1]


def test_checkbox_wrong_all_correct_returns_empty():
    info = [
        {"i": 0, "label": "คดีอาญา", "checked": True},
        {"i": 1, "label": "คดีจราจร", "checked": False},
    ]
    assert engine._checkbox_wrong(info) == []


# ---------------- detect_columns ----------------
def _make_xlsx(path, header, rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(header)
    for r in rows:
        ws.append(r)
    wb.save(path)


def test_detect_columns_finds_id_and_result_column(tmp_path):
    p = tmp_path / "list.xlsx"
    _make_xlsx(
        p,
        ["ลำดับ", "ชื่อ-นามสกุล", "เลขบัตรประชาชน", "หมายเหตุ", "ผลคดี"],
        [[i, f"คน{i}", nid, "", ""] for i, nid in enumerate(
            ["1100000000011", "1100000000029", "1100000000037"], 1)],
    )
    det = engine.detect_columns(str(p))
    assert det is not None
    assert det["id_col"] == "C"      # คอลัมน์เลขบัตร (ตาม header hint + เลข 13 หลัก)
    assert det["out_col"] == "E"     # header 'ผลคดี'
    assert det["start_row"] == 2     # แถวแรกเป็นหัวตาราง


def test_detect_columns_returns_none_without_id_column(tmp_path):
    p = tmp_path / "noid.xlsx"
    _make_xlsx(p, ["ชื่อ", "อายุ"], [["ก", "30"], ["ข", "41"]])
    assert engine.detect_columns(str(p)) is None


def test_read_header_signature_stable(tmp_path):
    p = tmp_path / "sig.xlsx"
    _make_xlsx(p, ["A", "เลขบัตรประชาชน", "ผล"], [[1, "1100000000011", ""]])
    sig1, headers = engine.read_header_signature(str(p))
    sig2, _ = engine.read_header_signature(str(p))
    assert sig1 and sig1 == sig2          # ลายเซ็นเดิมสำหรับหัวตารางเดิม
    assert headers.get("B") == "เลขบัตรประชาชน"


# ---------------- is_retryable_error (#7) ----------------
def test_is_retryable_error_transient_true():
    assert engine.is_retryable_error("ERROR: Timeout 20000ms exceeded") is True
    assert engine.is_retryable_error("ERROR: net::ERR_CONNECTION_RESET") is True
    assert engine.is_retryable_error("") is True


def test_is_retryable_error_permanent_false():
    # เว็บเปลี่ยน DOM (self-check ของ #4) และเลขบัตรใช้ไม่ได้ = ถาวร ไม่ต้อง retry
    assert engine.is_retryable_error("หน้าค้นหา CRIMES เปลี่ยนไป — ไม่พบช่องกรอกเลขบัตร") is False
    assert engine.is_retryable_error("ERROR: ... อาจต้องอัปเดต selector") is False
    assert engine.is_retryable_error("ใช้ไม่ได้ '12345'") is False


# ---------------- sleep_range (เร่งด้วย factor 0) ----------------
def test_sleep_range_runs_without_error(monkeypatch):
    monkeypatch.setattr(engine, "DELAY_FACTOR", 0.0)
    for _ in range(20):
        engine.sleep_range(0.1, 0.5)     # ไม่ควร raise และไม่หน่วงจริง (factor 0)
    engine.sleep_range(0.3, 0.3)         # กรณี hi == lo
