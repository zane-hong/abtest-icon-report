"""一次「生成」的完整流程：裁 icon → 填 Word → 写 assets/result.json/history.csv（ABTEST_SPEC 3.8）。"""
from __future__ import annotations

import csv
import json
import tempfile
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image

from . import docgen
from .scoring import compute, fmt

TZ = ZoneInfo("Asia/Shanghai")

HISTORY_HEADER = ["时间", "游戏名", "文件名", "测试icon数", "L1", "R1", "x1", "y1",
                  "L2", "R2", "x2", "y2", "结论", "识别方式"]

ICON_NAMES = ["icon_original.png", "icon_1.png", "icon_2.png"]


def today() -> date:
    return datetime.now(TZ).date()


def _num(v) -> str:
    """L/R 原样数值文本（-8.6、0.9）"""
    s = format(float(v), "g") if not isinstance(v, str) else v
    return s


def crop_icons(image: Image.Image, boxes: list, out_dir: Path) -> list[Path]:
    """原图分辨率裁剪，不缩放"""
    W, H = image.size
    paths = []
    for (x, y, w, h), name in zip(boxes, ICON_NAMES):
        x0, y0 = max(0, int(round(x))), max(0, int(round(y)))
        x1, y1 = min(W, int(round(x + w))), min(H, int(round(y + h)))
        p = out_dir / name
        image.crop((x0, y0, x1, y1)).save(p, "PNG")
        paths.append(p)
    return paths


def generate_report(image_path, game: str, report_date: date, boxes: list, rows: list,
                    method: str, output_dir, template, icon_width_cm: float = 2.2,
                    screenshot_width_cm: float = 12.0, now: datetime | None = None) -> dict:
    """boxes 按 [原始, 图标1, (图标2)] 顺序；rows 与测试 icon 一一对应。"""
    if len(boxes) not in (2, 3):
        raise ValueError("icon 数量必须是 2 个（单测试）或 3 个（双测试）")
    if len(rows) != len(boxes) - 1:
        raise ValueError("测试行数量必须与测试 icon 数量一致")
    game = game.strip()
    if not game:
        raise ValueError("游戏名不能为空")

    now = now or datetime.now(TZ)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    safe = docgen.safe_game_name(game)
    code = docgen.date_code(report_date)

    assets = output_dir / "assets" / f"{safe}_{code}_{now.strftime('%H%M%S')}"
    n = 2
    base_assets = assets
    while assets.exists():
        assets = Path(f"{base_assets}_{n}")
        n += 1
    assets.mkdir(parents=True)

    img = Image.open(image_path)
    img.load()
    shot_png = assets / "screenshot.png"
    (img if img.mode in ("RGB", "RGBA", "L") else img.convert("RGBA")).save(shot_png, "PNG")
    icons = crop_icons(img, boxes, assets)

    calc = compute(rows)
    out_path = docgen.unique_path(output_dir, docgen.docx_filename(game, report_date))
    fill_template_tmp = Path(tempfile.mkstemp(suffix=".docx")[1])
    try:
        docgen.fill_template(template, fill_template_tmp, game, icons, shot_png,
                             calc["_xs_decimal"], icon_width_cm, screenshot_width_cm)
        fill_template_tmp.replace(out_path) if fill_template_tmp.stat().st_dev == output_dir.stat().st_dev \
            else out_path.write_bytes(fill_template_tmp.read_bytes())
    finally:
        fill_template_tmp.unlink(missing_ok=True)

    result = {
        "game": game,
        "date": report_date.isoformat(),
        "test_icon_count": len(rows),
        "rows": [{"variant": r.get("variant", f"O{i + 1}"), "left": _num(r["left"]), "right": _num(r["right"]),
                  "x": calc["xs"][i], "y": calc["ys"][i]} for i, r in enumerate(rows)],
        "original": "100",
        "conclusion": calc["conclusion"],
        "algo2_text": calc["algo2_text"],
        "method": method,
        "boxes": [[int(round(v)) for v in b] for b in boxes],
        "docx": out_path.name,
        "generated_at": now.isoformat(timespec="seconds"),
    }
    (assets / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    append_history(output_dir, now, game, out_path.name, result)
    return {"filename": out_path.name, "path": str(out_path), "assets_dir": str(assets), "result": result}


def append_history(output_dir: Path, now: datetime, game: str, filename: str, result: dict) -> None:
    hist = output_dir / "history.csv"
    new = not hist.exists()
    rows = result["rows"]
    r1 = rows[0]
    r2 = rows[1] if len(rows) > 1 else {"left": "", "right": "", "x": "", "y": ""}
    with hist.open("a", encoding="utf-8-sig" if new else "utf-8", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(HISTORY_HEADER)
        w.writerow([now.strftime("%Y-%m-%d %H:%M:%S"), game, filename, len(rows),
                    r1["left"], r1["right"], r1["x"], r1["y"],
                    r2["left"], r2["right"], r2["x"], r2["y"],
                    result["conclusion"], result["method"]])


def read_history(output_dir, limit: int = 20) -> list[dict]:
    hist = Path(output_dir) / "history.csv"
    if not hist.exists():
        return []
    with hist.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    out = []
    for r in reversed(rows[-limit:]):
        r["exists"] = (Path(output_dir) / r.get("文件名", "")).is_file()
        out.append(r)
    return out


def delete_history(output_dir, timestamp: str, filename: str, delete_file: bool = True) -> bool:
    """删除 history.csv 中匹配的记录，并按需删除对应的 .docx 文件。返回是否找到并删除。"""
    out = Path(output_dir).resolve()
    hist = out / "history.csv"
    if not hist.exists():
        return False
    with hist.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    kept: list[dict] = []
    removed = False
    for r in rows:
        if not removed and r.get("时间") == timestamp and r.get("文件名") == filename:
            removed = True
            continue
        kept.append(r)
    if not removed:
        return False
    tmp = hist.with_suffix(".csv.tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=HISTORY_HEADER, extrasaction="ignore")
        w.writeheader()
        w.writerows(kept)
    tmp.replace(hist)
    if delete_file and filename:
        still_used = any(r.get("文件名") == filename for r in kept)
        if not still_used:
            p = (out / filename).resolve()
            if p.parent == out and p.suffix.lower() == ".docx" and p.is_file():
                p.unlink(missing_ok=True)
    return True


__all__ = ["generate_report", "read_history", "delete_history", "today", "fmt"]
