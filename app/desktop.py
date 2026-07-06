"""CRIMES AUTO — Desktop launcher (pywebview)

เปิดแอปในหน้าต่างเดสก์ท็อปของตัวเอง (ไม่ต้องเปิดเบราว์เซอร์)
รัน Flask/Waitress ในเธรดเบื้องหลัง แล้วเปิดหน้าต่าง WebView ชี้มาที่เซิร์ฟเวอร์ในเครื่อง
"""
import socket
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "backend"))

import config  # noqa: E402  (ตั้งค่า path ของ backend)
import server  # noqa: E402  (Flask app — import จะ init_db ให้อัตโนมัติ)
import webview  # noqa: E402

HOST = "127.0.0.1"
PORT = 8770


def _serve():
    try:
        from waitress import serve
        serve(server.app, host=HOST, port=PORT, threads=8)
    except Exception as e:  # pragma: no cover
        print("server error:", e)


def _port_open(timeout=0.5):
    try:
        with socket.create_connection((HOST, PORT), timeout=timeout):
            return True
    except OSError:
        return False


def _wait_ready(timeout=25):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if _port_open(1):
            return True
        time.sleep(0.2)
    return False


def main():
    # ถ้าพอร์ตยังว่าง = ยังไม่มีเซิร์ฟเวอร์ → สตาร์ทเอง; ถ้ามีอยู่แล้วก็เปิดหน้าต่างชี้ไปที่เดิม
    if not _port_open():
        threading.Thread(target=_serve, daemon=True).start()
        _wait_ready()
    url = f"http://{HOST}:{PORT}"
    try:
        # เปิดให้ WebView2 ดาวน์โหลดไฟล์ได้ (ค่าเริ่มต้นเป็น False = กดปุ่ม Download แล้วเงียบ)
        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.create_window(
            "CRIMES AUTO", url,
            width=1280, height=820, min_size=(960, 640),
        )
        webview.start()
    except Exception as e:
        # เครื่องปลายทางอาจไม่มี WebView2 runtime → เปิดด้วยเบราว์เซอร์เริ่มต้นแทน (ใช้งานได้ครบเหมือนกัน)
        import webbrowser
        print(f"[!] เปิดหน้าต่างแอปไม่ได้ ({e}) — เปิดด้วยเบราว์เซอร์เริ่มต้นแทน: {url}")
        webbrowser.open(url)
        try:
            while _port_open(1):
                time.sleep(1)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
