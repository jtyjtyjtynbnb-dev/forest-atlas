"""Windows-friendly launcher for the local Forest Atlas Streamlit app.

The launcher deliberately starts Streamlit as a detached child process.  This
means a double-clicked batch file can finish while the local app keeps running,
and repeated clicks can reuse the already-running Forest Atlas instance.
"""

from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "forest_atlas" / "ui" / "app.py"
DEFAULT_PORT = 8002
MAX_PORT = 8011
HEALTH_TIMEOUT = 0.6
STARTUP_TIMEOUT = 25.0


def _log_path() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ForestAtlas" / "logs"
    base.mkdir(parents=True, exist_ok=True)
    return base / "streamlit.log"


def _notify(message: str, error: bool = False) -> None:
    """Print to the console, or show a message box when started windowless (pythonw / desktop shortcut)."""
    stream = sys.stderr if error else sys.stdout
    if stream is not None and getattr(stream, "write", None):
        try:
            print(message, file=stream)
            return
        except (OSError, ValueError):
            pass
    if os.name == "nt":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "Forest Atlas", 0x10 if error else 0x40)


def _dependencies_ready() -> str | None:
    try:
        import streamlit  # noqa: F401
    except ImportError:
        return "缺少 Streamlit。请在项目目录执行：py -m pip install -e ."
    return None


def _health(port: int) -> bool:
    """Return true only for a Streamlit health endpoint, not any port owner."""
    try:
        request = Request(f"http://127.0.0.1:{port}/_stcore/health", method="GET")
        with urlopen(request, timeout=HEALTH_TIMEOUT) as response:
            return response.status == 200 and response.read(32).strip().lower() == b"ok"
    except (OSError, URLError):
        return False


def _port_available(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _choose_port(requested: int) -> tuple[int, bool]:
    if _health(requested):
        return requested, True
    if _port_available(requested):
        return requested, False
    for port in range(requested + 1, MAX_PORT + 1):
        if _health(port):
            return port, True
        if _port_available(port):
            return port, False
    raise RuntimeError(
        f"端口 {requested}-{MAX_PORT} 都不可用。请关闭占用端口的程序后重试，"
        f"或使用 --port 指定其它端口。"
    )


def _python_for_server() -> str:
    """Prefer the console interpreter next to pythonw so Streamlit logs to the file normally."""
    executable = Path(sys.executable)
    if executable.stem.lower() == "pythonw":
        candidate = executable.with_name("python.exe")
        if candidate.is_file():
            return str(candidate)
    return str(executable)


def _start_streamlit(port: int, log_path: Path) -> None:
    if not APP.is_file():
        raise FileNotFoundError(f"找不到应用入口：{APP}")

    command = [
        _python_for_server(),
        "-m",
        "streamlit",
        "run",
        str(APP),
        "--server.address",
        "127.0.0.1",
        "--server.port",
        str(port),
        "--server.headless",
        "true",
        "--browser.gatherUsageStats",
        "false",
    ]
    log_handle = log_path.open("a", encoding="utf-8", errors="replace")
    log_handle.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] starting: {command!r}\n")
    log_handle.flush()

    flags = 0
    if os.name == "nt":
        flags = 0x00000008 | 0x00000200 | 0x08000000  # DETACHED_PROCESS | NEW_GROUP | NO_WINDOW
    try:
        subprocess.Popen(
            command,
            cwd=str(ROOT),
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            close_fds=True,
            creationflags=flags,
            start_new_session=os.name != "nt",
        )
    finally:
        log_handle.close()


def _wait_for_health(port: int, timeout: float = STARTUP_TIMEOUT) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _health(port):
            return True
        time.sleep(0.25)
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="启动本机 Forest Atlas 代码知识森林")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="首选端口，默认 8002")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    parser.add_argument("--quiet", action="store_true", help="成功时不弹出提示（桌面快捷方式使用）")
    parser.add_argument("--wait", type=float, default=STARTUP_TIMEOUT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    log_path = _log_path()
    try:
        missing = _dependencies_ready()
        if missing:
            raise RuntimeError(missing)
        port, reused = _choose_port(args.port)
        if not reused:
            _start_streamlit(port, log_path)
            if not _wait_for_health(port, args.wait):
                raise RuntimeError(
                    f"应用在 {args.wait:g} 秒内没有响应。请查看启动日志：{log_path}"
                )
        url = f"http://127.0.0.1:{port}/"
        if not args.no_browser:
            webbrowser.open(url, new=2)
        _notify(f"Forest Atlas 已启动：{url}\n启动日志：{log_path}") if not args.quiet else None
        return 0
    except Exception as exc:  # noqa: BLE001 - this is a user-facing launcher boundary
        _notify(f"Forest Atlas 启动失败：{exc}\n请查看启动日志：{log_path}", error=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
