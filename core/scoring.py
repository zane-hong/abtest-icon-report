"""算分与结论（ABTEST_SPEC 3.4 / 3.5 / 3.6）。全部用 Decimal 精确计算。"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

ORIGINAL_BEST = "原图标效果最好，是否保留并结束实验"
TIE = "icon1与icon2效果相同，请人工判断"


def D(v) -> Decimal:
    return v if isinstance(v, Decimal) else Decimal(str(v))


def score_x(left, right) -> Decimal:
    """算法 1：x = 100 + (L + R) / 2"""
    return Decimal(100) + (D(left) + D(right)) / 2


def score_y(left, right) -> Decimal:
    """算法 2：y = L + R"""
    return D(left) + D(right)


def fmt(d) -> str:
    """四舍五入保留 2 位小数，固定两位（98 -> 98.00，-4 -> -4.00）"""
    return format(D(d).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")


def conclusion(xs) -> str:
    """xs = [x1] 或 [x1, x2]"""
    xs = [D(x) for x in xs]
    if all(x < 100 for x in xs):
        return ORIGINAL_BEST
    best = max(xs)
    winners = [i + 1 for i, x in enumerate(xs) if x == best]
    if len(winners) > 1:
        return TIE
    return f"icon{winners[0]}效果最好，是否替换结束实验"


def algo2_text(ys) -> str:
    """网页「算法 2」复制内容：icon1：y1\\nicon2：y2（全角冒号）"""
    return "\n".join(f"icon{i + 1}：{fmt(y)}" for i, y in enumerate(ys))


def compute(rows: list[dict]) -> dict:
    """rows = [{"variant": "O1", "left": .., "right": ..}, ...] -> x/y/结论/复制文本"""
    xs = [score_x(r["left"], r["right"]) for r in rows]
    ys = [score_y(r["left"], r["right"]) for r in rows]
    return {
        "xs": [fmt(x) for x in xs],
        "ys": [fmt(y) for y in ys],
        "conclusion": conclusion(xs) if xs else "",
        "algo2_text": algo2_text(ys),
        "_xs_decimal": xs,
    }
