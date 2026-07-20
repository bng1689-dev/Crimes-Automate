"""ทดสอบการวินิจฉัยเมื่อเว็บเปลี่ยน DOM (#4) — ใช้ stub page ไม่ต้องเปิดเบราว์เซอร์จริง"""
from pathlib import Path

import pytest

import engine


class _FakeLocator:
    def __init__(self, count):
        self._c = count

    def count(self):
        return self._c


class _FakePage:
    """เลียนแบบ Playwright page เท่าที่ diagnostics/self-check ต้องใช้"""
    def __init__(self, html="<html><body>hi</body></html>", url="http://x/test",
                 present=(), screenshot_fails=False):
        self._html = html
        self.url = url
        self._present = set(present)          # selectors ที่ 'มี' บนหน้า
        self._screenshot_fails = screenshot_fails

    def locator(self, sel):
        return _FakeLocator(1 if sel in self._present else 0)

    def screenshot(self, path):
        if self._screenshot_fails:
            raise RuntimeError("no screenshot in this context")
        Path(path).write_bytes(b"\x89PNG\r\n\x1a\n")   # dummy PNG

    def content(self):
        return self._html


# ---------------- _find_id_input_selector ----------------
def test_find_id_input_prefers_inputPid():
    page = _FakePage(present={"#inputPid"})
    assert engine._find_id_input_selector(page) == "#inputPid"


def test_find_id_input_placeholder_fallback():
    page = _FakePage(present={'input[placeholder="เลขบัตรประชาชน"]'})
    assert engine._find_id_input_selector(page) == 'input[placeholder="เลขบัตรประชาชน"]'


def test_find_id_input_none_when_dom_changed():
    page = _FakePage(present=())   # เว็บเปลี่ยน DOM — ไม่มีช่องกรอกเลขบัตร
    assert engine._find_id_input_selector(page) is None


# ---------------- capture_diagnostics ----------------
def test_capture_diagnostics_saves_png_html_url():
    page = _FakePage(html="<html><body>CRIMES</body></html>", url="http://crimes/x")
    shot = engine.capture_diagnostics(page, "unit-test")
    assert shot is not None and shot.endswith(".png")
    png = Path(shot)
    assert png.exists() and png.read_bytes().startswith(b"\x89PNG")
    html = png.with_suffix(".html")
    assert html.exists() and "CRIMES" in html.read_text(encoding="utf-8")
    urlf = Path(str(png)[:-4] + ".url.txt")
    assert urlf.exists() and urlf.read_text(encoding="utf-8") == "http://crimes/x"


def test_capture_diagnostics_html_fallback_when_no_screenshot():
    page = _FakePage(screenshot_fails=True)
    shot = engine.capture_diagnostics(page, "no-shot")
    # ถ่ายภาพไม่ได้ แต่ต้องยังเก็บ HTML และคืน path ของ HTML
    assert shot is not None and shot.endswith(".html")
    assert Path(shot).exists()


def test_capture_diagnostics_never_raises_on_broken_page():
    class Broken:
        url = "x"
        def screenshot(self, path): raise RuntimeError("boom")
        def content(self): raise RuntimeError("boom")
    # ต้องไม่ throw ไม่ว่าอะไรจะพัง (best-effort)
    assert engine.capture_diagnostics(Broken(), "broken") is None


# ---------------- _prune_diagnostics ----------------
def test_prune_diagnostics_bounds_file_count(tmp_path):
    # สร้าง 25 ชุด (75 ไฟล์) แล้ว prune ให้เหลือ ~10 ชุด (30 ไฟล์)
    for i in range(25):
        stem = f"2026010{i:02d}-000000_x"
        for ext in (".png", ".html", ".url.txt"):
            (tmp_path / (stem + ext)).write_text("x", encoding="utf-8")
    engine._prune_diagnostics(tmp_path, keep_sets=10)
    remaining = list(tmp_path.glob("*"))
    assert len(remaining) <= 30
