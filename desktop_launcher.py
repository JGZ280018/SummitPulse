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


def find_free_port(preferred: int = 8088) -> int:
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
    port = find_free_port(8088)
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
