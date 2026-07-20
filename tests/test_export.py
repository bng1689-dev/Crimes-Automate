"""#6 — ส่งออกสรุปการเงินเป็น Excel (.xlsx)"""
import io
from datetime import datetime

import openpyxl

import db
import server


def _client():
    server.app.config["TESTING"] = True
    return server.app.test_client()


def test_export_requires_superadmin():
    c = _client()
    assert c.get("/api/admin/billing/export").status_code == 401


def test_export_returns_valid_xlsx_with_headers_and_totals():
    c = _client()
    with c.session_transaction() as s:
        s["user_id"] = 1
        s["role"] = "super_admin"
        s["username"] = "admin"

    # seed: ผู้ใช้ + การค้น 2 รายการในเดือนปัจจุบัน
    ym = datetime.now().strftime("%Y-%m")
    try:
        uid = db.create_user("export_user", "secret123", display_name="ผู้ส่งออก", role="member")
    except Exception:
        u = [x for x in db.list_users() if x["username"] == "export_user"]
        uid = u[0]["id"]
    db.log_search("acc", "f.xlsx", 2, "1100000000011", "found", 1, "x", user_id=uid)
    db.log_search("acc", "f.xlsx", 3, "1100000000029", "notfound", 0, "-", user_id=uid)

    r = c.get(f"/api/admin/billing/export?ym={ym}")
    assert r.status_code == 200
    assert "spreadsheetml" in r.headers["Content-Type"]

    wb = openpyxl.load_workbook(io.BytesIO(r.data))
    ws = wb.active
    # หัวตารางอยู่แถว 3
    header = [c.value for c in ws[3]]
    assert header[:6] == ["ลำดับ", "ชื่อผู้ใช้", "ชื่อที่แสดง", "จำนวนค้น",
                          "อัตรา/ชื่อ (บาท)", "ยอดเงิน (บาท)"]
    # ต้องมีแถว "รวมทั้งหมด" ที่ไหนสักแห่ง
    all_cells = [c.value for row in ws.iter_rows() for c in row]
    assert "รวมทั้งหมด" in all_cells
    # export ต้องถูกบันทึกลง audit
    assert any(e["action"] == "billing_export" for e in db.get_audit_log(limit=20))
