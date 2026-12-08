"""本地识别：图像连通块找 icon + macOS Vision（ocrmac）读 Performance 数字（ABTEST_SPEC 3.2 / 3.3）。"""
from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np
from PIL import Image
from scipy import ndimage

from .base import Recognition, assign_roles, validate

# ---------------------------------------------------------------- OCR

@dataclass
class TextBox:
    text: str
    conf: float
    x: float
    y: float
    w: float
    h: float

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


def ocr(image: Image.Image) -> list[TextBox]:
    """macOS Vision 文字识别，返回像素坐标（左上原点）的文字框"""
    from ocrmac import ocrmac  # 延迟导入：非 macOS 环境下其余功能仍可用

    W, H = image.size
    res = ocrmac.OCR(image.convert("RGB"), recognition_level="accurate",
                     language_preference=["en-US"]).recognize()
    out = []
    for text, conf, (nx, ny, nw, nh) in res:
        out.append(TextBox(text=text, conf=float(conf), x=nx * W, y=(1 - ny - nh) * H, w=nw * W, h=nh * H))
    return out


# ---------------------------------------------------------------- 找 icon

def foreground_mask(arr: np.ndarray) -> np.ndarray:
    """「颜色饱和度高 或 很暗」的像素当前景：max-min > 50 或 max < 110"""
    mx = arr.max(axis=2).astype(np.int16)
    mn = arr.min(axis=2).astype(np.int16)
    return ((mx - mn) > 50) | (mx < 110)


def detect_icons(image: Image.Image, region: tuple[int, int, int, int] | None = None,
                 min_size: int | None = None) -> list[list[int]]:
    """在 region=(x0,y0,x1,y1)（默认左侧 15% 宽度）内找近似正方形的彩色块，返回 [x,y,w,h]（原图坐标）"""
    rgb = np.asarray(image.convert("RGB"))
    H, W = rgb.shape[:2]
    if region is None:
        region = (0, 0, max(1, int(round(W * 0.15))), H)
    x0, y0, x1, y1 = [int(v) for v in region]
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    sub = rgb[y0:y1, x0:x1]
    if sub.size == 0:
        return []
    mask = foreground_mask(sub)
    mask = ndimage.binary_closing(mask, structure=np.ones((5, 5), bool))
    labels, n = ndimage.label(mask)
    if min_size is None:
        min_size = max(12, int(round(W * 0.04)))
    boxes = []
    for sl in ndimage.find_objects(labels):
        if sl is None:
            continue
        h = sl[0].stop - sl[0].start
        w = sl[1].stop - sl[1].start
        if w < min_size or h < min_size:
            continue
        if not (0.8 <= w / h <= 1.25):
            continue
        boxes.append([sl[1].start + x0, sl[0].start + y0, w, h])
    boxes.sort(key=lambda b: b[1])
    return boxes


def refine_box(image: Image.Image, box, margin: float = 0.35) -> list[int] | None:
    """在给定框附近用本地方法精修 icon 边缘（用于修正 AI 给的不准的框）"""
    x, y, w, h = box
    mx, my = w * margin, h * margin
    region = (int(x - mx), int(y - my), int(x + w + mx), int(y + h + my))
    cands = detect_icons(image, region, min_size=max(8, int(min(w, h) * 0.6)))
    if not cands:
        return None

    def iou(a, b):
        ax1, ay1, bx1, by1 = a[0] + a[2], a[1] + a[3], b[0] + b[2], b[1] + b[3]
        iw = max(0, min(ax1, bx1) - max(a[0], b[0]))
        ih = max(0, min(ay1, by1) - max(a[1], b[1]))
        inter = iw * ih
        return inter / float(a[2] * a[3] + b[2] * b[3] - inter or 1)

    best = max(cands, key=lambda c: iou(c, box))
    return best if iou(best, box) > 0.3 else None


# ---------------------------------------------------------------- 读数字

PCT_RE = re.compile(r"([+\-−–—]?)\s*(\d{1,3}(?:[.,]\d+)?)\s*%")
VARIANT_RE = re.compile(r"^[•·\-\s]*[O0o]\s?([1-9])$")


def _norm(text: str) -> str:
    return text.replace("−", "-").replace("–", "-").replace("—", "-").replace("＋", "+").replace("％", "%")


def parse_percents(texts: list[TextBox]) -> list[float]:
    """按 x 顺序拼接文字后提取所有百分数（兼容 '- 5.8%'、Unicode 减号）"""
    joined = " ".join(_norm(t.text) for t in sorted(texts, key=lambda t: t.x))
    vals = []
    for sign, num in PCT_RE.findall(joined):
        v = float(num.replace(",", "."))
        vals.append(-v if sign in "-−–—" and sign else v)
    return vals


def clean_for_digits(crop: Image.Image, scale: int = 2) -> Image.Image:
    """只把高饱和像素（红色手写标注、红绿区间条）刷白，其余保持原样（灰色文字、ClearType 彩边不动），放大后 OCR"""
    arr = np.asarray(crop.convert("RGB")).astype(np.int16)
    mx, mn = arr.max(axis=2), arr.min(axis=2)
    out = arr.copy()
    out[(mx - mn) > 90] = 255
    img = Image.fromarray(out.astype(np.uint8), "RGB")
    img = img.resize((img.width * scale, img.height * scale), Image.BICUBIC)
    pad = Image.new("RGB", (img.width + 40, img.height + 40), (255, 255, 255))
    pad.paste(img, (20, 20))
    return pad


def find_rows(boxes: list[TextBox], icons: list, W: int, H: int) -> tuple[list[tuple[str, float]], dict]:
    """返回测试行 [(variant, y_center)] 以及表格几何信息"""
    info: dict = {}
    perf = next((b for b in boxes if b.text.strip().lower().startswith("performance")), None)
    current = next((b for b in boxes if "current listing" in b.text.lower()), None)
    header_y = perf.cy if perf else (min((b.cy for b in boxes), default=0))
    info["perf"] = perf
    info["text_h"] = float(np.median([b.h for b in boxes if b.conf >= 0.5])) if boxes else H * 0.02
    # Performance 列横向范围
    if perf:
        col_x0 = perf.x - W * 0.02
        buttons = [b for b in boxes if b.text.strip().lower() in ("apply", "keep", "applied")
                   and b.x > perf.cx]
        col_x1 = min([b.x for b in buttons], default=W) - 2
    else:
        col_x0, col_x1 = W * 0.70, W
    info["col"] = (max(0, col_x0), min(W, col_x1))
    base_y = current.cy if current else header_y

    def below(ys):
        return [y for y in ys if y > base_y + info["text_h"]]

    # 1) 变体名 O1/O2
    labels = [(f"O{VARIANT_RE.match(b.text.strip()).group(1)}", b.cy) for b in boxes
              if VARIANT_RE.match(b.text.strip()) and b.cx < W * 0.3 and b.cy > base_y]
    if 1 <= len(labels) <= 2:
        return sorted(labels, key=lambda t: t[1]), info
    # 2) Apply 按钮（当前版本行是 Keep）
    applies = below([b.cy for b in boxes if b.text.strip().lower() in ("apply", "applied")])
    if 1 <= len(applies) <= 2:
        return [(f"O{i + 1}", y) for i, y in enumerate(sorted(applies))], info
    # 3) Performance 列中的百分数聚类
    x0, x1 = info["col"]
    pys = below(sorted(b.cy for b in boxes if x0 <= b.cx <= x1 and PCT_RE.search(_norm(b.text))))
    clusters: list[list[float]] = []
    for y in pys:
        if clusters and abs(y - clusters[-1][-1]) < info["text_h"] * 1.5:
            clusters[-1].append(y)
        else:
            clusters.append([y])
    if 1 <= len(clusters) <= 2:
        return [(f"O{i + 1}", float(np.mean(c))) for i, c in enumerate(clusters)], info
    # 4) 由 icon 位置推算：行文字在 icon 上方，与原始 icon 相对 Current listing 的偏移相同
    if current and len(icons) >= 2:
        off = icons[0][1] - current.cy
        return [(f"O{i}", ic[1] - off) for i, ic in enumerate(icons[1:3], start=1)], info
    return [], info


def _row_ok(vals: list[float]) -> bool:
    return len(vals) == 2 and vals[0] <= vals[1] and all(-100 <= v <= 100 for v in vals)


def read_row(image: Image.Image, boxes: list[TextBox], y: float, info: dict,
             clean_boxes_getter=None) -> tuple[float | None, float | None, str]:
    """按顺序尝试多种来源，取第一个「恰好 2 个数且 L≤R」的结果：
    1. 全图 OCR（Vision 有上下文时最准）；2. 去掉红色标注后的全图 OCR；3. 行裁剪放大 OCR（要求带小数）。"""
    W, H = image.size
    x0, x1 = info["col"]
    half = max(info["text_h"] * 1.3, H * 0.015)

    def from_boxes(bs):
        return parse_percents([b for b in bs if x0 <= b.cx <= x1 and abs(b.cy - y) <= half])

    tried: list[tuple[str, list[float]]] = []
    vals = from_boxes(boxes)
    tried.append(("full", vals))
    if not _row_ok(vals) and clean_boxes_getter is not None:
        vals = from_boxes(clean_boxes_getter())
        tried.append(("full_clean", vals))
    if not _row_ok(vals):
        big = max(info["text_h"] * 3, H * 0.04)
        crop = image.crop((int(x0), int(max(0, y - big)), int(x1), int(min(H, y + big))))
        for scale in (2, 3):
            c = clean_for_digits(crop, scale)
            texts = ocr(c)
            joined = " ".join(_norm(t.text) for t in texts)
            v = parse_percents(texts)
            if _row_ok(v) and joined.count(".") >= 2:
                vals = v
                tried.append((f"crop×{scale}", v))
                break
            tried.append((f"crop×{scale}", v))
    for src, v in tried:
        if _row_ok(v):
            return v[0], v[1], src
    # 都不通过：返回最像样的一组，交给校验/手动修正
    best = max(tried, key=lambda t: (len(t[1]) == 2, -abs(len(t[1]) - 2)))
    v = best[1]
    if len(v) >= 2:
        return v[0], v[-1], best[0] + "(未通过校验)"
    return (v[0] if v else None), None, best[0] + "(读数不足)"


# ---------------------------------------------------------------- 主入口

def recognize(image_path_or_img) -> Recognition:
    image = image_path_or_img if isinstance(image_path_or_img, Image.Image) else Image.open(image_path_or_img)
    image.load()
    W, H = image.size
    rec = Recognition(method="local", image_size=(W, H))

    try:
        boxes = ocr(image)
    except Exception as e:  # noqa: BLE001
        boxes = []
        rec.notes.append(f"OCR 不可用：{e}")

    # icon 搜索区域：默认左侧 15%；若识别到「App icon」字样，向右扩展到覆盖其下方
    region_x1 = W * 0.15
    app_labels = [b for b in boxes if b.text.strip().lower().replace(" ", "") == "appicon"]
    if app_labels:
        region_x1 = max(region_x1, max(b.x + b.w * 3 for b in app_labels))
    icons = detect_icons(image, (0, 0, int(min(W, region_x1)), H))
    rec.icons = assign_roles(icons)
    if app_labels and len(app_labels) != len(icons):
        rec.notes.append(f"「App icon」字样 {len(app_labels)} 处，检测到 icon {len(icons)} 个")

    rows, info = find_rows(boxes, icons, W, H) if boxes else ([], {})
    cache: dict = {}

    def clean_boxes():
        if "v" not in cache:
            arr = np.asarray(image.convert("RGB")).astype(np.int16)
            out = arr.copy()
            out[(arr.max(axis=2) - arr.min(axis=2)) > 90] = 255
            cache["v"] = ocr(Image.fromarray(out.astype(np.uint8), "RGB"))
        return cache["v"]

    for variant, y in rows:
        L, R, src = read_row(image, boxes, y, info, clean_boxes)
        rec.rows.append({"variant": variant, "left": L, "right": R})
        rec.notes.append(f"{variant} 行 y≈{y:.0f} 读数来源：{src}")

    rec.errors = validate(rec)
    return rec
