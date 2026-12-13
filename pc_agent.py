#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PC Agent — GUI-агент на tkinter, управляющий компьютером через OpenAI-совместимый API.
OpenAI / OpenRouter / Groq / Together / Ollama / LM Studio. Один файл, без сборки в exe.

Установка зависимостей:
  pip install openai pyautogui pillow pyperclip cryptography

Запуск:
  python pc_agent.py            # приложение
  python pc_agent.py --check    # диагностика окружения (Tk, модули, инструменты)

Аварийный стоп: курсор в левый верхний угол экрана ИЛИ кнопка 🛑 ИЛИ Esc.
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import os
import platform
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import uuid
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox
from urllib import request as urlreq

# ─────────────────────────────────────────────────────────────────────────────
# 0. ОКРУЖЕНИЕ
# ─────────────────────────────────────────────────────────────────────────────

IS_WIN = platform.system() == "Windows"
IS_MAC = platform.system() == "Darwin"

try:
    from openai import OpenAI
except Exception:                                              # noqa: BLE001
    OpenAI = None

try:
    import pyautogui
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = 0.03
except Exception as _pg_err:                                   # noqa: BLE001
    pyautogui = None
    _PG_ERROR = str(_pg_err)
else:
    _PG_ERROR = ""

try:
    import pyperclip
except Exception:                                              # noqa: BLE001
    pyperclip = None

CFG_PATH = Path.home() / ".pc_agent_sessions.json"
KEY_PATH = Path.home() / ".pc_agent.key"
SHOT_DIR = Path.home() / "pc_agent_shots"

# ─────────────────────────────────────────────────────────────────────────────
# 1. ПАЛИТРА (Tokyo Night)
# ─────────────────────────────────────────────────────────────────────────────

BG        = "#1a1b26"
BG_CARD   = "#24283b"
BG_ENTRY  = "#1f2335"
BG_HOVER  = "#2f3549"
FG        = "#c0caf5"
FG_DIM    = "#7a83a8"
ACCENT    = "#7aa2f7"
BORDER    = "#414868"
USER_CLR  = "#9ece6a"
AI_CLR    = "#7aa2f7"
TOOL_CLR  = "#e0af68"
SYS_CLR   = "#bb9af7"
FAIL_CLR  = "#f7768e"
DARK_TXT  = "#1a1b26"
OK_CLR    = "#73daca"

FONT       = ("Segoe UI", 10)
FONT_SMALL = ("Segoe UI", 9)
FONT_BOLD  = ("Segoe UI", 10, "bold")
FONT_TITLE = ("Segoe UI", 15, "bold")
FONT_HEAD  = ("Segoe UI", 9, "bold")

# ─────────────────────────────────────────────────────────────────────────────
# 2. ФАБРИКА ВИДЖЕТОВ (защита от разницы Tk 8.6 / Tk 9.x)
# ─────────────────────────────────────────────────────────────────────────────

_MASTER = None
_PROBE: dict[type, set[str]] = {}
DROPPED: dict[str, set[str]] = {}


def _log_dropped(cls_name: str, opt: str) -> None:
    first = opt not in DROPPED.setdefault(cls_name, set())
    DROPPED[cls_name].add(opt)
    if first:
        print(f"[tk] {cls_name}: unsupported -> -{opt}", file=sys.stderr)


def _opts_for(cls) -> set[str] | None:
    """Какие опции эта сборка Tk принимает для класса cls (None = неизвестно)."""
    if cls in _PROBE:
        return _PROBE[cls]
    if _MASTER is None:
        return None
    try:
        probe = cls(_MASTER)
        opts = set(probe.keys())
        probe.destroy()
    except Exception:                                           # noqa: BLE001
        return None
    _PROBE[cls] = opts
    return opts


def mk(cls, master=None, **kw):
    """Создать виджет: отсеять неподдерживаемые опции вместо TclError."""
    global _MASTER
    if _MASTER is None and isinstance(master, tk.Misc):
        _MASTER = master
    m = master if master is not None else _MASTER
    opts = _opts_for(cls)
    if opts:
        for k in [k for k in kw if k.rstrip("_") not in opts]:
            kw.pop(k)
            _log_dropped(cls.__name__, k)
    for _ in range(30):
        try:
            return cls(m, **kw)
        except tk.TclError as e:
            mt = re.search(r"option \"(-?[A-Za-z0-9_]+)\"", str(e))
            bad = mt.group(1).lstrip("-") if mt else None
            if bad and bad in kw:
                kw.pop(bad)
                _log_dropped(cls.__name__, bad)
                continue
            raise
    raise tk.TclError(f"не удалось создать {cls.__name__}")


def fr(m, background=BG, **kw):
    opts = {"background": background}
    opts.update(kw)
    return mk(tk.Frame, m, **opts)


def lb(m, **kw):
    opts = {"foreground": FG, "background": BG, "font": FONT, "takefocus": False}
    opts.update(kw)
    return mk(tk.Label, m, **opts)


def bt(m, text, cmd, **kw):
    opts = {"background": BG_CARD, "foreground": FG, "font": FONT}
    opts.update(kw)
    opts.setdefault("text", text)
    opts.setdefault("command", cmd)
    opts.setdefault("relief", "flat")
    opts.setdefault("borderwidth", 0)
    opts.setdefault("padx", 10)
    opts.setdefault("pady", 5)
    opts.setdefault("cursor", "hand2")
    opts.setdefault("highlightthickness", 1)
    opts.setdefault("highlightbackground", BORDER)
    opts.setdefault("highlightcolor", ACCENT)
    opts.setdefault("activebackground", BG_HOVER)
    opts.setdefault("activeforeground", opts["foreground"])
    opts.setdefault("disabledforeground", FG_DIM)
    base_bg = opts["background"]
    b = mk(tk.Button, m, **opts)

    def enter(_e, w=b, c=base_bg):
        try:
            if str(w["state"]) == "normal":
                w.configure(background=BG_HOVER)
        except tk.TclError:
            pass

    def leave(_e, w=b, c=base_bg):
        try:
            w.configure(background=c)
        except tk.TclError:
            pass

    b.bind("<Enter>", enter)
    b.bind("<Leave>", leave)
    return b


def en(m, value="", show="", **kw):
    opts = {"background": BG_ENTRY, "foreground": FG, "insertbackground": FG,
            "disabledbackground": BG_ENTRY, "disabledforeground": FG_DIM,
            "relief": "flat", "borderwidth": 0, "font": FONT, "show": show,
            "highlightthickness": 1, "highlightbackground": BORDER,
            "highlightcolor": ACCENT, "selectbackground": ACCENT,
            "selectforeground": DARK_TXT}
    opts.update(kw)
    e = mk(tk.Entry, m, **opts)
    if value != "":
        e.insert(0, str(value))
    return e


def tx(m, **kw):
    opts = {"background": BG_CARD, "foreground": FG, "font": FONT, "relief": "flat",
            "borderwidth": 0, "highlightthickness": 1, "highlightbackground": BORDER,
            "highlightcolor": ACCENT, "wrap": "word", "insertbackground": FG,
            "padx": 8, "pady": 6, "selectbackground": ACCENT,
            "selectforeground": DARK_TXT}
    opts.update(kw)
    return mk(tk.Text, m, **opts)


def lbox(m, **kw):
    opts = {"background": BG_ENTRY, "foreground": FG, "font": FONT, "relief": "flat",
            "borderwidth": 0, "highlightthickness": 1, "highlightbackground": BORDER,
            "highlightcolor": ACCENT, "selectbackground": ACCENT,
            "selectforeground": DARK_TXT, "activestyle": "none",
            "exportselection": False, "selectmode": "single"}
    opts.update(kw)
    return mk(tk.Listbox, m, **opts)


def scr(m, widget, **kw):
    opts = {"command": widget.yview, "background": BG_ENTRY, "troughcolor": BG_CARD,
            "relief": "flat", "borderwidth": 0, "highlightthickness": 0, "width": 12}
    opts.update(kw)
    s = mk(tk.Scrollbar, m, **opts)
    try:
        widget.configure(yscrollcommand=s.set)
    except tk.TclError:
        pass
    return s


def chk(m, text, var, cmd=None, **kw):
    opts = {"text": text, "variable": var, "command": cmd, "background": BG_CARD,
            "foreground": FG, "activeforeground": FG, "activebackground": BG_CARD,
            "disabledforeground": FG_DIM, "selectcolor": BG_ENTRY, "relief": "flat",
            "borderwidth": 0, "highlightthickness": 0, "font": FONT_SMALL,
            "anchor": "w", "takefocus": False}
    opts.update(kw)
    c = mk(tk.Checkbutton, m, **opts)
    c.bind("<Enter>", lambda e, w=c: w.configure(background=BG_HOVER))
    c.bind("<Leave>", lambda e, w=c: w.configure(background=BG_CARD))
    return c


def modal(t, title, parent, w=520, h=420):
    t.title(title)
    t.configure(background=BG)
    t.geometry(f"{w}x{h}")
    t.minsize(min(420, w), min(300, h))
    if parent is not None:
        t.transient(parent)
        t.grab_set()


def _paint_tags(widget) -> None:
    """Теги чата и чек-листа плана — обязательно на обоих Text-виджетах."""
    for tag, color, bold in (("user", USER_CLR, True), ("ai", AI_CLR, False),
                             ("tool", TOOL_CLR, False), ("sys", SYS_CLR, False),
                             ("fail", FAIL_CLR, True), ("plan", FG, False),
                             ("dim", FG_DIM, False)):
        widget.tag_configure(tag, foreground=color,
                             font=FONT_BOLD if bold else FONT)
    widget.tag_configure("box", background=BG_ENTRY)


# ─────────────────────────────────────────────────────────────────────────────
# 3. ШИФРОВАНИЕ КЛЮЧА (DPAPI / Fernet / XOR-fallback)
# ─────────────────────────────────────────────────────────────────────────────

_DPAPI, _FERNET, _OBF = "dpapi:", "fernet:", "obf:"
_PREFIXES = (_DPAPI, _FERNET, _OBF)


def _machine_pad() -> bytes:
    raw = "|".join([os.environ.get("USERNAME") or os.environ.get("USER") or "user",
                    platform.node(), platform.machine(), str(os.cpu_count())])
    return hashlib.sha256(raw.encode("utf-8", "ignore")).digest()


class _BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_ulong), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob_out(b) -> bytes:
    data = ctypes.string_at(b.pbData, b.cbData)
    ctypes.windll.kernel32.LocalFree(b.pbData)
    return data


def _dpapi_encrypt(data: bytes) -> bytes:
    src = _BLOB(len(data), ctypes.create_string_buffer(data, len(data)))
    dst = _BLOB()
    if not ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(src), "PC Agent", None, None, None, 0x01, ctypes.byref(dst)):
        raise OSError("CryptProtectData failed")
    return _blob_out(dst)


def _dpapi_decrypt(data: bytes) -> bytes:
    src = _BLOB(len(data), ctypes.create_string_buffer(data, len(data)))
    dst = _BLOB()
    if not ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(src), None, None, None, None, 0x01, ctypes.byref(dst)):
        raise OSError("CryptUnprotectData failed")
    return _blob_out(dst)


def _get_fernet():
    from cryptography.fernet import Fernet
    if KEY_PATH.exists():
        key = KEY_PATH.read_bytes().strip()
    else:
        key = Fernet.generate_key()
        KEY_PATH.write_bytes(key)
        try:
            os.chmod(str(KEY_PATH), 0o600)
        except OSError:
            pass
    return Fernet(key)


def _xor(data: bytes) -> bytes:
    pad = _machine_pad()
    return bytes(b ^ pad[i % len(pad)] for i, b in enumerate(data))


def encrypt_secret(text: str) -> str:
    if not text or text.startswith(_PREFIXES):
        return text
    raw = text.encode("utf-8")
    if IS_WIN:
        try:
            return _DPAPI + base64.b64encode(_dpapi_encrypt(raw)).decode()
        except Exception:                                       # noqa: BLE001
            pass
    try:
        return _FERNET + _get_fernet().encrypt(raw).decode()
    except Exception:                                           # noqa: BLE001
        pass
    return _OBF + base64.b64encode(_xor(raw)).decode()


def decrypt_secret(stored: str) -> str:
    if not stored:
        return ""
    try:
        if stored.startswith(_DPAPI) and IS_WIN:
            return _dpapi_decrypt(base64.b64decode(stored[len(_DPAPI):])).decode("utf-8")
        if stored.startswith(_FERNET):
            return _get_fernet().decrypt(stored[len(_FERNET):].encode()).decode("utf-8")
        if stored.startswith(_OBF):
            return _xor(base64.b64decode(stored[len(_OBF):])).decode("utf-8")
    except Exception:                                           # noqa: BLE001
        return ""
    return stored


# ─────────────────────────────────────────────────────────────────────────────
# 4. ПРОМПТЫ
# ─────────────────────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """Ты — PC Agent, ассистент, который реально управляет компьютером пользователя.

ПРАВИЛА:
1. Думай шагами: цель → инструменты → проверка результата → следующий шаг.
2. После действия, меняющего экран (скриншот, клик, запуск программы), сделай скриншот
   и сверься с ним, если это возможно.
3. Никогда не выдумывай содержимое файлов и результаты команд — читай их инструментами.
4. Опасные действия (удаление, завершение процессов, произвольные команды, блокировка экрана)
   пользователь подтверждает вручную. Не удаляй то, в чём не уверен.
5. Пути указывай полностью (~ или абсолютные). Не используй rm -rf / и подобное.
6. Если задача неясна — задай ОДИН уточняющий вопрос вместо догадок.
7. Если инструмент вернул ошибку — проанализируй текст ошибки и попробуй другой путь,
   максимум 3 попытки, затем честно сообщи о проблеме.
8. Отвечай пользователю на его языке, кратко и по делу. Не показывай внутренний JSON.
9. Когда задача выполнена — напиши итог: что сделано, где результат, что проверить.
"""

PLANNER_PROMPT = """Ты — планировщик. Получив цель, разбей её на короткие линейные шаги для
агента, управляющего компьютером. Ответь ТОЛЬКО JSON-массивом строк, без пояснений и без ```.
Пример: ["Открыть проводник", "Перейти в Downloads", "Отсортировать по дате"]
Максимум 10 шагов. Каждый шаг — одно проверяемое действие. Не добавляй шаги «проверить результат».
"""


# ─────────────────────────────────────────────────────────────────────────────
# 5. ИНСТРУМЕНТЫ
# ─────────────────────────────────────────────────────────────────────────────

SEC = {"home_only": True, "pause": None}


def _limit(text, n: int = 6000) -> str:
    text = "" if text is None else str(text)
    return text if len(text) <= n else text[:n] + f"\n…[обрезано {len(text) - n} симв.]"


def sh_quote(s) -> str:
    return "'" + str(s).replace("'", "'\\''") + "'"


def _sh(cmd: str, timeout: int = 120, cwd: str | None = None) -> dict:
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                           timeout=timeout, cwd=cwd or None,
                           encoding="utf-8", errors="replace")
        return {"exit_code": p.returncode,
                "stdout": _limit(p.stdout or "", 5000),
                "stderr": _limit(p.stderr or "", 2500)}
    except subprocess.TimeoutExpired:
        return {"error": f"timeout {timeout}s"}
    except Exception as e:                                      # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}


def _resolve(p) -> Path:
    if not p:
        raise ValueError("пустой путь")
    pp = Path(os.path.expandvars(os.path.expanduser(str(p).strip().strip('"'))))
    if not pp.is_absolute():
        pp = Path.cwd() / pp
    rp = Path(os.path.normpath(str(pp)))
    if SEC["home_only"]:
        home = Path.home().resolve()
        try:
            check = rp.resolve() if rp.exists() else rp
        except Exception:                                       # noqa: BLE001
            check = rp
        if check != home and home not in Path(str(check)).parents:
            raise PermissionError(
                f"Путь вне домашней папки ({home}). Сними галку «🔒 Только HOME».")
    return rp


def _no_gui() -> dict:
    return {"error": f"pyautogui недоступен: {_PG_ERROR or 'нет дисплея'}"}


def t_run_command(a):
    return _sh(a["command"], int(a.get("timeout") or 120), a.get("cwd"))


def t_list_directory(a):
    d = _resolve(a.get("path") or ".")
    if not d.exists():
        return {"error": f"нет пути: {d}"}
    out = []
    for i, e in enumerate(sorted(d.iterdir(), key=lambda x: (x.is_file(), x.name.lower()))):
        if i > 400:
            out.append("…больше 400 записей")
            break
        try:
            out.append(f"{'d' if e.is_dir() else '-'} {e.stat().st_size:>10}  {e.name}")
        except OSError:
            out.append(f"? {e.name}")
    return {"path": str(d), "count": len(out), "entries": _limit("\n".join(out))}


def t_read_file(a):
    f = _resolve(a["path"])
    if not f.is_file():
        return {"error": f"нет файла: {f}"}
    lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
    n = int(a.get("max_lines") or 400)
    txt = "\n".join(lines[:n])
    if len(lines) > n:
        txt += f"\n…[всего строк {len(lines)}]"
    return {"path": str(f), "size": f.stat().st_size, "content": _limit(txt)}


def t_write_file(a):
    f = _resolve(a["path"])
    f.parent.mkdir(parents=True, exist_ok=True)
    with open(f, "a" if a.get("append") else "w", encoding="utf-8") as fh:
        fh.write(str(a.get("content") or ""))
    return {"ok": True, "path": str(f), "bytes": f.stat().st_size}


def t_delete_path(a):
    p = _resolve(a["path"])
    if not p.exists():
        return {"error": f"нет пути: {p}"}
    if p.is_dir():
        if not a.get("recursive"):
            return {"error": "это папка; нужен recursive=true"}
        shutil.rmtree(p)
    else:
        p.unlink()
    return {"ok": True, "deleted": str(p)}


def t_create_folder(a):
    d = _resolve(a["path"])
    d.mkdir(parents=True, exist_ok=True)
    return {"ok": True, "path": str(d)}


def t_move_path(a):
    s, d = _resolve(a["src"]), _resolve(a["dst"])
    if not s.exists():
        return {"error": f"нет источника: {s}"}
    d.parent.mkdir(parents=True, exist_ok=True)
    return {"ok": True, "moved": str(shutil.move(str(s), str(d)))}


def t_copy_path(a):
    s, d = _resolve(a["src"]), _resolve(a["dst"])
    if not s.exists():
        return {"error": f"нет источника: {s}"}
    d.parent.mkdir(parents=True, exist_ok=True)
    r = shutil.copytree(s, d, dirs_exist_ok=True) if s.is_dir() else shutil.copy2(s, d)
    return {"ok": True, "copied": str(r)}


def t_search_files(a):
    root = _resolve(a.get("root") or ".")
    pat = str(a.get("pattern") or "*")
    lim = int(a.get("limit") or 100)
    hits = []
    for p in root.rglob(pat):
        hits.append(str(p))
        if len(hits) >= lim:
            hits.append("…достигнут лимит")
            break
    return {"root": str(root), "pattern": pat, "found": len(hits),
            "paths": _limit("\n".join(hits), 4000)}


def t_open_path(a):
    p = _resolve(a["path"])
    if not p.exists():
        return {"error": f"нет пути: {p}"}
    if IS_WIN:
        os.startfile(str(p))                                    # noqa: S606
    elif IS_MAC:
        subprocess.Popen(["open", str(p)])
    else:
        subprocess.Popen(["xdg-open", str(p)])
    return {"ok": True, "opened": str(p)}


def t_open_url(a):
    import webbrowser
    url = str(a["url"]).strip()
    if not url.startswith("http"):
        url = "https://" + url
    webbrowser.open(url)
    return {"ok": True, "url": url}


def t_system_info(a):
    info = {"os": platform.system(), "release": platform.release(),
            "version": platform.version(), "machine": platform.machine(),
            "python": platform.python_version(), "hostname": platform.node(),
            "user": os.environ.get("USERNAME") or os.environ.get("USER"),
            "cpu_count": os.cpu_count(), "home": str(Path.home()),
            "cwd": os.getcwd(), "tk": tk.TkVersion}
    try:
        du = shutil.disk_usage(str(Path.home()))
        info["disk_total_gb"] = round(du.total / 2**30, 1)
        info["disk_free_gb"] = round(du.free / 2**30, 1)
    except OSError:
        pass
    if IS_WIN:
        class MSX(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MSX()
        m.dwLength = ctypes.sizeof(MSX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            info["ram_total_gb"] = round(m.ullTotalPhys / 2**30, 1)
            info["ram_free_gb"] = round(m.ullAvailPhys / 2**30, 1)
    return info


def t_get_time(a):
    n = datetime.now()
    return {"iso": n.isoformat(timespec="seconds"),
            "local": n.strftime("%Y-%m-%d %H:%M:%S %A"), "tz": time.strftime("%Z")}


def t_lock_screen(a):
    if IS_WIN:
        ctypes.windll.user32.LockWorkStation()
    elif IS_MAC:
        _sh("pmset displaysleepnow")
    else:
        return {"error": "на Linux не реализовано; используй run_command"}
    return {"ok": True, "note": "экран заблокирован"}


def t_list_processes(a):
    top = int(a.get("limit") or 30)
    if IS_WIN:
        r = _sh("tasklist /fo csv /nh")
        rows = [x for x in (r.get("stdout") or "").splitlines() if x.strip()]
    else:
        r = _sh(f"ps -eo pid,pcpu,pmem,comm --sort=-pcpu | head -n {top + 1}")
        rows = (r.get("stdout") or "").splitlines()
    return {"count": len(rows), "processes": _limit("\n".join(rows[:top]), 4000),
            "stderr": r.get("stderr", "")}


def t_kill_process(a):
    name = str(a.get("name") or "").strip()
    pid = a.get("pid")
    if pid:
        cmd = f"taskkill /pid {int(pid)} /f" if IS_WIN else f"kill -9 {int(pid)}"
    elif name:
        cmd = f'taskkill /im "{name}" /f' if IS_WIN else f"pkill -9 -f {sh_quote(name)}"
    else:
        return {"error": "нужен name или pid"}
    return _sh(cmd, 30)


def t_set_volume(a):
    level = max(0, min(100, int(a.get("level") or 0)))
    if IS_WIN:
        vk_down, vk_up = 0xB0, 0xAF
        kb = ctypes.windll.user32.keybd_event
        for _ in range(50):
            kb(vk_down, 0, 2, 0)
            kb(vk_down, 0, 3, 0)
        for _ in range(level // 2):
            kb(vk_up, 0, 2, 0)
            kb(vk_up, 0, 3, 0)
        return {"ok": True, "level": level, "note": "точность ±2% (медиа-клавиши)"}
    if IS_MAC:
        return _sh(f'osascript -e "set volume output volume {level}"')
    return _sh(f"amixer -D pulse sset Master {level}% 2>/dev/null || "
               f"pactl set-sink-volume @DEFAULT_SINK@ {level}%")


def t_show_notification(a):
    title = str(a.get("title") or "PC Agent").replace("'", "")
    body = str(a.get("message") or "").replace("'", "")
    if IS_WIN:
        ps = ("Add-Type -A System.Windows.Forms;"
              "$n=New-Object Windows.Forms.NotifyIcon;"
              "$n.Icon=[System.Drawing.SystemIcons]::Information;$n.Visible=1;"
              f"$n.ShowBalloonTip(4000,'{title}','{body}','Info');"
              "Start-Sleep -s 4;$n.Dispose()")
        return _sh(f'powershell -NoProfile -Command "{ps}"', 20)
    if IS_MAC:
        return _sh(f"osascript -e 'display notification {json.dumps(body)} "
                   f"with title {json.dumps(title)}'")
    return _sh(f"notify-send {sh_quote(title)} {sh_quote(body)}")


def t_wait(a):
    sec = min(60.0, float(a.get("seconds") or 1))
    if callable(SEC["pause"]):
        SEC["pause"](sec)
    else:
        time.sleep(sec)
    return {"ok": True, "waited": sec}


def t_screenshot(a):
    if pyautogui is None:
        return _no_gui()
    region = None
    if a.get("x") is not None and a.get("y") is not None:
        region = (int(a["x"]), int(a["y"]), int(a["width"] or 400), int(a["height"] or 300))
    img = pyautogui.screenshot(region=region)
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    path = SHOT_DIR / f"shot_{datetime.now():%Y%m%d_%H%M%S_%f}.png"
    img.save(str(path))
    import io
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=80)
    return {"ok": True, "path": str(path), "size": list(img.size),
            "__image_b64__": base64.b64encode(buf.getvalue()).decode()}


def t_screen_info(a):
    if pyautogui is None:
        return _no_gui()
    return {"width": pyautogui.size().width, "height": pyautogui.size().height,
            "mouse": list(pyautogui.position())}


def t_mouse_move(a):
    if pyautogui is None:
        return _no_gui()
    pyautogui.moveTo(int(a["x"]), int(a["y"]),
                     duration=min(2.0, float(a.get("duration") or 0.2)))
    return {"ok": True, "pos": list(pyautogui.position())}


def t_mouse_click(a):
    if pyautogui is None:
        return _no_gui()
    btn = (a.get("button") or "left").lower()
    clicks = int(a.get("clicks") or 1)
    if a.get("x") is not None and a.get("y") is not None:
        pyautogui.click(int(a["x"]), int(a["y"]), clicks=clicks, button=btn)
    else:
        pyautogui.click(button=btn, clicks=clicks)
    return {"ok": True, "pos": list(pyautogui.position())}


def t_mouse_double_click(a):
    if pyautogui is None:
        return _no_gui()
    if a.get("x") is not None and a.get("y") is not None:
        pyautogui.doubleClick(int(a["x"]), int(a["y"]))
    else:
        pyautogui.doubleClick()
    return {"ok": True, "pos": list(pyautogui.position())}


def t_mouse_scroll(a):
    if pyautogui is None:
        return _no_gui()
    amount = int(a.get("amount") or 3)
    if (a.get("direction") or "").lower() == "left":
        amount = -amount
    if a.get("x") is not None and a.get("y") is not None:
        pyautogui.scrollTo(int(a["x"]), int(a["y"]))
    pyautogui.scroll(amount)
    return {"ok": True, "amount": amount}


def t_keyboard_type(a):
    if pyautogui is None:
        return _no_gui()
    text = str(a.get("text") or "")
    if text.isascii():
        pyautogui.typewrite(text, interval=float(a.get("interval") or 0.02))
    elif pyperclip is not None:
        pyperclip.copy(text)                    # ⚠ перезаписывает буфер обмена
        pyautogui.hotkey("command", "v") if IS_MAC else pyautogui.hotkey("ctrl", "v")
    else:
        pyautogui.typewrite(text.encode("ascii", "ignore").decode())
    if a.get("press_enter"):
        pyautogui.press("enter")
    return {"ok": True, "chars": len(text)}


def t_keyboard_press(a):
    if pyautogui is None:
        return _no_gui()
    keys = [k.strip().lower() for k in re.split(r"[+,]", str(a.get("keys") or "")) if k.strip()]
    if not keys:
        return {"error": "пустой список клавиш"}
    if len(keys) > 1:
        pyautogui.hotkey(*keys)
    else:
        for k in keys:
            pyautogui.press(k)
    return {"ok": True, "keys": keys}


def t_locate_on_screen(a):
    if pyautogui is None:
        return _no_gui()
    tpl = _resolve(a["image_path"])
    if not tpl.is_file():
        return {"error": f"нет шаблона: {tpl}"}
    try:
        box = pyautogui.locateOnScreen(str(tpl))
    except Exception as e:                                      # noqa: BLE001
        return {"error": f"не найдено: {e}"}
    if box is None:
        return {"found": False}
    c = pyautogui.center(box)
    return {"found": True, "box": list(box), "center": [c.x, c.y]}


def clip_get() -> str:
    if pyperclip is not None:
        return pyperclip.paste() or ""
    if IS_WIN:
        return _sh("powershell -NoProfile -Command Get-Clipboard").get("stdout", "")
    if IS_MAC:
        return _sh("pbpaste").get("stdout", "")
    return _sh("xclip -o -selection clipboard 2>/dev/null || xsel -b").get("stdout", "")


def clip_set(text: str) -> None:
    if pyperclip is not None:
        pyperclip.copy(text)
        return
    if IS_WIN:
        subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard"],
                       input=text, text=True, timeout=20)
    elif IS_MAC:
        subprocess.run(["pbcopy"], input=text.encode(), timeout=20)
    else:
        subprocess.run(["bash", "-c", "xclip -selection clipboard 2>/dev/null || xsel -b"],
                       input=text.encode(), timeout=20)


def t_get_clipboard(a):
    try:
        return {"text": _limit(clip_get(), 3000)}
    except Exception as e:                                      # noqa: BLE001
        return {"error": str(e)}


def t_set_clipboard(a):
    text = str(a.get("text") or "")
    try:
        clip_set(text)
        return {"ok": True, "chars": len(text)}
    except Exception as e:                                      # noqa: BLE001
        return {"error": str(e)}


def _str(d, **kw):
    return dict({"type": "string", "description": d}, **kw)


def _int(d, **kw):
    return dict({"type": "integer", "description": d}, **kw)


def _bool(d, **kw):
    return dict({"type": "boolean", "description": d}, **kw)


def _num(d, **kw):
    return dict({"type": "number", "description": d}, **kw)


def _t(name, desc, props, required=()):
    return {"type": "function", "function": {
        "name": name, "description": desc,
        "parameters": {"type": "object", "properties": props, "required": list(required)}}}


TOOLS = [
    _t("run_command", "Execute a shell command and return stdout/stderr/exit code.",
       {"command": _str("shell command line"), "cwd": _str("working dir (optional)"),
        "timeout": _int("seconds, default 120")}, ["command"]),
    _t("list_directory", "List files and folders in a directory.",
       {"path": _str("directory path, default '.'")}),
    _t("read_file", "Read a text file.",
       {"path": _str("file path"), "max_lines": _int("max lines, default 400")}, ["path"]),
    _t("write_file", "Write or append text to a file (creates parent dirs).",
       {"path": _str("file path"), "content": _str("text to write"),
        "append": _bool("append instead of overwrite")}, ["path", "content"]),
    _t("delete_path", "Delete a file or folder. PERMANENT, no recycle bin.",
       {"path": _str("target path"), "recursive": _bool("delete folder contents")}, ["path"]),
    _t("create_folder", "Create a directory (with parents).",
       {"path": _str("folder path")}, ["path"]),
    _t("move_path", "Move or rename a file/folder.",
       {"src": _str("source"), "dst": _str("destination")}, ["src", "dst"]),
    _t("copy_path", "Copy a file or folder.",
       {"src": _str("source"), "dst": _str("destination")}, ["src", "dst"]),
    _t("search_files", "Glob-search files recursively.",
       {"pattern": _str("glob like *.pdf"), "root": _str("start dir"),
        "limit": _int("max results")}, ["pattern"]),
    _t("open_path", "Open a file/folder with the default system app.",
       {"path": _str("path to open")}, ["path"]),
    _t("open_url", "Open a URL in the default browser.", {"url": _str("https://...")}, ["url"]),
    _t("system_info", "OS, CPU, RAM, disk, hostname, user, python/tk versions.", {}),
    _t("get_time", "Current local date, time and weekday.", {}),
    _t("lock_screen", "Lock the workstation screen.", {}),
    _t("list_processes", "List running processes (name/pid/cpu).", {"limit": _int("max rows")}),
    _t("kill_process", "Terminate a process by name or pid.",
       {"name": _str("process name like chrome.exe"), "pid": _int("process id")}),
    _t("set_volume", "Set system output volume level 0-100.", {"level": _int("0..100")}, ["level"]),
    _t("show_notification", "Show a desktop notification.",
       {"title": _str("title"), "message": _str("body")}, ["message"]),
    _t("wait", "Sleep for N seconds (interruptible).",
       {"seconds": _num("seconds to wait, max 60")}, ["seconds"]),
    _t("take_screenshot", "Capture the screen or a region. Saves PNG and shows you the image.",
       {"x": _int("left, optional"), "y": _int("top, optional"),
        "width": _int("region width"), "height": _int("region height")}),
    _t("screen_info", "Screen resolution and current mouse position.", {}),
    _t("mouse_move", "Move mouse cursor to absolute coordinates.",
       {"x": _int("x"), "y": _int("y"), "duration": _num("seconds, default 0.2")}, ["x", "y"]),
    _t("mouse_click", "Click at coordinates or at current position.",
       {"x": _int("x, optional"), "y": _int("y, optional"),
        "button": _str("left|right|middle"), "clicks": _int("count")}),
    _t("mouse_double_click", "Double click at coordinates.", {"x": _int("x"), "y": _int("y")}),
    _t("mouse_scroll", "Scroll the mouse wheel.",
       {"amount": _int("ticks, positive=down"), "direction": _str("left|right (optional)"),
        "x": _int("optional"), "y": _int("optional")}),
    _t("keyboard_type", "Type a text string (non-ascii goes via clipboard).",
       {"text": _str("text to type"), "interval": _num("delay between keys"),
        "press_enter": _bool("press Enter after")}, ["text"]),
    _t("keyboard_press", "Press key or hotkey combo, e.g. 'ctrl+s', 'alt+tab', 'enter'.",
       {"keys": _str("comma or plus separated keys")}, ["keys"]),
    _t("locate_on_screen", "Find a template image on screen (needs a PNG file).",
       {"image_path": _str("path to template png")}, ["image_path"]),
    _t("get_clipboard", "Read clipboard text.", {}),
    _t("set_clipboard", "Put text into clipboard.", {"text": _str("text")}, ["text"]),
]

TOOL_IMPL = {
    "run_command": t_run_command,
    "list_directory": t_list_directory,
    "read_file": t_read_file,
    "write_file": t_write_file,
    "delete_path": t_delete_path,
    "create_folder": t_create_folder,
    "move_path": t_move_path,
    "copy_path": t_copy_path,
    "search_files": t_search_files,
    "open_path": t_open_path,
    "open_url": t_open_url,
    "system_info": t_system_info,
    "get_time": t_get_time,
    "lock_screen": t_lock_screen,
    "list_processes": t_list_processes,
    "kill_process": t_kill_process,
    "set_volume": t_set_volume,
    "show_notification": t_show_notification,
    "wait": t_wait,
    "take_screenshot": t_screenshot,
    "screen_info": t_screen_info,
    "mouse_move": t_mouse_move,
    "mouse_click": t_mouse_click,
    "mouse_double_click": t_mouse_double_click,
    "mouse_scroll": t_mouse_scroll,
    "keyboard_type": t_keyboard_type,
    "keyboard_press": t_keyboard_press,
    "locate_on_screen": t_locate_on_screen,
    "get_clipboard": t_get_clipboard,
    "set_clipboard": t_set_clipboard,
}

DANGEROUS = {"run_command", "delete_path", "kill_process", "lock_screen"}


def tools_sanity() -> list[str]:
    """Имена из TOOLS должны совпадать с TOOL_IMPL."""
    names = {t["function"]["name"] for t in TOOLS}
    return sorted((names - set(TOOL_IMPL)) | (set(TOOL_IMPL) - names))


# ─────────────────────────────────────────────────────────────────────────────
# 6. OLLAMA
# ─────────────────────────────────────────────────────────────────────────────

OLLAMA_RECOMMENDED = ["llama3.1:8b", "qwen2.5:7b", "llama3.2:3b", "mistral-nemo:12b",
                      "hermes3:8b", "qwen2.5-coder:7b", "qwen2.5vl:7b",
                      "llama3.2-vision:11b", "deepseek-r1:8b"]


def ollama_base(host: str) -> str:
    h = (host or "").strip().rstrip("/")
    if h.endswith("/v1"):
        h = h[:-3]
    return h or "http://localhost:11434"


def ollama_get(base: str, path: str, timeout: float = 8.0):
    req = urlreq.Request(base + path, headers={"Content-Type": "application/json"})
    with urlreq.urlopen(req, timeout=timeout) as r:             # noqa: S310
        return json.loads(r.read().decode("utf-8", "replace"))


def _fmt_size(n) -> str:
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "?"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0
    return "?"


class OllamaDialog(tk.Toplevel):
    """🦙 Проверка сервера, список моделей, установка, подключение."""

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        modal(self, "🦙 Ollama", app.root, 580, 540)
        self._busy = False
        self.nq: queue.Queue = queue.Queue()

        head = fr(self)
        head.pack(fill="x", padx=10, pady=(10, 4))
        lb(head, text="Хост Ollama:", foreground=FG_DIM, font=FONT_SMALL).pack(side="left")
        self.host = en(head, ollama_base(app.settings.get("api_host")
                                         or "http://localhost:11434/v1"))
        self.host.pack(side="left", fill="x", expand=True, padx=8, ipady=4)
        bt(head, "Проверить", self.check).pack(side="left")

        self.status = lb(self, text="нажми «Проверить»", foreground=FG_DIM,
                         font=FONT_SMALL, anchor="w", justify="left")
        self.status.pack(fill="x", padx=12)

        wrap = fr(self)
        wrap.pack(fill="both", expand=True, padx=10, pady=8)
        self.lst = lbox(wrap)
        self.lst.pack(side="left", fill="both", expand=True)
        scr(wrap, self.lst).pack(side="left", fill="y")
        self.lst.bind("<Double-Button-1>", lambda e: self.use())

        row = fr(self)
        row.pack(fill="x", padx=10, pady=(0, 6))
        lb(row, text="установить:", foreground=FG_DIM, font=FONT_SMALL).pack(side="left")
        self.pull_name = en(row)
        self.pull_name.pack(side="left", fill="x", expand=True, padx=8, ipady=4)
        self.pull_name.bind("<Return>", lambda e: self.pull())
        bt(row, "⬇ Скачать", self.pull).pack(side="left")

        rec = fr(self)
        rec.pack(fill="x", padx=10)
        lb(rec, text="рекомендуемые (клик = подставить):", foreground=FG_DIM,
           font=FONT_SMALL).pack(anchor="w")
        inner = fr(rec)
        inner.pack(fill="x", pady=(2, 6))
        for m in OLLAMA_RECOMMENDED:
            bt(inner, m, lambda mm=m: self._suggest(mm), font=FONT_SMALL,
               padx=8, pady=3).pack(side="left", padx=2, pady=2)

        bot = fr(self)
        bot.pack(fill="x", padx=10, pady=(6, 4))
        bt(bot, "✅ Подключить выбранную", self.use, background=ACCENT,
           foreground=DARK_TXT).pack(side="left")
        bt(bot, "Закрыть", self.destroy).pack(side="right")

        self.log = tx(self, height=4, background=BG_ENTRY, foreground=FG_DIM,
                      font=FONT_SMALL, state="disabled")
        self.log.pack(fill="x", padx=10, pady=(0, 10))
        self.after(80, self._drain)
        self.check()

    # --- только из главного потока ---

    def _post(self, fn, *args):
        self.nq.put((fn, args))

    def _drain(self):
        try:
            while True:
                fn, args = self.nq.get_nowait()
                try:
                    fn(*args)
                except tk.TclError:
                    pass
        except queue.Empty:
            pass
        try:
            self.after(80, self._drain)
        except tk.TclError:
            pass

    def _suggest(self, m):
        self.pull_name.delete(0, "end")
        self.pull_name.insert(0, m)

    def _note(self, txt, color=FG_DIM):
        self.log.configure(state="normal")
        self.log.insert("end", str(txt) + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")
        self.status.configure(text=str(txt).splitlines()[-1][:110], foreground=color)

    def _fill(self, models):
        self.lst.delete(0, "end")
        for m in models:
            self.lst.insert("end", f"{m.get('name')}   ·   {_fmt_size(m.get('size'))}")
        if not models:
            self.lst.insert("end", "(пусто — скачай что-нибудь ниже)")
        self._note(f"доступно моделей: {len(models)}")

    # --- потоковые операции ---

    def check(self):
        base = ollama_base(self.host.get())

        def work():
            try:
                v = ollama_get(base, "/api/version")
                self._post(self._note, f"сервер OK · v{v.get('version', '?')} · {base}", OK_CLR)
                self.refresh(base)
            except Exception as e:                              # noqa: BLE001
                self._post(self._note,
                           f"сервер не отвечает: {type(e).__name__}: {e}\nзапусти: ollama serve",
                           FAIL_CLR)
        threading.Thread(target=work, daemon=True).start()

    def refresh(self, base):
        def work():
            try:
                models = ollama_get(base, "/api/tags").get("models", [])
                self._post(self._fill, models)
            except Exception as e:                              # noqa: BLE001
                self._post(self._note, f"список моделей: {e}", FAIL_CLR)
        threading.Thread(target=work, daemon=True).start()

    def pull(self):
        name = self.pull_name.get().strip()
        if not name:
            self._note("впиши имя модели, напр. llama3.2:3b", FAIL_CLR)
            return
        if self._busy:
            self._note("уже качается…", FAIL_CLR)
            return
        self._busy = True
        base = ollama_base(self.host.get())
        body = json.dumps({"name": name, "stream": True}).encode()

        def work():
            try:
                req = urlreq.Request(base + "/api/pull", data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
                with urlreq.urlopen(req, timeout=None) as r:    # noqa: S310
                    for raw in r:
                        line = raw.decode("utf-8", "replace").strip()
                        if not line:
                            continue
                        try:
                            j = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        st = j.get("status", "")
                        done, tot = j.get("completed"), j.get("total")
                        if done is not None and tot:
                            st = f"{st} {_fmt_size(done)} / {_fmt_size(tot)} ({done * 100 // tot}%)"
                        self._post(self._note, st, TOOL_CLR)
                self._post(self._note, f"готово: {name}", OK_CLR)
                self._post(self.check)
            except Exception as e:                              # noqa: BLE001
                self._post(self._note, f"ошибка: {e}", FAIL_CLR)
            finally:
                self._busy = False
        threading.Thread(target=work, daemon=True).start()

    def use(self):
        i = self.lst.curselection()
        if not i:
            self._note("выбери модель в списке", FAIL_CLR)
            return
        self.app.set_ollama(self.host.get(), self.lst.get(i[0]).split("   ·   ")[0].strip())
        self._note("подключено — см. поле «Модель»", OK_CLR)


# ─────────────────────────────────────────────────────────────────────────────
# 7. МЕЛКИЕ ОКНА (создаются только из главного потока)
# ─────────────────────────────────────────────────────────────────────────────

def simple_prompt(parent, label, initial="") -> str | None:
    win = tk.Toplevel(parent)
    modal(win, label, parent, 400, 150)
    result: list[str] = []
    lb(win, text=label, font=FONT).pack(anchor="w", padx=12, pady=(12, 2))
    e = en(win, initial)
    e.pack(fill="x", padx=12, ipady=5)
    e.focus_set()
    e.select_range(0, "end")

    def ok(_=None):
        result.append(e.get().strip())
        win.destroy()

    e.bind("<Return>", ok)
    row = fr(win)
    row.pack(fill="x", padx=12, pady=12)
    bt(row, "OK", ok, background=ACCENT, foreground=DARK_TXT, pady=4).pack(side="right",
                                                                          padx=(6, 0))
    bt(row, "Отмена", win.destroy, pady=4).pack(side="right")
    win.wait_window()
    return result[0] if result else None


class ModelPicker(tk.Toplevel):
    def __init__(self, parent, choices, current, on_pick):
        super().__init__(parent)
        modal(self, "выбор модели", parent, 420, 440)
        self.choices = choices
        self.on_pick = on_pick
        lb(self, text="Модель", foreground=ACCENT,
           font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=12, pady=(10, 4))
        wrap = fr(self)
        wrap.pack(fill="both", expand=True, padx=12)
        self.lb = lbox(wrap)
        self.lb.pack(side="left", fill="both", expand=True)
        scr(wrap, self.lb).pack(side="left", fill="y")
        for i, c in enumerate(choices):
            self.lb.insert("end", c)
            if c == current:
                self.lb.selection_clear(0, "end")
                self.lb.selection_set(i)
                self.lb.see(i)
        self.lb.bind("<Double-Button-1>", lambda e: self.ok())
        self.lb.bind("<Return>", lambda e: self.ok())
        bt(self, "✅ Выбрать", self.ok, background=ACCENT,
           foreground=DARK_TXT, pady=5).pack(pady=10)

    def ok(self):
        i = self.lb.curselection()
        if i:
            self.on_pick(self.choices[i[0]])
        self.destroy()


class ToolsDialog(tk.Toplevel):
    def __init__(self, parent):
        super().__init__(parent)
        modal(self, "🔧 инструменты", parent, 760, 560)
        lb(self, text=f"{len(TOOLS)} инструментов · ⚠ = нужно подтверждение",
           foreground=ACCENT, font=("Segoe UI", 11, "bold")).pack(anchor="w",
                                                                 padx=12, pady=(10, 4))
        t = tx(self, height=22, background=BG_ENTRY)
        t.pack(fill="both", expand=True, padx=12, pady=(0, 6))
        for fn in TOOLS:
            f = fn["function"]
            req = ", ".join(f["parameters"].get("required") or []) or "—"
            mark = "⚠ " if f["name"] in DANGEROUS else "  "
            t.insert("end", f"{mark}{f['name']}({req})\n     {f['description']}\n")
        t.configure(state="disabled")
        bt(self, "Закрыть", self.destroy, pady=5).pack(pady=(0, 10))


class PromptDialog(tk.Toplevel):
    def __init__(self, parent, value, on_ok):
        super().__init__(parent)
        modal(self, "⌨ Системный промпт агента", parent, 640, 520)
        lb(self, text="Отправляется модели первым сообщением:",
           foreground=FG_DIM, font=FONT_SMALL).pack(anchor="w", padx=10, pady=(10, 2))
        self.t = tx(self, height=18, background=BG_ENTRY)
        self.t.pack(fill="both", expand=True, padx=10, pady=4)
        self.t.insert("1.0", value)
        row = fr(self)
        row.pack(fill="x", padx=10, pady=10)
        bt(row, "Сбросить", lambda: (self.t.delete("1.0", "end"),
                                     self.t.insert("1.0", SYSTEM_PROMPT))).pack(side="left")
        bt(row, "Отмена", self.destroy).pack(side="right", padx=(6, 0))
        bt(row, "💾 Сохранить", lambda: (on_ok(self.t.get("1.0", "end").strip()),
                                        self.destroy()), background=ACCENT,
           foreground=DARK_TXT).pack(side="right")


# ─────────────────────────────────────────────────────────────────────────────
# 8. ПРИЛОЖЕНИЕ
# ─────────────────────────────────────────────────────────────────────────────

DEFAULT_MODEL_CHOICES = ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "gpt-4-turbo",
                         "llama3.1:8b", "qwen2.5:7b", "llama3.2:3b", "mistral-nemo:12b"]


class AgentApp:

    def __init__(self, root: tk.Tk):
        global _MASTER
        _MASTER = root
        self.root = root
        self.q: queue.Queue = queue.Queue()
        self.tasks: queue.Queue = queue.Queue()
        self.stop_event = threading.Event()
        self.allow_all_dangerous = False
        self._running = False
        self.pending_images: list[tuple[str, str]] = []
        self.plan_steps: list[str] = []
        self.plan_states: list[str] = []
        self.plan_on = False
        self._client = None
        self._client_sig = None
        self.sess_map: dict[int, int] = {}

        root.title("PC Agent")
        root.geometry("1180x780")
        root.minsize(940, 620)
        root.configure(background=BG)

        self._load()
        SEC["home_only"] = bool(self.settings.get("home_only", True))
        self._build_ui()
        self._render_session()
        SEC["pause"] = self._sleep

        threading.Thread(target=self._loop, daemon=True).start()
        self.root.after(60, self._poll)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._sys(f"готов · tk {tk.TkVersion} · {len(TOOLS)} инструментов · "
                  f"python {platform.python_version()}")

    # ── хранилище ──

    def _load(self):
        self.settings = {"api_host": "", "model": "gpt-4o-mini", "api_key": "",
                         "temperature": 0.3, "max_steps": 25, "ctx": 40,
                         "system_prompt": SYSTEM_PROMPT, "use_tools": True,
                         "send_images": True, "ask_dangerous": True, "home_only": True}
        self.sessions = []
        self.active = None
        try:
            raw = json.loads(CFG_PATH.read_text(encoding="utf-8"))
        except Exception:                                       # noqa: BLE001
            return
        st = raw.get("settings") or {}
        for k in list(self.settings):
            if k in st:
                self.settings[k] = st[k]
        if st.get("api_key"):
            self.settings["api_key"] = decrypt_secret(st["api_key"])
        for s in raw.get("sessions") or []:
            if isinstance(s, dict) and s.get("messages") is not None:
                self.sessions.append({"id": s.get("id") or uuid.uuid4().hex,
                                      "title": s.get("title") or "без названия",
                                      "created": s.get("created") or "",
                                      "messages": list(s.get("messages") or [])})
        self.active = raw.get("active") or (self.sessions[0]["id"] if self.sessions else None)

    def _save(self):
        st = dict(self.settings)
        if st.get("api_key"):
            st["api_key"] = encrypt_secret(st["api_key"])
        try:
            CFG_PATH.write_text(json.dumps({"version": 2, "active": self.active,
                                            "settings": st, "sessions": self.sessions},
                                           ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError as e:
            self._sys(f"не удалось сохранить: {e}")

    def _sess(self) -> dict:
        if self.active is None or not any(s["id"] == self.active for s in self.sessions):
            return self._new_session(silent=True)
        return next(s for s in self.sessions if s["id"] == self.active)

    def _new_session(self, silent=False):
        s = {"id": uuid.uuid4().hex, "title": f"сессия {len(self.sessions) + 1}",
             "created": datetime.now().isoformat(timespec="seconds"), "messages": []}
        self.sessions.insert(0, s)
        self.active = s["id"]
        if not silent:
            self._refresh_sessions()
            self._render_session()
            self._save()
        return s

    # ── UI ──

    def _build_ui(self):
        top = fr(self.root)
        top.pack(fill="x", padx=12, pady=(10, 4))
        lb(top, text="🤖 PC Agent", foreground=ACCENT, font=FONT_TITLE).pack(side="left")
        self.danger_lbl = lb(top, text="", foreground=FG_DIM, font=FONT_SMALL)
        self.danger_lbl.pack(side="left", padx=12)
        self.status = lb(top, text="○ ожидание", foreground=FG_DIM, font=FONT_SMALL)
        self.status.pack(side="right")

        body = fr(self.root)
        body.pack(fill="both", expand=True, padx=12, pady=4)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        side = fr(body, background=BG_CARD, highlightthickness=1,
                  highlightbackground=BORDER, highlightcolor=BORDER, width=312)
        side.grid(row=0, column=0, sticky="nsw", padx=(0, 10))
        side.grid_propagate(False)
        self._build_sessions_panel(side)
        self._build_settings_panel(side)

        right = fr(body)
        right.grid(row=0, column=1, sticky="nsew")
        right.rowconfigure(0, weight=1)
        right.columnconfigure(0, weight=1)

        cwrap = fr(right, background=BG_CARD, highlightthickness=1,
                   highlightbackground=BORDER, highlightcolor=ACCENT)
        cwrap.grid(row=0, column=0, sticky="nsew")
        cwrap.rowconfigure(0, weight=1)
        cwrap.columnconfigure(0, weight=1)
        self.chat = tx(cwrap, padx=12, pady=10, spacing1=2, spacing3=4,
                       highlightthickness=0)
        self.chat.grid(row=0, column=0, sticky="nsew")
        scr(cwrap, self.chat).grid(row=0, column=1, sticky="ns")
        _paint_tags(self.chat)
        self.chat.configure(state="disabled")
        self.chat.bind("<Control-c>", lambda e: self._copy_sel())

        self.plan_wrap = fr(right, background=BG_CARD, highlightthickness=1,
                            highlightbackground=BORDER, highlightcolor=ACCENT)
        self.plan_wrap.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        self.plan = tx(self.plan_wrap, height=7, background=BG_ENTRY, spacing1=1,
                       spacing3=1, highlightthickness=0)
        _paint_tags(self.plan)
        self.plan.configure(state="disabled")
        self.plan.pack(fill="both", expand=True)
        self.plan_wrap.grid_remove()

        bot = fr(right)
        bot.grid(row=2, column=0, sticky="ew", pady=(8, 2))
        bot.columnconfigure(0, weight=1)
        self.attach_lbl = lb(bot, text="", foreground=TOOL_CLR, font=FONT_SMALL,
                             anchor="w", justify="left")
        self.attach_lbl.grid(row=0, column=0, columnspan=3, sticky="ew")

        irow = fr(bot)
        irow.grid(row=1, column=0, columnspan=3, sticky="ew")
        self.inp = tx(irow, background=BG_ENTRY, height=3, padx=10, pady=8, spacing1=1)
        self.inp.pack(side="left", fill="both", expand=True)
        self.inp.bind("<Return>", self._on_enter)
        self.inp.bind("<Shift-Return>", lambda e: self.inp.insert("insert", "\n"))
        self.inp.bind("<Control-Return>", lambda e: self.send())
        self.inp.focus_set()

        col = fr(irow)
        col.pack(side="left", fill="y", padx=(8, 0))
        self.send_btn = bt(col, "▶ Отправить", self.send, background=ACCENT,
                           foreground=DARK_TXT)
        self.send_btn.pack(fill="x")
        self.stop_btn = bt(col, "🛑 Стоп", self.stop, background=BG_HOVER, foreground=FAIL_CLR)
        self.stop_btn.pack(fill="x", pady=(5, 0))
        self.stop_btn.configure(state="disabled")

        tools_row = fr(right)
        tools_row.grid(row=3, column=0, sticky="ew")
        for text, cmd in (("🧠 План", self.toggle_plan), ("📎 Картинка", self.attach_image),
                          ("🔧 Инструменты", self.show_tools),
                          ("📊 Система", self.quick_sysinfo), ("🖼 Скрин", self.quick_shot),
                          ("⬇ Экспорт .md", self.export_md),
                          ("🗑 Очистить чат", self.clear_chat),
                          ("⌨ Промпт", self.edit_prompt)):
            bt(tools_row, text, cmd, font=FONT_SMALL, padx=8, pady=3).pack(
                side="left", padx=3, pady=4)

        self.root.bind("<Escape>", lambda e: self.stop())
        self.root.bind("<Control-n>", lambda e: self._new_session())
        self._set_danger_label()
        for w, o in sorted(DROPPED.items()):
            self._sys(f"tk не поддерживает: {w}: {', '.join(sorted(o))}")

    def _build_sessions_panel(self, side):
        f = fr(side, background=BG_CARD)
        f.pack(fill="x", padx=8, pady=(8, 2))
        lb(f, text="СЕССИИ", background=BG_CARD, foreground=FG_DIM,
           font=FONT_HEAD).pack(anchor="w")
        r = fr(f, background=BG_CARD)
        r.pack(fill="x", pady=(2, 4))
        bt(r, "＋", lambda: self._new_session(), padx=9, pady=3).pack(side="left")
        bt(r, "✎", self.rename_session, padx=9, pady=3).pack(side="left", padx=3)
        bt(r, "🗑", self.delete_session, padx=9, pady=3).pack(side="left")
        bt(r, "↻", self._refresh_sessions, padx=9, pady=3).pack(side="left", padx=3)

        self.sess_list = lbox(side)
        self.sess_list.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.sess_list.bind("<<ListboxSelect>>", self._on_sess_pick)
        self._refresh_sessions()

    def _build_settings_panel(self, side):
        box = fr(side, background=BG_CARD)
        box.pack(fill="x", side="bottom", padx=8, pady=(0, 8))
        lb(box, text="КЛЮЧ / API", background=BG_CARD, foreground=FG_DIM,
           font=FONT_HEAD).pack(anchor="w", pady=(2, 4))

        lb(box, text="API-хост (пусто = OpenAI)", background=BG_CARD,
           foreground=FG_DIM, font=FONT_SMALL).pack(anchor="w")
        self.e_host = en(box, self.settings["api_host"])
        self.e_host.pack(fill="x", ipady=4, pady=(1, 6))
        self.e_host.bind("<FocusOut>", lambda e: self._setting("api_host", self.e_host.get()))

        lb(box, text="Модель", background=BG_CARD, foreground=FG_DIM,
           font=FONT_SMALL).pack(anchor="w")
        mr = fr(box, background=BG_CARD)
        mr.pack(fill="x", pady=(1, 6))
        self.e_model = en(mr, self.settings["model"])
        self.e_model.pack(side="left", fill="x", expand=True, ipady=4)
        self.e_model.bind("<FocusOut>", lambda e: self._setting("model", self.e_model.get()))
        bt(mr, "▾", self.pick_model, padx=7, pady=2).pack(side="left", padx=(4, 0))

        lb(box, text="API-ключ 🔒", background=BG_CARD, foreground=FG_DIM,
           font=FONT_SMALL).pack(anchor="w")
        kr = fr(box, background=BG_CARD)
        kr.pack(fill="x", pady=(1, 6))
        self.e_key = en(kr, self.settings["api_key"], show="•")
        self.e_key.pack(side="left", fill="x", expand=True, ipady=4)
        self.e_key.bind("<FocusOut>", lambda e: self._setting("api_key", self.e_key.get()))
        self.e_key.bind("<Control-v>", lambda e: (self.paste_key(), "break")[1])
        self.e_key.bind("<Control-V>", lambda e: (self.paste_key(), "break")[1])
        self.key_shown = False
        bt(kr, "📋", self.paste_key, padx=7, pady=2).pack(side="left", padx=(4, 0))
        bt(kr, "👁", self.toggle_key, padx=7, pady=2).pack(side="left", padx=(4, 0))
        bt(kr, "🦙", self.open_ollama, padx=8, pady=2).pack(side="left", padx=(4, 0))

        sr = fr(box, background=BG_CARD)
        sr.pack(fill="x", pady=(4, 6))
        lb(sr, text="шаги:", background=BG_CARD, foreground=FG_DIM,
           font=FONT_SMALL).pack(side="left")
        self.e_steps = en(sr, self.settings["max_steps"], width=4, justify="center")
        self.e_steps.pack(side="left", padx=6, ipady=2)
        self.e_steps.bind("<FocusOut>", lambda e: self._clamp_steps())
        self.e_steps.bind("<Return>", lambda e: self._clamp_steps())
        lb(sr, text="история:", background=BG_CARD, foreground=FG_DIM,
           font=FONT_SMALL).pack(side="left", padx=(10, 0))
        self.e_ctx = en(sr, self.settings["ctx"], width=4, justify="center")
        self.e_ctx.pack(side="left", padx=6, ipady=2)
        self.e_ctx.bind("<FocusOut>", lambda e: self._clamp_ctx())
        self.e_ctx.bind("<Return>", lambda e: self._clamp_ctx())

        for key, label in (("use_tools", "🔧 использовать инструменты"),
                           ("send_images", "👁 отправлять скриншоты модели"),
                           ("ask_dangerous", "⚠ спрашивать перед опасными"),
                           ("home_only", "🔒 файлы только внутри HOME")):
            var = tk.BooleanVar(value=bool(self.settings[key]))
            setattr(self, f"v_{key}", var)
            chk(box, label, var,
                lambda k=key, v=var: self._setting(k, bool(v.get()))).pack(fill="x")

        self.v_trust = tk.BooleanVar(value=False)
        chk(box, "🔓 доверять опасные до конца сессии", self.v_trust,
            lambda: self._trust(self.v_trust.get())).pack(fill="x")

    def _clamp_steps(self):
        try:
            v = max(1, min(60, int(float(self.e_steps.get()))))
        except ValueError:
            v = int(self.settings["max_steps"])
        self.e_steps.delete(0, "end")
        self.e_steps.insert(0, str(v))
        self._setting("max_steps", v)

    def _clamp_ctx(self):
        try:
            v = max(6, min(300, int(float(self.e_ctx.get()))))
        except ValueError:
            v = int(self.settings["ctx"])
        self.e_ctx.delete(0, "end")
        self.e_ctx.insert(0, str(v))
        self._setting("ctx", v)

    # ── действия UI ──

    def paste_key(self):
        """Вставить API-ключ из буфера обмена (кнопка 📋 или Ctrl+V в поле)."""
        try:
            text = self.root.clipboard_get()
        except tk.TclError:
            text = ""
        if not text and pyperclip is not None:
            try:
                text = pyperclip.paste() or ""
            except Exception:                                   # noqa: BLE001
                text = ""
        text = text.strip()
        if not text:
            self._sys("буфер обмена пуст — сначала скопируй ключ")
            return
        self.e_key.delete(0, "end")
        self.e_key.insert(0, text)
        self._setting("api_key", text)
        self._sys("ключ вставлен и сохранён 🔒")

    def _trust(self, on: bool):
        self.allow_all_dangerous = bool(on)
        self._set_danger_label()

    def _setting(self, key, value):
        if self.settings.get(key) == value:
            return
        self.settings[key] = value
        if key in ("api_host", "api_key", "model", "temperature"):
            self._client = None
        if key == "home_only":
            SEC["home_only"] = bool(value)
        if key == "ask_dangerous":
            self._put("danger", False)
            self.v_trust.set(False)
            self._set_danger_label()
        self._save()

    def _set_danger_label(self):
        if self.allow_all_dangerous:
            self.danger_lbl.configure(text="⚠ опасные: разрешены", foreground=FAIL_CLR)
        elif self.settings.get("ask_dangerous"):
            self.danger_lbl.configure(text="⚠ опасные: спрашивать", foreground=FG_DIM)
        else:
            self.danger_lbl.configure(text="⚠ опасные: БЕЗ ПОДТВЕРЖДЕНИЯ", foreground=FAIL_CLR)

    def toggle_key(self):
        self.key_shown = not self.key_shown
        self.e_key.configure(show="" if self.key_shown else "•")

    def pick_model(self):
        host = (self.e_host.get() or "").lower()
        choices = list(DEFAULT_MODEL_CHOICES)
        if "11434" in host:
            try:
                data = ollama_get(ollama_base(self.e_host.get()), "/api/tags")
                choices += [m["name"] for m in data.get("models", []) if m.get("name")]
            except Exception:                                   # noqa: BLE001
                pass
        ModelPicker(self.root, choices, self.e_model.get(),
                    lambda v: (self.e_model.delete(0, "end"), self.e_model.insert(0, v),
                               self._setting("model", v)))

    def set_ollama(self, host, model):
        h = ollama_base(host) + "/v1"
        self.e_host.delete(0, "end")
        self.e_host.insert(0, h)
        self.e_model.delete(0, "end")
        self.e_model.insert(0, model)
        if not self.e_key.get().strip():
            self.e_key.delete(0, "end")
            self.e_key.insert(0, "ollama")
            self.settings["api_key"] = "ollama"
        self.settings["api_host"] = h
        self.settings["model"] = model
        self._client = None
        self._save()
        self._sys(f"🦙 подключено: {model} @ {h}")

    def open_ollama(self):
        OllamaDialog(self)

    def clear_chat(self):
        self.chat.configure(state="normal")
        self.chat.delete("1.0", "end")
        self.chat.configure(state="disabled")

    def _copy_sel(self):
        try:
            text = self.chat.get("sel.first", "sel.last")
        except tk.TclError:
            return
        try:
            clip_set(text)
            self._status("скопировано")
        except Exception as e:                                  # noqa: BLE001
            self._status(f"копирование: {e}", FAIL_CLR)

    def _show_plan(self, on=True):
        self.plan_on = on
        if on:
            self.plan_wrap.grid()
        else:
            self.plan_wrap.grid_remove()

    def toggle_plan(self):
        self._show_plan(not self.plan_on)
        self._render_plan()

    def _render_plan(self):
        self.plan.configure(state="normal")
        self.plan.delete("1.0", "end")
        if not self.plan_steps:
            self.plan.insert("end", "🧠 план пуст. Напиши в поле: /plan твоя цель\n", "dim")
        else:
            icon = {"wait": "⬜", "run": "▶️", "done": "✅", "fail": "❌"}
            for i, s in enumerate(self.plan_steps):
                self.plan.insert("end",
                                 f"{icon.get(self.plan_states[i], '⬜')} {i + 1}. {s}\n", "plan")
        self.plan.configure(state="disabled")

    def edit_prompt(self):
        PromptDialog(self.root, self.settings["system_prompt"],
                     lambda v: self._setting("system_prompt", v))

    def show_tools(self):
        ToolsDialog(self.root)

    def export_md(self):
        p = filedialog.asksaveasfilename(
            parent=self.root, defaultextension=".md",
            filetypes=[("Markdown", "*.md"), ("Text", "*.txt")],
            initialfile=f"pc_agent_{datetime.now():%Y%m%d_%H%M}.md")
        if not p:
            return
        s = self._sess()
        lines = [f"# {s['title']}", "", f"- дата: {s['created']}",
                 f"- модель: {self.settings['model']}", ""]
        for m in s["messages"]:
            role, c = m.get("role"), m.get("content")
            if isinstance(c, list):
                c = " ".join(x.get("text", "") for x in c if isinstance(x, dict))
            if role == "user" and c:
                lines += ["## 👤 пользователь", "", str(c).strip(), ""]
            elif role == "assistant":
                for tc in m.get("tool_calls") or []:
                    fn = tc.get("function", {})
                    lines += [f"🔧 `{fn.get('name')}` `{str(fn.get('arguments'))[:300]}`", ""]
                if c:
                    lines += ["## 🤖 агент", "", str(c).strip(), ""]
            elif role == "tool":
                lines += ["```", _limit(str(c), 1500), "```", ""]
        try:
            Path(p).write_text("\n".join(lines), encoding="utf-8")
            self._sys(f"⬇ сохранено: {p}")
        except OSError as e:
            self._sys(f"не сохранилось: {e}")

    def attach_image(self):
        p = filedialog.askopenfilename(
            parent=self.root, title="картинка для модели",
            filetypes=[("Images", "*.png *.jpg *.jpeg *.gif *.webp"), ("All", "*.*")])
        if not p:
            return
        try:
            b = base64.b64encode(Path(p).read_bytes()).decode()
        except OSError as e:
            self._sys(f"не удалось прочитать: {e}")
            return
        mime = "image/jpeg" if p.lower().endswith((".jpg", ".jpeg")) else "image/png"
        self.pending_images.append((Path(p).name, f"data:{mime};base64,{b}"))
        self._upd_attach()
        self.attach_lbl.bind("<Button-1>", lambda e: self._pop_image())

    def _upd_attach(self):
        self.attach_lbl.configure(
            text=("🖼 " + " · ".join(n for n, _ in self.pending_images) + "   (клик = убрать)")
            if self.pending_images else "")

    def _pop_image(self):
        if self.pending_images:
            self.pending_images.pop(0)
        self._upd_attach()

    def quick_shot(self):
        self._queue_task(("chat", "Сделай скриншот экрана и опиши, что на нём происходит."))

    def quick_sysinfo(self):
        self._queue_task(("chat", "Кратко: система, диск, RAM, время (инструментами)."))

    def rename_session(self):
        s = self._sess()
        v = simple_prompt(self.root, "Новое название", s["title"])
        if v:
            s["title"] = v
            self._refresh_sessions()
            self._save()

    def delete_session(self):
        s = self._sess()
        if not messagebox.askyesno("Удалить сессию?",
                                   f"«{s['title']}» и {len(s['messages'])} сообщений?\n"
                                   f"Отменить нельзя.", parent=self.root):
            return
        self.sessions = [x for x in self.sessions if x["id"] != s["id"]]
        self.active = self.sessions[0]["id"] if self.sessions else None
        self._new_session(silent=True)
        self._refresh_sessions()
        self._render_session()
        self._save()

    def _on_sess_pick(self, _e):
        i = self.sess_list.curselection()
        if not i:
            return
        idx = self.sess_map.get(i[0])
        if idx is not None and idx < len(self.sessions):
            self.active = self.sessions[idx]["id"]
            self._render_session()
            self._save()

    def _refresh_sessions(self):
        self.sess_list.delete(0, "end")
        self.sess_map = {}
        order = sorted(range(len(self.sessions)),
                       key=lambda i: self.sessions[i].get("created") or "", reverse=True)
        for row, idx in enumerate(order):
            s = self.sessions[idx]
            n = sum(1 for m in s["messages"]
                    if m.get("role") in ("user", "assistant") and m.get("content"))
            self.sess_list.insert("end", f"{'▶ ' if s['id'] == self.active else '  '}"
                                         f"{_limit(s['title'], 40)}  [{n}]")
            self.sess_map[row] = idx
        for row, idx in self.sess_map.items():
            if self.sessions[idx]["id"] == self.active:
                self.sess_list.selection_clear(0, "end")
                self.sess_list.selection_set(row)
                self.sess_list.see(row)
                break

    def _render_session(self):
        self.clear_chat()
        self.chat.configure(state="normal")
        for m in self._sess()["messages"]:
            role, c = m.get("role"), m.get("content")
            if isinstance(c, list):
                c = " ".join(x.get("text", "") for x in c if isinstance(x, dict))
            c = str(c or "").strip()
            if role == "user" and c:
                self.chat.insert("end", f"\n👤 Ты\n{c}\n", ("user", "box"))
            elif role == "assistant":
                for tc in m.get("tool_calls") or []:
                    fn = tc.get("function", {})
                    self.chat.insert("end", f"   🔧 {fn.get('name')} "
                                            f"{_limit(str(fn.get('arguments')), 160)}\n", "tool")
                if c:
                    self.chat.insert("end", f"\n🤖 Агент\n{c}\n\n", ("ai", "box"))
            elif role == "tool" and c:
                self.chat.insert("end", f"   ↳ {_limit(c, 400)}\n\n", "dim")
        self.chat.configure(state="disabled")
        self.chat.see("end")

    # ── очередь в GUI (все Tk-вызовы только отсюда) ──

    def _put(self, kind, *a):
        self.q.put((kind, a))

    def _sys(self, text):
        self._put("line", "sys", f"\nⓘ {text}\n")

    def _status(self, text, color=FG_DIM):
        self._put("status", text, color)

    def _poll(self):
        try:
            while True:
                kind, args = self.q.get_nowait()
                if kind == "line":
                    self.chat.configure(state="normal")
                    self.chat.insert("end", args[1], args[0])
                    self.chat.configure(state="disabled")
                    self.chat.see("end")
                elif kind == "status":
                    self.status.configure(text=args[0],
                                          foreground=args[1] if len(args) > 1 else FG_DIM)
                elif kind == "refresh":
                    self._refresh_sessions()
                elif kind == "render":
                    self._render_session()
                elif kind == "plan":
                    self._render_plan()
                elif kind == "plan_show":
                    self._show_plan(bool(args[0]))
                elif kind == "busy":
                    self._set_busy(bool(args[0]))
                elif kind == "confirm":
                    box, title, body = args
                    box.put(self._confirm_now(title, body))
                elif kind == "danger":
                    self.allow_all_dangerous = bool(args[0])
                    self._set_danger_label()
                elif kind == "attach_clear":
                    self.pending_images = []
                    self._upd_attach()
        except queue.Empty:
            pass
        self.root.after(70, self._poll)

    def _set_busy(self, busy: bool):
        if busy:
            self.send_btn.configure(state="disabled", background=BG_HOVER, foreground=FG_DIM)
            self.stop_btn.configure(state="normal")
        else:
            self.send_btn.configure(state="normal", background=ACCENT, foreground=DARK_TXT)
            self.stop_btn.configure(state="disabled")

    # ── запуск задач ──

    def _on_enter(self, _e):
        if self.inp.tag_ranges("sel"):
            return None
        self.send()
        return "break"

    def send(self):
        text = self.inp.get("1.0", "end").strip()
        if not text and not self.pending_images:
            return
        self.inp.delete("1.0", "end")
        if text.startswith("/plan"):
            self._queue_task(("plan", text[5:].strip() or "цель не указана"))
            return
        if text == "/stop":
            self.stop()
            return
        if text in ("/clear", "/new"):
            self._sess()["messages"] = []
            self.clear_chat()
            self._render_plan()
            self._save()
            return
        self._queue_task(("chat", text))

    def _queue_task(self, task):
        if self._running:
            self._sys("агент занят — дождись или нажми 🛑")
            return
        self.stop_event.clear()
        self.tasks.put(task)

    def stop(self):
        self.stop_event.set()
        self._status("🛑 остановка…", FAIL_CLR)

    def _loop(self):
        while True:
            kind, payload = self.tasks.get()
            self._running = True
            self._put("busy", True)
            self._status("○ работаю…", ACCENT)
            try:
                if kind == "chat":
                    self._agent_turn(payload, max_steps=int(self.settings["max_steps"]))
                else:
                    self._planner(payload)
            except Exception as e:                              # noqa: BLE001
                import traceback
                self._put("line", "fail", f"\n✗ {type(e).__name__}: {e}\n")
                self._put("line", "dim", _limit(traceback.format_exc(), 1500))
            self._running = False
            self._put("busy", False)
            self._status("○ готово", FG_DIM)

    def _sleep(self, seconds: float):
        end = time.time() + float(seconds)
        while time.time() < end:
            if self.stop_event.is_set():
                return
            time.sleep(0.05)

    def _confirm(self, title, body) -> bool:
        if self.allow_all_dangerous or not self.settings.get("ask_dangerous"):
            return True
        box = queue.Queue()
        self._put("confirm", box, title, body)
        try:
            return bool(box.get(timeout=1800))
        except queue.Empty:
            return False

    def _confirm_now(self, title, body) -> bool:
        """Главный поток. Да = выполнить, Нет = пропустить, Отмена = остановить агента."""
        msg = (f"{body}\n\n"
               f"«Да» — выполнить один раз\n"
               f"«Нет» — отменить действие\n"
               f"«Отмена» — остановить агента")
        res = messagebox.askyesnocancel(title, msg, parent=self.root, icon="warning")
        if res is None:
            self.stop_event.set()
            self._status("🛑 остановлено", FAIL_CLR)
            return False
        return bool(res)

    # ── ядро агента ──

    def _get_client(self):
        if OpenAI is None:
            raise RuntimeError("модуль openai не установлен: pip install openai")
        host = (self.settings.get("api_host") or "").strip()
        key = (self.settings.get("api_key") or "").strip()
        base = None
        if host:
            base = host if host.rstrip("/").endswith("/v1") else host.rstrip("/") + "/v1"
            if not base.startswith("http"):
                base = "http://" + base
            if not key and ("localhost" in base or "127.0.0.1" in base):
                key = "ollama"
        if not key:
            raise RuntimeError("пустой API-ключ. Для Ollama/LM Studio нажми 🦙 — ключ "
                               "подставится сам; для OpenAI впиши sk-…")
        sig = (base, key)
        if self._client is None or self._client_sig != sig:
            self._client = OpenAI(api_key=key, base_url=base, timeout=180, max_retries=0)
            self._client_sig = sig
        return self._client

    def _window(self) -> list[dict]:
        msgs = [{"role": "system",
                 "content": (self.settings.get("system_prompt") or SYSTEM_PROMPT).strip()}]
        limit = max(6, int(self.settings.get("ctx") or 40))
        tail = [m for m in self._sess()["messages"]][-limit:]
        while tail and tail[0].get("role") == "tool":
            tail.pop(0)
        return msgs + tail

    def _persist(self, msg):
        self._sess()["messages"].append(msg)
        self._save()
        self._put("refresh", None)

    def _api(self, client, model, messages):
        kw = dict(model=model, messages=messages,
                  temperature=float(self.settings.get("temperature") or 0.3))
        if self.settings.get("use_tools"):
            kw["tools"] = TOOLS
            kw["tool_choice"] = "auto"
        last = None
        for attempt in range(4):
            if self.stop_event.is_set():
                raise RuntimeError("остановлено пользователем")
            try:
                return client.chat.completions.create(**kw)
            except Exception as e:                              # noqa: BLE001
                last = e
                t = str(e).lower()
                tools_err = ("tool" in t or "function" in t) and any(
                    k in t for k in ("support", "invalid", "unknown", "unrecognized",
                                     "not allowed", "required", "400"))
                if tools_err and "tools" in kw:
                    kw.pop("tools", None)
                    kw.pop("tool_choice", None)
                    self._sys("этот хост не умеет tools — продолжаю без них")
                    continue
                if any(k in t for k in ("429", "rate limit", "overloaded", "timeout",
                                        "temporarily", "502", "503", "524", "connection")):
                    self._status(f"⏳ ретрай {attempt + 1}/3 …", TOOL_CLR)
                    self._sleep(2.0 * (attempt + 1))
                    continue
                raise
        raise last if last else RuntimeError("API error")

    def _agent_turn(self, user_text=None, max_steps=25) -> bool:
        model = (self.settings.get("model") or "").strip()
        if not model:
            self._put("line", "fail", "\n✗ не указана модель\n")
            return False
        self._put("line", "user", f"\n👤 Ты\n{(user_text or '').strip()}\n")
        if user_text:
            self._persist({"role": "user", "content": user_text})
        window = self._window()
        if self.pending_images:
            content = [{"type": "text", "text": (user_text or "смотри картинку")}]
            content += [{"type": "image_url", "image_url": {"url": u}}
                        for _, u in self.pending_images]
            window[-1] = {"role": "user", "content": content}
            self._put("attach_clear", None)

        client = self._get_client()
        for step in range(int(max_steps or 1)):
            if self.stop_event.is_set():
                self._put("line", "fail", "\n🛑 остановлено пользователем\n")
                return False
            self._status(f"🧠 думаю… шаг {step + 1}/{max_steps}", ACCENT)
            try:
                resp = self._api(client, model, window)
            except Exception as e:                              # noqa: BLE001
                self._put("line", "fail",
                          f"\n✗ API: {type(e).__name__}: {_limit(str(e), 700)}\n")
                return False
            msg = resp.choices[0].message
            text = (msg.content or "").strip()
            calls = getattr(msg, "tool_calls", None) or []

            if not calls:
                if text:
                    self._put("line", "ai", f"\n🤖 Агент\n{text}\n\n")
                else:
                    self._put("line", "dim", "   (пустой ответ)\n")
                self._persist({"role": "assistant", "content": msg.content or ""})
                return True

            asst = {"role": "assistant", "content": msg.content or "", "tool_calls": []}
            for tc in calls:
                asst["tool_calls"].append({"id": tc.id, "type": "function", "function": {
                    "name": tc.function.name, "arguments": tc.function.arguments}})
            if text:
                self._put("line", "ai", f"\n🤖 Агент\n{text}\n\n")
            self._persist(asst)
            window.append(asst)

            for tc in asst["tool_calls"]:
                name = tc["function"]["name"]
                raw = tc["function"]["arguments"] or "{}"
                try:
                    args = json.loads(raw) if isinstance(raw, str) else dict(raw)
                except (json.JSONDecodeError, TypeError, ValueError):
                    args = {}
                if not isinstance(args, dict):
                    args = {}
                self._put("line", "tool", f"   🔧 {name} {_limit(raw, 300)}\n")
                self._status(f"🔧 {name}", TOOL_CLR)

                if name in DANGEROUS and not self._confirm(
                        "⚠ Опасное действие", f"{name}\n{_limit(raw, 900)}"):
                    body = json.dumps({"cancelled": True,
                                       "reason": "пользователь отклонил действие"},
                                      ensure_ascii=False)
                    self._persist({"role": "tool", "tool_call_id": tc["id"], "content": body})
                    window.append({"role": "tool", "tool_call_id": tc["id"], "content": body})
                    if self.stop_event.is_set():
                        self._put("line", "fail", "\n🛑 остановлено пользователем\n")
                        return False
                    continue

                t0 = time.time()
                try:
                    fn = TOOL_IMPL.get(name)
                    out = fn(args) if fn else {"error": f"нет инструмента {name}"}
                except PermissionError as e:
                    out = {"error": str(e)}
                except Exception as e:                          # noqa: BLE001
                    out = {"error": f"{type(e).__name__}: {e}"}
                img = out.pop("__image_b64__", None) if isinstance(out, dict) else None
                body = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False,
                                                                   default=str)
                body = _limit(body, 5500)
                self._put("line", "dim", f"   ↳ {_limit(body.replace(chr(10), ' ⏎ '), 500)}"
                                         f"   [{time.time() - t0:.1f}с]\n\n")
                self._persist({"role": "tool", "tool_call_id": tc["id"], "content": body})
                window.append({"role": "tool", "tool_call_id": tc["id"], "content": body})
                if img and self.settings.get("send_images"):
                    window.append({"role": "user", "content": [
                        {"type": "text", "text": "Свежий скриншот — учти его."},
                        {"type": "image_url",
                         "image_url": {"url": f"data:image/jpeg;base64,{img}"}}]})

            note = {"role": "user", "content": "[система] инструменты выполнены, продолжай."}
            self._persist(note)
            window.append(note)
        self._put("line", "fail", f"\n⏹ достигнут лимит шагов ({max_steps})\n")
        return False

    def _planner(self, goal: str):
        self._put("line", "sys", f"\n🧠 ПЛАНИРОВЩИК · цель: {goal}\n")
        self._status("🧠 строю план…", SYS_CLR)
        try:
            resp = self._get_client().chat.completions.create(
                model=(self.settings.get("model") or "").strip(),
                messages=[{"role": "system", "content": PLANNER_PROMPT},
                          {"role": "user", "content": goal}],
                temperature=0.2)
            raw = (resp.choices[0].message.content or "").strip()
        except Exception as e:                                  # noqa: BLE001
            self._put("line", "fail", f"\n✗ планировщик: {e}\n")
            return
        steps = self._parse_steps(raw)
        if not steps:
            self._put("line", "fail", f"\n✗ модель не вернула шаги. Ответ:\n{_limit(raw, 500)}\n")
            return
        self.plan_steps = steps
        self.plan_states = ["wait"] * len(steps)
        self._put("plan_show", True)
        self._put("plan", None)

        for i, s in enumerate(steps):
            if self.stop_event.is_set():
                self.plan_states[i:] = ["fail"] * (len(steps) - i)
                self._put("plan", None)
                break
            self.plan_states[i] = "run"
            self._put("plan", None)
            ok = self._agent_turn(f"[шаг {i + 1}/{len(steps)}] {s}\n(общая цель: {goal})",
                                  max_steps=max(3, int(self.settings["max_steps"]) // 2))
            self.plan_states[i] = "done" if ok else "fail"
            self._put("plan", None)
            if not ok and self.stop_event.is_set():
                break
        done = sum(1 for x in self.plan_states if x == "done")
        self._put("line", "sys", f"\n🏁 план завершён: {done}/{len(self.plan_steps)} успешно\n")

    @staticmethod
    def _parse_steps(raw: str) -> list[str]:
        raw = re.sub(r"```[a-z]*", "", raw).strip()
        m = re.search(r"\[.*\]", raw, flags=re.S)
        if m:
            try:
                arr = json.loads(m.group(0))
                out = [str(x.get("step") or x.get("title") or x) if isinstance(x, dict)
                       else str(x) for x in arr]
                return [x.strip() for x in out if x.strip()][:12]
            except (json.JSONDecodeError, AttributeError):
                pass
        lines = [re.sub(r"^\s*\d+[).\-]\s*", "", l).strip().strip('"').strip(",")
                 for l in raw.splitlines()]
        return [l for l in lines if l][:12]

    def _on_close(self):
        self.stop_event.set()
        self._save()
        self.root.destroy()


# ─────────────────────────────────────────────────────────────────────────────
# 9. SELFTEST / MAIN
# ─────────────────────────────────────────────────────────────────────────────

def _hi_dpi():
    if not IS_WIN:
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:                                           # noqa: BLE001
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:                                       # noqa: BLE001
            pass


def _selftest(root: tk.Tk) -> int:
    global _MASTER
    _MASTER = root
    try:
        patch = root.tk.call("info", "patchlevel")
    except tk.TclError:
        patch = "?"
    print(f"python {platform.python_version()} · tkinter {tk.TkVersion} · tk {patch} "
          f"({platform.machine()})")
    bad = tools_sanity()
    print(f"[tools] {len(TOOLS)} объявлено · "
          + ("все связаны с реализацией" if not bad else f"НЕСОВПАДЕНИЯ: {bad}"))
    for cls in (tk.Frame, tk.Label, tk.Button, tk.Entry, tk.Text, tk.Listbox,
                tk.Scrollbar, tk.Checkbutton, tk.Radiobutton, tk.Scale):
        try:
            cls(root).destroy()
        except Exception as e:                                  # noqa: BLE001
            print(f"[fail] {cls.__name__}: {e}")
    for cls in (tk.Frame, tk.Label, tk.Button, tk.Entry, tk.Text, tk.Listbox,
                tk.Scrollbar, tk.Checkbutton):
        mk(cls, root)
    for w, opts in sorted(DROPPED.items()):
        print(f"[tk] {w}: unsupported -> {', '.join(sorted(opts))}")
    if not DROPPED:
        print("[tk] все переданные опции поддержаны ✔")
    print(f"[dpapi] {IS_WIN and 'да' or 'нет'} · "
          f"pyautogui {'ok' if pyautogui else 'НЕТ: ' + _PG_ERROR} · "
          f"pyperclip {'ok' if pyperclip else 'нет'}")
    return 0 if not bad else 1


def main():
    _hi_dpi()
    if OpenAI is None:
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror("PC Agent",
                             "Не найден модуль openai.\n\n"
                             "pip install openai pyautogui pillow pyperclip cryptography")
        r.destroy()
        return
    root = tk.Tk()
    root.configure(background=BG)
    if "--check" in sys.argv:
        code = _selftest(root)
        root.destroy()
        sys.exit(code)
    AgentApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
