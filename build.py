"""打包 RDPWorkbench：打包前自动关闭占用输出文件的进程，并复制到根目录 dist。"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROJECT = ROOT / "rdp_workbench"
LOCAL_DIST = PROJECT / "dist" / "RDPWorkbench.exe"
FINAL_DIST = ROOT / "dist" / "RDPWorkbench.exe"
PROCESS_NAME = "RDPWorkbench.exe"


def _taskkill_path() -> str:
    return os.path.join(
        os.environ.get("SystemRoot", r"C:\Windows"), "System32", "taskkill.exe",
    )


def terminate_running_processes() -> None:
    """强制结束正在运行的 RDPWorkbench（含子进程），释放被占用的 exe。"""
    if os.name != "nt":
        return
    result = subprocess.run(
        [_taskkill_path(), "/F", "/T", "/IM", PROCESS_NAME],
        capture_output=True,
        text=True,
        encoding="mbcs",
        errors="replace",
    )
    if result.returncode == 0:
        print(f"已自动关闭占用程序：{PROCESS_NAME}")


def wait_until_replaceable(path: Path, timeout: float = 10.0) -> bool:
    """等待文件解除占用，可写即视为可替换。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with open(path, "r+b"):
                pass
            return True
        except FileNotFoundError:
            return True
        except OSError:
            terminate_running_processes()
            time.sleep(0.3)
    return False


def copy_to_root_dist() -> None:
    if not LOCAL_DIST.exists():
        raise SystemExit(f"未找到打包产物：{LOCAL_DIST}")
    FINAL_DIST.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(20):
        try:
            shutil.copy2(LOCAL_DIST, FINAL_DIST)
            print(f"已更新：{FINAL_DIST}")
            return
        except PermissionError:
            terminate_running_processes()
            time.sleep(0.3)
    raise SystemExit(f"无法替换被占用的文件：{FINAL_DIST}")


def main() -> int:
    terminate_running_processes()
    wait_until_replaceable(LOCAL_DIST)
    wait_until_replaceable(FINAL_DIST)
    result = subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", "RDPWorkbench.spec"],
        cwd=str(PROJECT),
    )
    if result.returncode != 0:
        return result.returncode
    copy_to_root_dist()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
