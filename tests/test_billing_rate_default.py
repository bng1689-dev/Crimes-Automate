"""อัตราค่าบริการเริ่มต้น = 0 บาท + การย้ายค่าเดิม (7.0 → 0) แบบครั้งเดียว"""
import db


def _reinit_marker_cleared_with_rate(rate):
    """ตั้ง rate + ล้าง marker การย้าย แล้ว init ใหม่ (จำลองเครื่องเวอร์ชันเก่า)"""
    with db.get_conn() as c:
        c.execute("UPDATE billing_config SET rate_per_name=? WHERE id=1", (rate,))
        c.execute("DELETE FROM meta WHERE k='rate_default_zero'")
    db.init_db()


def test_fresh_default_is_zero():
    db.init_db()
    # เครื่องนี้ผ่าน conftest (DB ชั่วคราว) — ค่าเริ่มต้นต้องเป็น 0
    assert db.get_billing_rate() == 0.0


def test_old_default_7_migrated_to_zero():
    _reinit_marker_cleared_with_rate(7.0)
    assert db.get_billing_rate() == 0.0


def test_custom_rate_not_touched_by_migration():
    # ตั้งเอง 5 บาท + ล้าง marker แล้ว init → ต้องไม่ถูกเปลี่ยน (ย้ายเฉพาะค่า 7.0 เท่านั้น)
    _reinit_marker_cleared_with_rate(5.0)
    assert db.get_billing_rate() == 5.0


def test_migration_runs_once_only():
    # ย้ายรอบแรก (7.0 → 0) แล้วผู้ใช้ตั้ง 7.0 เองภายหลัง → init ซ้ำต้องไม่ย้ายอีก
    _reinit_marker_cleared_with_rate(7.0)
    assert db.get_billing_rate() == 0.0
    db.set_billing_rate(7.0)
    db.init_db()                     # marker ถูกตั้งแล้ว → ต้องคงค่า 7.0
    assert db.get_billing_rate() == 7.0
    db.set_billing_rate(0.0)         # คืนค่าเริ่มต้นให้เทสต์อื่น
