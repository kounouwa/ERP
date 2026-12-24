"""启动本机 WD项目成本管理系统。双击 Start_WDERP.cmd，或用 Python 执行本文件。"""

import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent
PYTHON = ROOT / ".venv/Scripts/python.exe"
FRONTEND = ROOT / "frontend"
CONFIG = ROOT / "instance/django-mysql.json"
DATA = ROOT / "instance/mysql-data"
LOCAL = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
MYSQL = LOCAL / "ERPWorkbench/mysql/mysql-8.4.9-winx64"
LOGS = LOCAL / "ERPWorkbench/launcher" / hashlib.sha256(
    str(ROOT).casefold().encode("utf-8")
).hexdigest()[:12]
HOME = "http://127.0.0.1:5173/"
SECRETS = []
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def safe_text(value):
    text = str(value)
    for secret in SECRETS:
        if secret:
            text = text.replace(str(secret), "[已隐藏]")
    return text


def powershell(script):
    result = subprocess.run(
        [shutil.which("pwsh") or "powershell.exe", "-NoProfile",
         "-NonInteractive", "-Command", script],
        capture_output=True, encoding="utf-8", errors="replace",
        timeout=20, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if result.returncode:
        raise RuntimeError("无法核查端口归属。" + safe_text(result.stderr[-1500:]))
    return json.loads(result.stdout or "[]")


def check_listener(port, required_paths):
    # 同时检查绑定地址和进程入口，避免把其他项目的响应误判为本项目。
    records = powershell(
        "[Console]::OutputEncoding = [Text.UTF8Encoding]::new(); "
        f"$rows = @(Get-NetTCPConnection -State Listen -LocalPort {port} "
        "-ErrorAction SilentlyContinue); @(foreach ($row in $rows) { "
        "$p = Get-CimInstance Win32_Process -Filter "
        "('ProcessId=' + $row.OwningProcess) -ErrorAction Stop; "
        "[pscustomobject]@{address=$row.LocalAddress; pid=$row.OwningProcess; "
        "command=$p.CommandLine} }) | ConvertTo-Json -Compress"
    )
    if isinstance(records, dict):
        records = [records]
    for record in records:
        command = (record["command"] or "").replace("/", "\\").casefold()
        matches = all(str(path).replace("/", "\\").casefold() in command
                      for path in required_paths)
        if record["address"] not in ("127.0.0.1", "::1") or not matches:
            raise RuntimeError(
                f"端口 {port} 被其他服务占用，或绑定到了非回环地址"
                f"（进程 {record['pid']}）。请人工核实后重试。"
            )
    return bool(records)


def start_process(name, command, cwd):
    LOGS.mkdir(parents=True, exist_ok=True)
    log = LOGS / f"{name}-{time.time_ns()}.log"
    with log.open("ab") as output:
        process = subprocess.Popen(
            [str(item) for item in command], cwd=cwd, env=os.environ.copy(),
            stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
            creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
        )
    print(f"正在启动 {name}，日志 {log}", flush=True)
    return process, log


def wait_ready(name, probe, launched=None, timeout=60):
    deadline = time.monotonic() + timeout
    reason = "等待服务响应"
    while time.monotonic() < deadline:
        if launched and launched[0].poll() is not None:
            process, log = launched
            tail = log.read_bytes()[-6000:].decode("utf-8", errors="replace")
            raise RuntimeError(
                f"{name} 已退出，退出码 {process.returncode}。\n"
                f"{safe_text(tail)}\n日志 {log}"
            )
        try:
            if probe():
                print(f"{name} 已就绪", flush=True)
                return
        except (OSError, ValueError, urllib.error.URLError) as error:
            reason = safe_text(error)
        time.sleep(0.5)
    log_hint = f"，请检查日志 {launched[1]}" if launched else ""
    raise RuntimeError(f"{name} 等待就绪超时{log_hint}。{reason}")


def get_page(url):
    with HTTP.open(url, timeout=3) as response:
        return response.read(1024 * 1024).decode("utf-8")


def check_api(url):
    data = json.loads(get_page(url))
    return isinstance(data, dict) and all(key in data for key in ("account", "roles", "stages"))


def check_database():
    from django.db import connection
    from django.db.utils import OperationalError

    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT @@port, DATABASE(), @@datadir, @@version, @@bind_address")
            port, database, data, version, address = cursor.fetchone()
    except OperationalError as error:
        code = error.args[0] if error.args else "未知"
        if code in (2002, 2003, 2006, 2013):
            return False
        raise RuntimeError(f"MySQL 连接失败，错误码 {code}。请核对本机数据库配置和权限。") from None
    finally:
        connection.close()
    if (port != 3307 or database != "erp_contacts" or
            Path(data).resolve() != DATA.resolve() or not version.startswith("8.4.") or
            address != "127.0.0.1"):
        raise RuntimeError("3307 上的数据库与现有正式实例的版本、库名、目录或回环绑定不符。")
    return True


def launch():
    config = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
    SECRETS.extend(config.get(key) for key in ("password", "secret_key"))
    SECRETS.extend(os.environ.get(key) for key in ("ERP_MYSQL_PASSWORD", "DJANGO_SECRET_KEY"))
    if config.get("port") != 3307 or not config.get("password"):
        raise RuntimeError("本机 django-mysql.json 缺少正式实例的 3307 端口或连接凭据。")
    node = shutil.which("node.exe")
    vite = FRONTEND / "node_modules/vite/bin/vite.js"
    for path in (ROOT / "manage.py", vite, MYSQL / "bin/mysqld.exe",
                 DATA / "auto.cnf", DATA / "mysql.ibd", DATA / "erp_contacts",
                 FRONTEND / "dist/index.html", FRONTEND / "dist/monthly/index.html"):
        if not path.exists():
            raise RuntimeError(f"缺少现有运行依赖或正式数据库文件 {path}。")
    if not node:
        raise RuntimeError("找不到 Node.js，请确认本机现有 Node.js 已加入 PATH。")

    # 强制使用现有正式连接配置，避免继承演示库或其他终端的覆盖变量。
    for key in tuple(os.environ):
        if key.startswith("ERP_MYSQL_") or key in ("ERP_DJANGO_DB", "ERP_SQLITE_PATH"):
            os.environ.pop(key)
    os.environ.update({
        "DJANGO_SETTINGS_MODULE": "finance_site.settings",
        "ERP_MYSQL_CONFIG": str(CONFIG), "ERP_MYSQL_HOST": "127.0.0.1",
        "ERP_MYSQL_PORT": "3307", "ERP_MYSQL_DATABASE": "erp_contacts",
        "ERP_BACKEND_URL": "http://127.0.0.1:8010",
        "ERP_FRONTEND_URL": HOME, "ERP_FRONTEND_PORT": "5173",
        "ERP_LAN_MODE": "0", "DJANGO_ALLOWED_HOSTS": "localhost,127.0.0.1",
        "DJANGO_CSRF_ORIGINS": "http://127.0.0.1:5173,http://localhost:5173",
        "DJANGO_DEBUG": "1", "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1",
    })
    import django
    django.setup()
    from django.db import connection
    connection.settings_dict["OPTIONS"].update(connect_timeout=3, read_timeout=3)

    # 先检查所有端口，再启动，冲突时尽早给出中文提示。
    entries = {3307: [MYSQL / "bin/mysqld.exe"],
               8010: [PYTHON, ROOT / "manage.py"], 5173: [vite, " preview "]}
    running = {port: check_listener(port, paths) for port, paths in entries.items()}
    launched = None
    if not running[3307]:
        # 复用 README 中已核实的正式启动参数，明确禁用其他默认配置与 MySQL X。
        launched = start_process("MySQL", [
            MYSQL / "bin/mysqld.exe", "--no-defaults", f"--basedir={MYSQL}",
            f"--datadir={DATA}", "--port=3307", "--bind-address=127.0.0.1",
            "--mysqlx=OFF", "--console",
        ], ROOT)
    else:
        print("复用已运行的 MySQL", flush=True)
    wait_ready("MySQL 正式库（3307 / erp_contacts）", check_database, launched)
    check_listener(3307, entries[3307])

    launched = None
    if not running[8010]:
        launched = start_process("Django", [
            PYTHON, ROOT / "manage.py", "runserver", "127.0.0.1:8010", "--noreload",
        ], ROOT)
    else:
        print("复用已运行的 Django", flush=True)
    wait_ready("Django（8010）", lambda: check_api(
        "http://127.0.0.1:8010/api/erp/session/"), launched)
    check_listener(8010, entries[8010])

    launched = None
    if not running[5173]:
        launched = start_process("Vue", [
            node, vite, "preview", FRONTEND, "--host", "127.0.0.1",
            "--port", "5173", "--strictPort", "--configLoader", "native",
        ], FRONTEND)
    else:
        print("复用已运行的 Vue", flush=True)
    wait_ready("Vue（5173）", lambda: all(
        '/assets/' in get_page(url) for url in (HOME, HOME + 'monthly/')), launched)
    check_listener(5173, entries[5173])
    wait_ready("前端到 Django 的 API 代理", lambda: check_api(HOME + "api/erp/session/"))
    print(f"\nWD项目成本管理系统启动成功，首页 {HOME}\n关闭启动窗口后，服务继续运行。", flush=True)


def main():
    if os.name != "nt":
        raise RuntimeError("此启动脚本用于当前 Windows 本机环境。")
    if not PYTHON.is_file():
        raise RuntimeError(f"找不到项目 Python 环境 {PYTHON}。")
    if Path(sys.prefix).resolve() != (ROOT / ".venv").resolve():
        return subprocess.call([str(PYTHON), "-B", str(Path(__file__).resolve())], cwd=ROOT)
    os.chdir(ROOT)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    identity = hashlib.sha256(str(ROOT).casefold().encode("utf-8")).hexdigest()
    mutex = kernel.CreateMutexW(None, False, "Local\\WDERP-Start-" + identity)
    if not mutex:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if ctypes.get_last_error() == 183:
            raise RuntimeError("另一个 WD项目成本管理系统启动脚本正在执行，请稍后重试。")
        launch()
    finally:
        kernel.CloseHandle(mutex)
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n启动检查已取消，已启动的服务继续运行。", file=sys.stderr)
        sys.exit(130)
    except Exception as error:
        print("\n启动失败。" + safe_text(error), file=sys.stderr)
        sys.exit(1)
