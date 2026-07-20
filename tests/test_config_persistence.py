"""secret_key ต้องถูก persist และคงที่ข้ามการรีสตาร์ท (แก้ risk จากบทวิเคราะห์)

secret_key ใช้เป็นทั้ง Flask session key และ salt แฮชเลขบัตร (db._id_salt)
ถ้าไม่คงที่ → session หลุดทุก restart และ hash เลขบัตรไม่ตรงกัน
"""
import auth


def test_load_config_persists_on_first_call(tmp_path, monkeypatch):
    p = tmp_path / "config.json"
    monkeypatch.setattr(auth, "CONFIG_PATH", p)
    assert not p.exists()
    cfg = auth.load_config()
    assert p.exists(), "load_config ต้องเขียน config.json ทันทีในครั้งแรก"
    assert cfg["secret_key"]


def test_secret_key_stable_across_reloads(tmp_path, monkeypatch):
    p = tmp_path / "config.json"
    monkeypatch.setattr(auth, "CONFIG_PATH", p)
    k1 = auth.load_config()["secret_key"]
    # จำลอง restart: โหลดใหม่จากไฟล์เดิม → key ต้องเท่าเดิม
    k2 = auth.load_config()["secret_key"]
    k3 = auth.get_secret_key()
    assert k1 == k2 == k3


def test_missing_key_is_filled_and_persisted(tmp_path, monkeypatch):
    import json
    p = tmp_path / "config.json"
    monkeypatch.setattr(auth, "CONFIG_PATH", p)
    # config เดิมที่ 'ไม่มี' secret_key (เช่นไฟล์เก่า) — ต้องถูกเติม + persist
    p.write_text(json.dumps({"port": 8770}), encoding="utf-8")
    cfg = auth.load_config()
    assert cfg["secret_key"]
    on_disk = json.loads(p.read_text(encoding="utf-8"))
    assert on_disk.get("secret_key") == cfg["secret_key"]


def test_existing_secret_key_is_not_regenerated(tmp_path, monkeypatch):
    import json
    p = tmp_path / "config.json"
    monkeypatch.setattr(auth, "CONFIG_PATH", p)
    p.write_text(json.dumps({"secret_key": "FIXED_KEEP_ME", "port": 8770}), encoding="utf-8")
    assert auth.load_config()["secret_key"] == "FIXED_KEEP_ME"
    assert auth.get_secret_key() == "FIXED_KEEP_ME"
