import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn

from app.main import app

PREFERRED_PORT = 8088


def is_existing_instance_running(port: int = PREFERRED_PORT) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/settings/public", timeout=1.2) as resp:
            return resp.status == 200 and b"google_oauth_configured" in resp.read()
    except Exception:
        return False


def find_free_port(preferred: int = PREFERRED_PORT) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def open_native_app_window(url: str):
    if sys.platform == "win32":
        candidates = [
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / r"Microsoft\Edge\Application\msedge.exe",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / r"Microsoft\Edge\Application\msedge.exe",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / r"Google\Chrome\Application\chrome.exe",
        ]
        for browser_exe in candidates:
            if browser_exe.exists():
                try:
                    subprocess.Popen([str(browser_exe), f"--app={url}", "--window-size=1320,880"])
                    return
                except Exception:
                    pass
    webbrowser.open(url)


def main():
    # Single-instance reuse: if SummitPulse background daemon is already active on 8088, just open window & exit wrapper
    if is_existing_instance_running(PREFERRED_PORT):
        open_native_app_window(f"http://127.0.0.1:{PREFERRED_PORT}")
        return

    port = find_free_port(PREFERRED_PORT)
    url = f"http://127.0.0.1:{port}"

    def _wait_and_open():
        for _ in range(40):
            try:
                urllib.request.urlopen(url, timeout=1)
                break
            except Exception:
                time.sleep(0.25)
        open_native_app_window(url)

    threading.Thread(target=_wait_and_open, daemon=True).start()
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="warning")


if __name__ == "__main__":
    main()
