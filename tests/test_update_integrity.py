"""ทดสอบการตรวจ integrity (SHA-256) ของชุดอัปเดตก่อนติดตั้ง (#1)"""
import zipfile

import pytest

import server


def _make_update_zip(base_dir, version="1.2.0"):
    """สร้างไฟล์ zip ชุดอัปเดตขั้นต่ำ: app/VERSION + app/backend/server.py
    (โครงสร้างที่ _apply_update_from_zip มองหา) คืน (path zip)"""
    base_dir.mkdir(parents=True, exist_ok=True)
    pkg = base_dir / "pkg"
    app = pkg / "app"
    (app / "backend").mkdir(parents=True)
    (app / "VERSION").write_text(version, encoding="utf-8")
    (app / "backend" / "server.py").write_text("# stub server\n", encoding="utf-8")
    (app / "backend" / "__init__.py").write_text("", encoding="utf-8")
    zp = base_dir / "update.zip"
    with zipfile.ZipFile(zp, "w") as z:
        for f in pkg.rglob("*"):
            if f.is_file():
                z.write(f, f.relative_to(pkg))   # arcname: app/...
    return zp


def test_sha256_file_matches_hashlib(tmp_path):
    import hashlib
    p = tmp_path / "f.bin"
    p.write_bytes(b"crimes-auto-update")
    assert server._sha256_file(p) == hashlib.sha256(b"crimes-auto-update").hexdigest()


def test_apply_update_good_checksum_installs(tmp_path):
    zp = _make_update_zip(tmp_path / "z1", "1.2.0")
    good = server._sha256_file(zp)
    dest = tmp_path / "dest1"
    dest.mkdir()
    ver = server._apply_update_from_zip(zp, dest, expected_sha256=good)
    assert ver == "1.2.0"
    assert (dest / "VERSION").read_text(encoding="utf-8").strip() == "1.2.0"
    assert (dest / "backend" / "server.py").exists()


def test_apply_update_bad_checksum_aborts_without_installing(tmp_path):
    zp = _make_update_zip(tmp_path / "z2", "1.2.0")
    dest = tmp_path / "dest2"
    dest.mkdir()
    with pytest.raises(ValueError, match="checksum"):
        server._apply_update_from_zip(zp, dest, expected_sha256="00" * 32)
    # ต้องไม่มีการติดตั้งใด ๆ เกิดขึ้น
    assert not (dest / "VERSION").exists()
    assert not (dest / "backend").exists()


def test_apply_update_checksum_is_case_insensitive(tmp_path):
    zp = _make_update_zip(tmp_path / "z3", "1.2.0")
    good_upper = server._sha256_file(zp).upper()
    dest = tmp_path / "dest3"
    dest.mkdir()
    ver = server._apply_update_from_zip(zp, dest, expected_sha256=good_upper)
    assert ver == "1.2.0"


def test_apply_update_no_checksum_still_installs(tmp_path):
    # ไม่มี sha256 ใน manifest -> ยังติดตั้งได้ (มี warning) เพื่อความเข้ากันได้ย้อนหลัง
    zp = _make_update_zip(tmp_path / "z4", "1.2.0")
    dest = tmp_path / "dest4"
    dest.mkdir()
    ver = server._apply_update_from_zip(zp, dest, expected_sha256=None)
    assert ver == "1.2.0"


def test_apply_update_preserves_existing_data_and_uploads(tmp_path):
    # ข้อมูลเดิม (backend/data, backend/uploads) ต้องไม่ถูกทับ
    zp = _make_update_zip(tmp_path / "z5", "1.3.0")
    dest = tmp_path / "dest5"
    (dest / "backend" / "data").mkdir(parents=True)
    (dest / "backend" / "uploads").mkdir(parents=True)
    (dest / "backend" / "data" / "data.db").write_text("KEEPME", encoding="utf-8")
    (dest / "backend" / "uploads" / "x.xlsx").write_text("KEEPME", encoding="utf-8")
    ver = server._apply_update_from_zip(zp, dest, expected_sha256=server._sha256_file(zp))
    assert ver == "1.3.0"
    assert (dest / "backend" / "data" / "data.db").read_text(encoding="utf-8") == "KEEPME"
    assert (dest / "backend" / "uploads" / "x.xlsx").read_text(encoding="utf-8") == "KEEPME"
