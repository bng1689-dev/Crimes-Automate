"""ทดสอบการเทียบเวอร์ชันของตัวตรวจสอบอัปเดต"""
import server


def test_version_gt_basic():
    assert server._version_gt("1.1.0", "1.0.0") is True
    assert server._version_gt("1.0.0", "1.1.0") is False


def test_version_gt_equal_is_false():
    assert server._version_gt("1.1.0", "1.1.0") is False


def test_version_gt_numeric_not_lexical():
    # 10 > 9 เชิงตัวเลข (ไม่ใช่เทียบตัวอักษรที่จะได้ '10' < '9')
    assert server._version_gt("1.0.10", "1.0.9") is True


def test_version_gt_different_length():
    assert server._version_gt("2.0", "1.9.9") is True
    assert server._version_gt("1.1", "1.1.0") is False   # 1.1 == 1.1.0
