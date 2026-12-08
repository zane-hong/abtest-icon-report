"""集中配置：默认值 + abtests/.env 覆盖。

.env 由本模块读写（简单 KEY="VALUE" 格式），文件权限强制 600。
API Key、登录密码只存在 .env，不写进代码/日志，不返回前端。
"""
from __future__ import annotations

import os
import re
import secrets
import threading
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = Path(os.environ.get("ABTEST_ENV_FILE", BASE_DIR / ".env"))

DEFAULTS: dict[str, str] = {
    "HOST": "127.0.0.1",
    "PORT": "8765",
    "OUTPUT_DIR": str(BASE_DIR / "output"),
    "TEMPLATE_PATH": str(BASE_DIR / "templates" / "template.docx"),
    "ICON_WIDTH_CM": "2.2",
    "SCREENSHOT_WIDTH_CM": "12",
    "MAX_UPLOAD_MB": "20",
    "RECOGNIZE_MODE": "local_then_ai",  # local / ai / local_then_ai
    "AI_TIMEOUT_SECONDS": "60",
    "AI_ACTIVE": "",                    # 当前使用的 AI 配置编号（如 1）
    "AI_PROFILE_IDS": "",               # 逗号分隔的配置编号
    "APP_PASSWORD": "",                 # 登录密码，留空=不启用登录（仅本机调试）
    "SESSION_SECRET": "",
}

RECOGNIZE_MODES = ("local", "ai", "local_then_ai")

_lock = threading.RLock()
_line_re = re.compile(r'^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$')


def _unquote(v: str) -> str:
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        inner = v[1:-1]
        if v[0] == '"':
            inner = inner.replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\")
        return inner
    return v


def _quote(v: str) -> str:
    return '"' + v.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def read_env() -> dict[str, str]:
    data: dict[str, str] = {}
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            m = _line_re.match(line)
            if m:
                data[m.group(1)] = _unquote(m.group(2))
    return data


def write_env(updates: dict[str, str | None]) -> None:
    """更新 .env：值为 None 表示删除该键。保留注释与顺序。"""
    with _lock:
        lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
        pending = dict(updates)
        out: list[str] = []
        for line in lines:
            m = _line_re.match(line)
            if m and not line.lstrip().startswith("#") and m.group(1) in pending:
                val = pending.pop(m.group(1))
                if val is not None:
                    out.append(f"{m.group(1)}={_quote(val)}")
                continue
            out.append(line)
        for k, v in pending.items():
            if v is not None:
                out.append(f"{k}={_quote(v)}")
        ENV_PATH.write_text("\n".join(out) + "\n", encoding="utf-8")
        os.chmod(ENV_PATH, 0o600)


def get(key: str) -> str:
    """优先级：进程环境变量 > .env > 默认值"""
    if key in os.environ:
        return os.environ[key]
    return read_env().get(key, DEFAULTS.get(key, ""))


def get_float(key: str) -> float:
    try:
        return float(get(key))
    except ValueError:
        return float(DEFAULTS[key])


def output_dir() -> Path:
    return Path(get("OUTPUT_DIR")).expanduser()


def template_path() -> Path:
    return Path(get("TEMPLATE_PATH")).expanduser()


def recognize_mode() -> str:
    m = get("RECOGNIZE_MODE")
    return m if m in RECOGNIZE_MODES else "local_then_ai"


def session_secret() -> str:
    s = get("SESSION_SECRET")
    if not s:
        s = secrets.token_hex(32)
        write_env({"SESSION_SECRET": s})
    return s


# ---------------- AI 配置（可多套） ----------------

def ai_profiles(include_key: bool = False) -> list[dict]:
    env = read_env()
    ids = [i for i in env.get("AI_PROFILE_IDS", "").split(",") if i.strip()]
    res = []
    for pid in ids:
        key = env.get(f"AI_{pid}_API_KEY", "")
        p = {
            "id": pid,
            "name": env.get(f"AI_{pid}_NAME", f"配置{pid}"),
            "base_url": env.get(f"AI_{pid}_BASE_URL", ""),
            "model": env.get(f"AI_{pid}_MODEL", ""),
            "key_mask": ("••••" + key[-4:]) if key else "",
        }
        if include_key:
            p["api_key"] = key
        res.append(p)
    return res


def active_ai_profile() -> dict | None:
    """当前使用的 AI 配置（含 api_key），未配置完整返回 None"""
    active = get("AI_ACTIVE")
    for p in ai_profiles(include_key=True):
        if p["id"] == active and p["base_url"] and p["model"] and p["api_key"]:
            return p
    return None


def save_ai_profile(pid: str | None, name: str, base_url: str, model: str, api_key: str | None) -> str:
    """新增/修改一套配置；api_key 为空表示不修改。返回配置编号。"""
    with _lock:
        env = read_env()
        ids = [i for i in env.get("AI_PROFILE_IDS", "").split(",") if i.strip()]
        if not pid:
            pid = str(max([int(i) for i in ids if i.isdigit()] + [0]) + 1)
        if pid not in ids:
            ids.append(pid)
        upd: dict[str, str | None] = {
            "AI_PROFILE_IDS": ",".join(ids),
            f"AI_{pid}_NAME": name or f"配置{pid}",
            f"AI_{pid}_BASE_URL": base_url.strip(),
            f"AI_{pid}_MODEL": model.strip(),
        }
        if api_key:
            upd[f"AI_{pid}_API_KEY"] = api_key.strip()
        if not env.get("AI_ACTIVE"):
            upd["AI_ACTIVE"] = pid
        write_env(upd)
        return pid


def delete_ai_profile(pid: str) -> None:
    with _lock:
        env = read_env()
        ids = [i for i in env.get("AI_PROFILE_IDS", "").split(",") if i.strip() and i != pid]
        upd: dict[str, str | None] = {
            "AI_PROFILE_IDS": ",".join(ids),
            f"AI_{pid}_NAME": None, f"AI_{pid}_BASE_URL": None,
            f"AI_{pid}_MODEL": None, f"AI_{pid}_API_KEY": None,
        }
        if env.get("AI_ACTIVE") == pid:
            upd["AI_ACTIVE"] = ids[0] if ids else ""
        write_env(upd)
