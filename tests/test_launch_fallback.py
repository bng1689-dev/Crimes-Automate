"""#8 — launch_browser ต้องตั้ง flag เมื่อตกไปใช้ Chromium สำรอง (เพื่อเตือนผู้ใช้)"""
import engine


class _FakeCtx:
    def add_init_script(self, script):
        pass


class _FakeChromium:
    def __init__(self, chrome_ok):
        self.chrome_ok = chrome_ok
        self.calls = []

    def launch_persistent_context(self, **kw):
        self.calls.append(kw)
        if kw.get("channel") == "chrome" and not self.chrome_ok:
            raise RuntimeError("Chrome ของเครื่องไม่พร้อม")
        return _FakeCtx()


class _FakeP:
    def __init__(self, chrome_ok):
        self.chromium = _FakeChromium(chrome_ok)


def _no_profile_ops(monkeypatch):
    monkeypatch.setattr(engine, "kill_profile_browsers", lambda: 0)
    monkeypatch.setattr(engine, "clean_profile_lock", lambda: None)


def test_fallback_flag_true_when_chrome_missing(monkeypatch):
    _no_profile_ops(monkeypatch)
    p = _FakeP(chrome_ok=False)
    engine.launch_browser(p)
    assert engine.LAST_LAUNCH_USED_FALLBACK is True
    # ยืนยันว่ามีการลอง channel='chrome' ก่อน แล้วค่อย fallback (ไม่มี channel)
    channels = [c.get("channel") for c in p.chromium.calls]
    assert "chrome" in channels and None in channels


def test_no_fallback_flag_when_chrome_ok(monkeypatch):
    _no_profile_ops(monkeypatch)
    p = _FakeP(chrome_ok=True)
    engine.launch_browser(p)
    assert engine.LAST_LAUNCH_USED_FALLBACK is False
    # ใช้ Chrome จริงตั้งแต่ครั้งแรก — ไม่ต้อง fallback
    assert p.chromium.calls[0].get("channel") == "chrome"
    assert len(p.chromium.calls) == 1
