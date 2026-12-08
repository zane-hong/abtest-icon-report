"""AI 视觉识别：OpenAI 兼容 Chat Completions 接口（ABTEST_SPEC 3.1）。

POST {base_url}/chat/completions，图片以 base64 image_url 传入，要求模型只返回固定 JSON。
任何网络错误、坏 JSON、字段缺失都不抛异常，而是返回带 errors 的 Recognition，交给上层兜底。
API Key 不写日志、不出现在返回结果里。
"""
from __future__ import annotations

import base64
import io
import json
import re

import httpx
from PIL import Image

from .base import ROLES, Recognition, validate

PROMPT = """你是一个精确的截图数据提取器。图片是 Google Play Console「商店listing实验（Store listing experiment）」结果页截图。
表格从上到下：第 1 行 Variants 为 "Current listing"（原始版本），下方 "App icon" 字样下有原始 icon；
第 2 行为 "O1"，下方有图标 1；可能还有第 3 行 "O2"，下方有图标 2。不会有 3 个及以上测试行。

请提取：
1. 每个 App icon（圆角方形彩色图标）在原图中的像素外接矩形 [x, y, w, h]（左上角为原点，坐标为原图像素）。
   role：Current listing 下的为 "original"，O1 下的为 "test1"，O2 下的为 "test2"。
2. O1（以及 O2，如有）行最右侧 Performance 列区间条左右两侧的两个百分数：left 为左边的数（下限），right 为右边的数（上限），
   只取数值，例如 "-8.6%" → -8.6，"+0.9%" → 0.9。Current listing 行没有数字，忽略。

注意：
- 忽略图上半透明的斜向水印文字；
- 忽略红色的手写标注（红框、红箭头、红色说明文字及其中的算式数字），它们不是数据；
- 只读 Performance 区间条两侧的百分数，不要读 Audience 等其他列。

只返回 JSON，不要任何解释、不要 Markdown 代码块，格式严格如下（只有 1 个测试 icon 时不要 test2 和 O2）：
{"icons":[{"role":"original","box":[x,y,w,h]},{"role":"test1","box":[x,y,w,h]},{"role":"test2","box":[x,y,w,h]}],
 "rows":[{"variant":"O1","left":-8.6,"right":0.9},{"variant":"O2","left":-5.8,"right":1.8}]}
"""


def _image_data_url(image: Image.Image) -> str:
    buf = io.BytesIO()
    image.convert("RGB").save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def _extract_json(text: str) -> dict:
    """从模型回复中取出 JSON（兼容 ```json 代码块、前后多余文字）"""
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        s, e = text.find("{"), text.rfind("}")
        if s >= 0 and e > s:
            return json.loads(text[s:e + 1])
        raise


def _to_float(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace("−", "-").replace("%", "").replace("+", "")
    return float(s)


def parse_payload(data: dict, image_size: tuple[int, int]) -> Recognition:
    """把模型返回的 JSON 转成统一结构；字段异常时记录错误"""
    rec = Recognition(method="ai", image_size=image_size)
    W, H = image_size
    if not isinstance(data, dict):
        rec.errors.append("AI 返回的不是 JSON 对象")
        return rec
    icons = []
    for it in data.get("icons") or []:
        try:
            role = str(it.get("role", "")).strip().lower()
            x, y, w, h = [float(v) for v in it["box"]]
            if role not in ROLES or w <= 0 or h <= 0:
                raise ValueError(role)
            x, y = max(0.0, x), max(0.0, y)
            w, h = min(w, W - x), min(h, H - y)
            icons.append({"role": role, "box": [int(round(x)), int(round(y)), int(round(w)), int(round(h))]})
        except Exception:  # noqa: BLE001
            rec.notes.append(f"忽略无法解析的 icon 项：{str(it)[:80]}")
    icons.sort(key=lambda i: ROLES.index(i["role"]))
    rec.icons = icons
    rows = []
    for it in data.get("rows") or []:
        try:
            rows.append({"variant": str(it.get("variant", "")).strip().upper().replace("0", "O", 1) or f"O{len(rows) + 1}",
                         "left": _to_float(it.get("left")), "right": _to_float(it.get("right"))})
        except Exception:  # noqa: BLE001
            rec.notes.append(f"忽略无法解析的行：{str(it)[:80]}")
    rows.sort(key=lambda r: r["variant"])
    rec.rows = rows
    return rec


def call_model(image: Image.Image, profile: dict, timeout: float = 60.0,
               transport: httpx.BaseTransport | None = None) -> str:
    """调用 OpenAI 兼容接口，返回模型文本内容"""
    url = profile["base_url"].rstrip("/") + "/chat/completions"
    body = {
        "model": profile["model"],
        "temperature": 0,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": PROMPT},
                {"type": "image_url", "image_url": {"url": _image_data_url(image)}},
            ],
        }],
    }
    headers = {"Authorization": f"Bearer {profile['api_key']}", "Content-Type": "application/json"}
    with httpx.Client(timeout=timeout, transport=transport) as client:
        resp = client.post(url, json=body, headers=headers)
    if resp.status_code >= 400:
        raise RuntimeError(f"接口返回 HTTP {resp.status_code}：{resp.text[:200]}")
    data = resp.json()
    content = data["choices"][0]["message"]["content"]
    if isinstance(content, list):  # 部分服务商返回分段内容
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    return content


def recognize(image_path_or_img, profile: dict | None, timeout: float = 60.0,
              transport: httpx.BaseTransport | None = None, refine: bool = True) -> Recognition:
    image = image_path_or_img if isinstance(image_path_or_img, Image.Image) else Image.open(image_path_or_img)
    image.load()
    size = image.size
    if not profile:
        return Recognition(method="ai", image_size=size, errors=["未配置可用的 AI 接口"])
    try:
        content = call_model(image, profile, timeout, transport)
    except Exception as e:  # noqa: BLE001
        msg = str(e).replace(profile.get("api_key", "") or "\x00", "****")
        return Recognition(method="ai", image_size=size, errors=[f"AI 接口调用失败：{msg[:300]}"])
    try:
        data = _extract_json(content)
    except Exception:  # noqa: BLE001
        return Recognition(method="ai", image_size=size,
                           errors=["AI 返回的内容不是合法 JSON"], notes=[f"原始回复：{content[:200]}"])
    rec = parse_payload(data, size)
    if refine and rec.icons:
        from .local import refine_box
        for ic in rec.icons:
            try:
                better = refine_box(image, ic["box"])
            except Exception:  # noqa: BLE001
                better = None
            if better:
                ic["box"] = [int(v) for v in better]
    rec.errors = rec.errors + validate(rec)
    return rec
