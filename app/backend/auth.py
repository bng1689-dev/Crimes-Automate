"""Auth module — multi-user with roles, system config in config.json."""
import json
import secrets

import db  # user auth now lives in SQLite
from config import CONFIG_PATH  # ไฟล์ตั้งค่าระบบ (กำหนดที่ backend/config.py)


def _default_config():
    return {
        "secret_key": secrets.token_hex(32),
        "account": "",
        "display_name": "",
        "bind_host": "127.0.0.1",
        "port": 8770,
        "search_speed": 2,   # ระดับความเร็วการค้น 1(ช้าสุด)–5(เร็วสุด)
    }


def load_config():
    if CONFIG_PATH.exists():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            cfg = _default_config()
    else:
        cfg = _default_config()
    base = _default_config()
    for k, v in base.items():
        cfg.setdefault(k, v)
    return cfg


def save_config(cfg):
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def is_configured():
    return db.has_any_user()


def get_secret_key():
    return load_config()["secret_key"]
