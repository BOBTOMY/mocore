"""墨核 MoCore 桌面版 / PyInstaller 冻结入口（mocore-server）。

由 Tauri 壳启动时读取环境变量：
  MOCORE_DESKTOP=1        桌面单机模式（免登录、默认 127.0.0.1）
  MOCORE_PORT=<随机端口>   壳层选好的空闲端口
  MOCORE_HOST=127.0.0.1
  MOCORE_DATA_DIR=...     数据目录（%APPDATA%\\MoCore）
  MOCORE_LOG_DIR=...      日志目录（<数据目录>/logs）
  MOCORE_PARENT_PIPE=1    父进程退出（stdin 管道关闭）时自动优雅退出
  MOCORE_VERSION=...      壳层版本号

直接运行（开发）：python backend/mocore_server.py
"""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path


class _Tee:
    """把输出同时写到原始控制台与日志文件（冻结后控制台不可用时只写文件）。"""

    def __init__(self, original, log_file):
        self._original = original
        self._log_file = log_file

    def write(self, data: str) -> int:
        if self._original is not None:
            try:
                self._original.write(data)
            except Exception:  # noqa: BLE001
                pass
        try:
            self._log_file.write(data)
            self._log_file.flush()
        except Exception:  # noqa: BLE001
            pass
        return len(data)

    def flush(self) -> None:
        if self._original is not None:
            try:
                self._original.flush()
            except Exception:  # noqa: BLE001
                pass
        try:
            self._log_file.flush()
        except Exception:  # noqa: BLE001
            pass

    def isatty(self) -> bool:
        return False


def _setup_logging(data_dir: Path) -> None:
    """把 stdout/stderr 重定向到 <data_dir>/logs/server.log（简单滚动：>2MB 时转 .1）。"""
    log_dir = Path(os.getenv("MOCORE_LOG_DIR") or (data_dir / "logs")).expanduser()
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / "server.log"
        try:
            if log_path.exists() and log_path.stat().st_size > 2 * 1024 * 1024:
                backup = log_dir / "server.log.1"
                if backup.exists():
                    backup.unlink()
                log_path.rename(backup)
        except OSError:
            pass
        log_file = open(log_path, "a", encoding="utf-8", errors="replace", buffering=1)
    except OSError:
        return

    frozen = getattr(sys, "frozen", False)
    if not os.getenv("MOCORE_LOG_TO_STDERR") and frozen:
        # Windows GUI 子系统下没有控制台，sys.stdout / stderr 可能为 None
        sys.stdout = _Tee(None, log_file)
        sys.stderr = _Tee(None, log_file)
    else:
        sys.stdout = _Tee(sys.stdout, log_file)
        sys.stderr = _Tee(sys.stderr, log_file)


def _start_parent_watch(server) -> None:
    """桌面壳以管道连接子进程 stdin；壳退出 / 崩溃时管道关闭，这里优雅退出避免残留服务。"""

    def _watch() -> None:
        try:
            stream = sys.stdin.buffer if sys.stdin is not None else os.fdopen(0, "rb", buffering=0)
            # 阻塞直到父进程关闭管道（读到 EOF）
            while True:
                chunk = stream.read(4096)
                if not chunk:
                    break
        except Exception:  # noqa: BLE001 - 没有 stdin 时不影响服务运行
            return
        server.should_exit = True

    threading.Thread(target=_watch, name="mocore-parent-watch", daemon=True).start()


def main() -> None:
    from app.core.config import APP_NAME, APP_VERSION, settings

    _setup_logging(settings.data_dir)

    host = os.getenv("MOCORE_HOST") or ("127.0.0.1" if settings.desktop else "0.0.0.0")
    port = int(os.getenv("MOCORE_PORT") or settings.port)
    frozen = bool(getattr(sys, "frozen", False))

    print(
        f"[mocore-server] {APP_NAME} v{APP_VERSION} starting "
        f"host={host} port={port} desktop={settings.desktop} frozen={frozen} "
        f"data_dir={settings.data_dir} books_dir={settings.books_dir} pid={os.getpid()}",
        flush=True,
    )

    import uvicorn

    from app.main import app

    config = uvicorn.Config(
        app,
        host=host,
        port=port,
        log_level=os.getenv("MOCORE_LOG_LEVEL", "info"),
        access_log=False,
        timeout_graceful_shutdown=5,
    )
    server = uvicorn.Server(config)

    if os.getenv("MOCORE_PARENT_PIPE") == "1":
        _start_parent_watch(server)

    try:
        server.run()
    finally:
        print(f"[mocore-server] exited at {time.strftime('%Y-%m-%d %H:%M:%S')}", flush=True)


if __name__ == "__main__":
    main()
