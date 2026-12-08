"""Word 生成（ABTEST_SPEC 3.7），基于 sample/reference_fill.py 的 fill_template()。"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm

from .scoring import conclusion, fmt

_BAD_CHARS = re.compile(r'[/\\:*?"<>|]')


def safe_game_name(game: str) -> str:
    """游戏名中不能做文件名的字符换成 _"""
    name = _BAD_CHARS.sub("_", game.strip())
    name = "".join(ch if ch.isprintable() else "_" for ch in name)
    return name or "未命名"


def date_code(d: date) -> str:
    return d.strftime("%y%m%d")


def docx_filename(game: str, d: date) -> str:
    """{游戏名} icon测试{YYMMDD}.docx"""
    return f"{safe_game_name(game)} icon测试{date_code(d)}.docx"


def unique_path(directory: Path, filename: str) -> Path:
    """同名已存在不覆盖：… icon测试261205_2.docx、_3 …"""
    p = directory / filename
    if not p.exists():
        return p
    stem, suffix = p.stem, p.suffix
    n = 2
    while (directory / f"{stem}_{n}{suffix}").exists():
        n += 1
    return directory / f"{stem}_{n}{suffix}"


def _set_text(cell, text: str) -> None:
    p = cell.paragraphs[0]
    if p.runs:
        p.runs[0].text = text
        for r in p.runs[1:]:
            r.text = ""
    else:
        p.add_run(text)
    for extra in cell.paragraphs[1:]:
        extra._p.getparent().remove(extra._p)


def _set_image(cell, path, width_cm: float) -> None:
    _set_text(cell, "")
    cell.paragraphs[0].runs[0].add_picture(str(path), width=Cm(width_cm))
    cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER


def fill_template(template, out, game: str, icons: list, screenshot, xs: list,
                  icon_width_cm: float = 2.2, screenshot_width_cm: float = 12.0) -> None:
    """icons = [原始, 图标1] 或 [原始, 图标1, 图标2]；xs 与测试 icon 一一对应（Decimal）"""
    d = docx.Document(str(template))
    t = d.tables[0]
    _set_text(t.cell(0, 1), game)
    for i, p in enumerate(icons):
        _set_image(t.cell(2, i + 1), p, icon_width_cm)
    _set_text(t.cell(3, 1), "100")
    for i, x in enumerate(xs):
        _set_text(t.cell(3, i + 2), fmt(x))
    if len(xs) == 1:  # 只有 1 个测试 icon：第 4 列留空
        _set_text(t.cell(1, 3), "")
        _set_text(t.cell(2, 3), "")
        _set_text(t.cell(3, 3), "")
    _set_image(t.cell(4, 1), screenshot, screenshot_width_cm)
    _set_text(t.cell(5, 1), conclusion(xs))
    d.save(str(out))
