"""#5 — audit log: db-level + ผ่าน endpoint จริง"""
import db
import server


def _client():
    server.app.config["TESTING"] = True
    return server.app.test_client()


# ---------------- db level ----------------
def test_log_audit_and_retrieve_newest_first():
    before = len(db.get_audit_log(limit=2000))
    db.log_audit("unit_action_A", "detail-A", user_id=5, username="u5", ip="1.2.3.4")
    db.log_audit("unit_action_B", "detail-B", user_id=6, username="u6", ip="5.6.7.8")
    rows = db.get_audit_log(limit=2000)
    assert len(rows) == before + 2
    # ใหม่สุดก่อน
    assert rows[0]["action"] == "unit_action_B"
    assert rows[0]["username"] == "u6" and rows[0]["ip"] == "5.6.7.8"


def test_log_audit_never_raises_on_bad_input():
    # ต้องไม่ throw (best-effort) แม้ส่งค่า None/แปลก
    db.log_audit("x", None, user_id=None, username=None, ip=None)
    db.log_audit("y")


def test_get_audit_log_respects_limit():
    for i in range(5):
        db.log_audit(f"limit_probe_{i}")
    assert len(db.get_audit_log(limit=3)) == 3


# ---------------- endpoint level ----------------
def test_login_success_and_failure_are_audited():
    c = _client()
    uname = "audit_login_user"
    try:
        db.create_user(uname, "secret123", role="member")
    except Exception:
        pass  # อาจมีอยู่แล้วจากการรันก่อนหน้าใน process เดียวกัน

    c.post("/api/login", json={"username": uname, "password": "WRONGpw"})
    c.post("/api/login", json={"username": uname, "password": "secret123"})

    actions = [e["action"] for e in db.get_audit_log(limit=50)]
    assert "login_failed" in actions
    assert "login" in actions


def test_admin_audit_endpoint_requires_superadmin():
    c = _client()
    # ไม่ได้ล็อกอิน → 401
    assert c.get("/api/admin/audit").status_code == 401


def test_admin_audit_endpoint_returns_entries_for_superadmin():
    c = _client()
    with c.session_transaction() as s:
        s["user_id"] = 1
        s["role"] = "super_admin"
        s["username"] = "admin"
    db.log_audit("probe_endpoint_action", "d")
    r = c.get("/api/admin/audit")
    assert r.status_code == 200
    entries = r.get_json()["entries"]
    assert any(e["action"] == "probe_endpoint_action" for e in entries)
