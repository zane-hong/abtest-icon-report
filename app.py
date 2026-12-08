"""AB 测试 icon 报告生成器 · Web 服务（FastAPI）。

启动：.venv/bin/python app.py   （默认 http://127.0.0.1:8765，只监听本机）
"""
from __future__ import annotations

import hashlib
import hmac
import io
import os
import shutil
import tempfile
import threading
import time
import uuid
import zipfile
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel

import config
import recognizers
from core import report
from core.scoring import compute

BASE_DIR = config.BASE_DIR
STATIC_DIR = BASE_DIR / "static"
SAMPLE_SHOT = BASE_DIR / "sample" / "sample_screenshot.png"
UPLOAD_ROOT = Path(tempfile.gettempdir()) / "abtest_uploads"
UPLOAD_TTL = 2 * 3600
ALLOWED_FORMATS = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}
COOKIE = "abtest_session"
SESSION_DAYS = 30
_gen_lock = threading.Lock()


# ------------------------------------------------------------------ 临时上传

def cleanup_uploads(all_: bool = False) -> None:
    if not UPLOAD_ROOT.exists():
        return
    now = time.time()
    for d in UPLOAD_ROOT.iterdir():
        try:
            if all_ or now - d.stat().st_mtime > UPLOAD_TTL:
                shutil.rmtree(d, ignore_errors=True)
        except FileNotFoundError:
            pass


def upload_path(token: str) -> Path:
    if not token or not all(c in "0123456789abcdef" for c in token):
        raise HTTPException(400, "无效的上传标识")
    d = UPLOAD_ROOT / token
    files = list(d.glob("upload.*")) if d.exists() else []
    if not files:
        raise HTTPException(410, "截图已过期，请重新上传识别")
    return files[0]


@asynccontextmanager
async def lifespan(_app: FastAPI):
    cleanup_uploads(all_=True)
    if not config.get("APP_PASSWORD"):
        print("[警告] 未设置 APP_PASSWORD，登录保护未启用（仅适合本机调试）")
    yield
    cleanup_uploads(all_=True)


app = FastAPI(title="AB 测试 icon 报告生成器", lifespan=lifespan)


# ------------------------------------------------------------------ 登录保护

def _sign(exp: int) -> str:
    return hmac.new(config.session_secret().encode(), str(exp).encode(), hashlib.sha256).hexdigest()


def _valid_session(value: str | None) -> bool:
    if not value or "." not in value:
        return False
    exp_s, sig = value.split(".", 1)
    try:
        exp = int(exp_s)
    except ValueError:
        return False
    return exp > time.time() and hmac.compare_digest(sig, _sign(exp))


def auth_enabled() -> bool:
    return bool(config.get("APP_PASSWORD"))


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    path = request.url.path
    if auth_enabled() and not path.startswith(("/login", "/static/")) and path not in ("/healthz", "/favicon.ico"):
        if not _valid_session(request.cookies.get(COOKIE)):
            if path.startswith("/api/"):
                return JSONResponse({"detail": "未登录"}, status_code=401)
            return RedirectResponse("/login", status_code=303)
    return await call_next(request)


@app.get("/login", response_class=HTMLResponse)
def login_page():
    return (STATIC_DIR / "login.html").read_text(encoding="utf-8")


@app.post("/login")
def login(request: Request, password: str = Form(...)):
    expected = config.get("APP_PASSWORD")
    if not expected or not hmac.compare_digest(password.encode(), expected.encode()):
        time.sleep(1)
        return RedirectResponse("/login?error=1", status_code=303)
    exp = int(time.time()) + SESSION_DAYS * 86400
    resp = RedirectResponse("/", status_code=303)
    https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    resp.set_cookie(COOKIE, f"{exp}.{_sign(exp)}", max_age=SESSION_DAYS * 86400,
                    httponly=True, samesite="lax", secure=https)
    return resp


@app.post("/logout")
def logout():
    resp = RedirectResponse("/login" if auth_enabled() else "/", status_code=303)
    resp.delete_cookie(COOKIE)
    return resp


@app.get("/healthz")
def healthz():
    return {"ok": True}


# ------------------------------------------------------------------ 页面

@app.get("/", response_class=HTMLResponse)
def index():
    return (STATIC_DIR / "index.html").read_text(encoding="utf-8")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# ------------------------------------------------------------------ 识别

def _recognize_response(token: str, img_path: Path, mode: str) -> dict:
    with Image.open(img_path) as im:
        rec = recognizers.recognize(im, mode=mode, ai_profile=config.active_ai_profile(),
                                    ai_timeout=config.get_float("AI_TIMEOUT_SECONDS"))
    data = rec.to_dict()
    complete = [r for r in rec.rows if r.get("left") is not None and r.get("right") is not None]
    calc = compute(complete) if complete and len(complete) == len(rec.rows) else None
    if calc:
        calc.pop("_xs_decimal", None)
    data.update({"token": token, "calc": calc, "mode": mode,
                 "ai_available": config.active_ai_profile() is not None})
    return data


@app.post("/api/recognize")
async def api_recognize(file: UploadFile = File(...), mode: str | None = Form(None)):
    cleanup_uploads()
    max_bytes = int(config.get_float("MAX_UPLOAD_MB") * 1024 * 1024)
    raw = await file.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise HTTPException(413, f"文件超过 {config.get('MAX_UPLOAD_MB')} MB")
    try:
        with Image.open(io.BytesIO(raw)) as im:
            fmt = im.format
            im.verify()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "无法识别的图片文件")
    if fmt not in ALLOWED_FORMATS:
        raise HTTPException(400, "只支持 png / jpg / webp")
    token = uuid.uuid4().hex
    d = UPLOAD_ROOT / token
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"upload.{ALLOWED_FORMATS[fmt]}"
    p.write_bytes(raw)
    mode = mode if mode in config.RECOGNIZE_MODES else config.recognize_mode()
    return _recognize_response(token, p, mode)


class TokenReq(BaseModel):
    token: str


@app.post("/api/recognize_ai")
def api_recognize_ai(req: TokenReq):
    if not config.active_ai_profile():
        raise HTTPException(400, "未配置可用的 AI 接口，请先到设置页填写")
    return _recognize_response(req.token, upload_path(req.token), "ai")


@app.get("/api/upload/{token}")
def api_upload_image(token: str):
    return FileResponse(upload_path(token))


class CalcReq(BaseModel):
    rows: list[dict]


@app.post("/api/calc")
def api_calc(req: CalcReq):
    try:
        calc = compute(req.rows)
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "L / R 不是合法数字")
    calc.pop("_xs_decimal", None)
    return calc


# ------------------------------------------------------------------ 生成

class GenerateReq(BaseModel):
    token: str
    game: str
    date: str
    boxes: list[list[float]]
    rows: list[dict]
    method: str = "local"


class BatchGenerateReq(BaseModel):
    items: list[GenerateReq]


def _generate_one(req: GenerateReq) -> dict:
    img = upload_path(req.token)
    try:
        d = date.fromisoformat(req.date)
    except ValueError:
        raise HTTPException(400, f"「{req.game or '未命名'}」日期格式应为 YYYY-MM-DD")
    boxes = sorted(req.boxes, key=lambda b: b[1])
    for b in boxes:
        if len(b) != 4 or b[2] <= 1 or b[3] <= 1:
            raise HTTPException(400, f"「{req.game or '未命名'}」icon 框无效")
    rows = []
    for i, r in enumerate(req.rows):
        try:
            rows.append({"variant": f"O{i + 1}", "left": float(r["left"]), "right": float(r["right"])})
        except Exception:  # noqa: BLE001
            raise HTTPException(400, f"「{req.game or '未命名'}」O{i + 1} 行的 L / R 不是合法数字")
    method = req.method if req.method in ("local", "ai", "手动") else "手动"
    try:
        with _gen_lock:
            res = report.generate_report(
                img, req.game, d, boxes, rows, method,
                output_dir=config.output_dir(), template=config.template_path(),
                icon_width_cm=config.get_float("ICON_WIDTH_CM"),
                screenshot_width_cm=config.get_float("SCREENSHOT_WIDTH_CM"))
    except ValueError as e:
        raise HTTPException(400, f"「{req.game or '未命名'}」{e}")
    res["download_url"] = "/api/download?name=" + _q(res["filename"])
    return res


@app.post("/api/generate")
def api_generate(req: GenerateReq):
    return _generate_one(req)


@app.post("/api/generate_batch")
def api_generate_batch(req: BatchGenerateReq):
    if not req.items:
        raise HTTPException(400, "请至少添加一个要生成的游戏")
    cleanup_uploads()
    results = [_generate_one(item) for item in req.items]
    if len(results) == 1:
        r0 = results[0]
        return {
            "count": 1,
            "is_zip": False,
            "filename": r0["filename"],
            "download_url": r0["download_url"],
            "items": results,
        }
    first_date = req.items[0].date
    try:
        code = date.fromisoformat(first_date).strftime("%y%m%d")
    except ValueError:
        code = report.today().strftime("%y%m%d")
    zip_name = f"icon测试报告_{code}_{len(results)}份.zip"
    zip_token = uuid.uuid4().hex
    zdir = UPLOAD_ROOT / f"zip_{zip_token}"
    zdir.mkdir(parents=True, exist_ok=True)
    zpath = zdir / zip_name
    with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for r in results:
            zf.write(r["path"], arcname=r["filename"])
    return {
        "count": len(results),
        "is_zip": True,
        "filename": zip_name,
        "download_url": f"/api/download_zip/{zip_token}",
        "items": results,
    }


@app.get("/api/download_zip/{token}")
def api_download_zip(token: str):
    if not token or not all(c in "0123456789abcdef" for c in token):
        raise HTTPException(400, "无效的压缩包标识")
    zdir = UPLOAD_ROOT / f"zip_{token}"
    files = list(zdir.glob("*.zip")) if zdir.exists() else []
    if not files:
        raise HTTPException(410, "压缩包已过期，请重新生成或从历史记录单独下载")
    p = files[0]
    return FileResponse(p, filename=p.name, media_type="application/zip")


def _q(s: str) -> str:
    from urllib.parse import quote
    return quote(s)


@app.get("/api/download")
def api_download(name: str):
    out = config.output_dir().resolve()
    p = (out / name).resolve()
    if p.parent != out or p.suffix.lower() != ".docx" or not p.is_file():
        raise HTTPException(404, "文件不存在")
    return FileResponse(p, filename=p.name,
                        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@app.get("/api/history")
def api_history():
    return report.read_history(config.output_dir(), 20)


class DeleteHistoryReq(BaseModel):
    time: str
    filename: str
    delete_file: bool = True


@app.post("/api/history/delete")
def api_delete_history(req: DeleteHistoryReq):
    with _gen_lock:
        ok = report.delete_history(config.output_dir(), req.time, req.filename, delete_file=req.delete_file)
    if not ok:
        raise HTTPException(404, "未找到对应的历史记录")
    return {"ok": True}


@app.get("/api/meta")
def api_meta():
    return {"today": report.today().isoformat(), "output_dir": str(config.output_dir()),
            "mode": config.recognize_mode(), "ai_available": config.active_ai_profile() is not None,
            "auth": auth_enabled(), "max_upload_mb": config.get_float("MAX_UPLOAD_MB")}


# ------------------------------------------------------------------ 设置

@app.get("/api/settings")
def api_settings():
    return {
        "mode": config.recognize_mode(),
        "icon_width_cm": config.get("ICON_WIDTH_CM"),
        "screenshot_width_cm": config.get("SCREENSHOT_WIDTH_CM"),
        "max_upload_mb": config.get("MAX_UPLOAD_MB"),
        "ai_timeout_seconds": config.get("AI_TIMEOUT_SECONDS"),
        "profiles": config.ai_profiles(include_key=False),
        "active": config.get("AI_ACTIVE"),
        "output_dir": str(config.output_dir()),
    }


class SettingsReq(BaseModel):
    mode: str
    icon_width_cm: float
    screenshot_width_cm: float
    max_upload_mb: float
    ai_timeout_seconds: float = 60


@app.post("/api/settings")
def api_save_settings(req: SettingsReq):
    if req.mode not in config.RECOGNIZE_MODES:
        raise HTTPException(400, "识别模式无效")
    if not (0.5 <= req.icon_width_cm <= 10 and 2 <= req.screenshot_width_cm <= 16):
        raise HTTPException(400, "图片尺寸超出合理范围（icon 0.5–10 cm，截图 2–16 cm）")
    if not (1 <= req.max_upload_mb <= 100 and 5 <= req.ai_timeout_seconds <= 300):
        raise HTTPException(400, "上传上限或超时设置超出范围")
    config.write_env({
        "RECOGNIZE_MODE": req.mode,
        "ICON_WIDTH_CM": f"{req.icon_width_cm:g}",
        "SCREENSHOT_WIDTH_CM": f"{req.screenshot_width_cm:g}",
        "MAX_UPLOAD_MB": f"{req.max_upload_mb:g}",
        "AI_TIMEOUT_SECONDS": f"{req.ai_timeout_seconds:g}",
    })
    return api_settings()


class ProfileReq(BaseModel):
    id: str | None = None
    name: str = ""
    base_url: str
    model: str
    api_key: str | None = None   # 留空 = 不修改


@app.post("/api/ai/profile")
def api_save_profile(req: ProfileReq):
    if not req.base_url.strip().lower().startswith(("http://", "https://")):
        raise HTTPException(400, "接口地址需以 http:// 或 https:// 开头")
    if not req.model.strip():
        raise HTTPException(400, "模型名不能为空")
    pid = config.save_ai_profile(req.id, req.name, req.base_url, req.model, req.api_key)
    return {"id": pid, **api_settings()}


@app.delete("/api/ai/profile/{pid}")
def api_delete_profile(pid: str):
    config.delete_ai_profile(pid)
    return api_settings()


class ActiveReq(BaseModel):
    id: str


@app.post("/api/ai/active")
def api_set_active(req: ActiveReq):
    if req.id not in [p["id"] for p in config.ai_profiles()]:
        raise HTTPException(404, "配置不存在")
    config.write_env({"AI_ACTIVE": req.id})
    return api_settings()


@app.post("/api/ai/test")
def api_test_profile(req: ActiveReq):
    prof = next((p for p in config.ai_profiles(include_key=True) if p["id"] == req.id), None)
    if not prof:
        raise HTTPException(404, "配置不存在")
    if not prof["api_key"]:
        raise HTTPException(400, "该配置还没有填写 API Key")
    t0 = time.time()
    rec = recognizers.ai.recognize(SAMPLE_SHOT, prof, config.get_float("AI_TIMEOUT_SECONDS"))
    expect = [(-8.6, 0.9), (-5.8, 1.8)]
    got = [(r.get("left"), r.get("right")) for r in rec.rows]
    match = rec.ok and len(rec.icons) == 3 and got == expect
    return {"ok": rec.ok, "match_sample": match, "seconds": round(time.time() - t0, 1),
            "icons": rec.icons, "rows": rec.rows, "errors": rec.errors, "notes": rec.notes[:3]}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=config.get("HOST"), port=int(config.get("PORT")), log_level="info")
