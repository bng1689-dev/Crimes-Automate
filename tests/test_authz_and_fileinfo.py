"""Regression tests for bugs found in the cleanup audit:

  #1 /api/admin/billing/adjust must require Super Admin (was @login_required)
  #2 /api/settings must not let a member change bind_host/port/account
  #3 /api/queue/remove must not 500 on a null/empty JSON body
  #4 _file_info must honor start_row (headerless files) — no off-by-one
"""
import openpyxl
import server


def _client():
    server.app.config["TESTING"] = True
    return server.app.test_client()


def _as(c, role):
    with c.session_transaction() as s:
        s["user_id"] = 1 if role == "super_admin" else 2
        s["role"] = role
        s["username"] = role


# ---------------- #1 billing/adjust needs admin ----------------
def test_billing_adjust_forbidden_for_member():
    c = _client()
    _as(c, "member")
    r = c.post("/api/admin/billing/adjust/2",
               json={"ym": "2026-07", "adj_count": 999, "code": "whatever"})
    assert r.status_code == 403  # ไม่ใช่ super_admin → ห้าม (เดิมเป็น 200/แก้ได้)


def test_billing_adjust_reaches_handler_for_admin():
    c = _client()
    _as(c, "super_admin")
    # ผ่านด่าน admin แล้ว จะไปติดที่ action-code แทน (ไม่ใช่ 403 จาก role)
    r = c.post("/api/admin/billing/adjust/2", json={"ym": "2026-07"})
    assert r.status_code != 403


# ---------------- #2 network settings are admin-only ----------------
def test_member_cannot_change_bind_host():
    c = _client()
    _as(c, "super_admin")
    c.post("/api/settings", json={"bind_host": "127.0.0.1"})  # ตั้งค่าเริ่มไว้ปลอดภัย

    _as(c, "member")
    c.post("/api/settings", json={"bind_host": "0.0.0.0", "port": 9999,
                                  "account": "hacked"})
    import auth
    cfg = auth.load_config()
    assert cfg.get("bind_host") == "127.0.0.1"   # สมาชิกเปลี่ยนไม่ได้
    assert cfg.get("port") != 9999
    assert cfg.get("account") != "hacked"


def test_admin_can_change_bind_host():
    c = _client()
    _as(c, "super_admin")
    c.post("/api/settings", json={"bind_host": "0.0.0.0"})
    import auth
    assert auth.load_config().get("bind_host") == "0.0.0.0"
    c.post("/api/settings", json={"bind_host": "127.0.0.1"})  # คืนค่า


# ---------------- #3 queue/remove tolerates null body ----------------
def test_queue_remove_null_body_no_500():
    c = _client()
    _as(c, "member")
    r = c.post("/api/queue/remove", data="null",
               content_type="application/json")
    assert r.status_code != 500  # เดิม AttributeError → 500


# ---------------- #4 _file_info honors start_row ----------------
def _make_xlsx(tmp_path, rows, header=True):
    wb = openpyxl.Workbook()
    ws = wb.active
    r = 1
    if header:
        ws.cell(1, 2).value = "เลขบัตร"
        r = 2
    for i in range(rows):
        ws.cell(r + i, 2).value = f"{1000000000000 + i}"
    p = tmp_path / "t.xlsx"
    wb.save(p)
    return p


def test_file_info_counts_headerless_from_row1(tmp_path):
    p = _make_xlsx(tmp_path, rows=100, header=False)
    # ไฟล์ไม่มีหัวตาราง → start_row=1 ต้องนับครบ 100 (เดิม hardcode row2 ได้ 99)
    assert server._file_info(p, "B", start_row=1) == 100


def test_file_info_counts_with_header_from_row2(tmp_path):
    p = _make_xlsx(tmp_path, rows=50, header=True)
    assert server._file_info(p, "B", start_row=2) == 50


def test_file_info_respects_end_row(tmp_path):
    p = _make_xlsx(tmp_path, rows=100, header=True)
    assert server._file_info(p, "B", start_row=2, end_row=11) == 10
