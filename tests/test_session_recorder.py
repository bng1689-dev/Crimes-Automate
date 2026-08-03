"""บันทึกขั้นตอน (session recorder) — ตรรกะควบคุม (ไม่แตะเบราว์เซอร์จริง)"""
import worker


def test_is_busy_includes_recording_and_blocks_other_runs():
    mgr = worker.RunManager()
    mgr.reset()
    mgr.state = "recording"
    assert mgr.is_busy() is True
    # ระหว่างบันทึกอยู่ ห้ามเริ่มค้น batch หรือเริ่มบันทึกซ้อน
    ok, _ = mgr.start([], channel="auto")
    assert ok is False
    ok2, _ = mgr.start_recording("https://ssl.crimespolice.com/index.html")
    assert ok2 is False


def test_capture_now_sets_event_and_desc():
    mgr = worker.RunManager()
    mgr.reset()
    mgr._capture_event.clear()
    mgr.capture_now("หน้าฟอร์มค้น")
    assert mgr._capture_event.is_set()
    assert mgr._capture_desc == "หน้าฟอร์มค้น"
    # ไม่ระบุ desc → มีค่าเริ่มต้น
    mgr.capture_now("")
    assert mgr._capture_desc == "บันทึกด้วยมือ"


def test_stop_recording_signals_finish():
    mgr = worker.RunManager()
    mgr.reset()
    mgr._stop = False
    mgr._close_event.clear()
    mgr._capture_event.clear()
    mgr.stop_recording()
    assert mgr._stop is True
    assert mgr._close_event.is_set()
    assert mgr._capture_event.is_set()


def test_recording_only_url_guard_is_in_server():
    # start_recording เองไม่ตรวจโดเมน (ตรวจที่ server /api/record/start) — เช็คว่ารับ url ได้
    mgr = worker.RunManager()
    mgr.reset()
    mgr.state = "running"          # busy → ปฏิเสธก่อนถึงการเปิดเบราว์เซอร์
    ok, _ = mgr.start_recording("https://ssl.crimespolice.com/index.html")
    assert ok is False
