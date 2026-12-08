"""识别引擎统一数据结构与校验（ABTEST_SPEC 3.1 / 3.3）。

所有引擎（local / ai）都返回 Recognition，字段含义：
- icons: [{"role": "original"|"test1"|"test2", "box": [x, y, w, h]}]（原图像素，按从上到下）
- rows:  [{"variant": "O1"|"O2", "left": float|None, "right": float|None}]
- method: "local" / "ai"
- errors: 校验失败原因（空列表 = 通过）
- notes:  调试/提示信息
"""
from __future__ import annotations

from dataclasses import dataclass, field

ROLES = ["original", "test1", "test2"]


@dataclass
class Recognition:
    icons: list[dict] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)
    method: str = "local"
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    image_size: tuple[int, int] = (0, 0)

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict:
        return {
            "icons": self.icons,
            "rows": self.rows,
            "method": self.method,
            "ok": self.ok,
            "errors": self.errors,
            "notes": self.notes,
            "image_size": list(self.image_size),
        }


def assign_roles(boxes: list) -> list[dict]:
    """按 y 坐标排序后依次标为 original / test1 / test2"""
    boxes = sorted(boxes, key=lambda b: (b[1], b[0]))
    return [{"role": ROLES[i] if i < len(ROLES) else f"extra{i}", "box": [int(round(v)) for v in b]}
            for i, b in enumerate(boxes)]


def validate(rec: Recognition) -> list[str]:
    """校验规则（本地和 AI 结果都要过）"""
    errs: list[str] = []
    roles = [i.get("role") for i in rec.icons]
    n_orig = roles.count("original")
    n_test = sum(1 for r in roles if r in ("test1", "test2"))
    if n_orig != 1:
        errs.append(f"原始 icon 应恰好 1 个，实际 {n_orig} 个")
    if n_test not in (1, 2) or len(rec.icons) != n_orig + n_test:
        errs.append(f"测试 icon 应为 1 或 2 个，实际识别到 icon 共 {len(rec.icons)} 个")
    if len(rec.rows) not in (1, 2):
        errs.append(f"测试行应为 1 或 2 行，实际 {len(rec.rows)} 行")
    elif n_test and len(rec.rows) != n_test:
        errs.append(f"测试 icon 数量（{n_test}）与测试行数量（{len(rec.rows)}）不一致")
    for r in rec.rows:
        L, R = r.get("left"), r.get("right")
        name = r.get("variant", "?")
        if L is None or R is None:
            errs.append(f"{name} 行没有同时读到左右两个数")
            continue
        if not (-100 <= L <= 100 and -100 <= R <= 100):
            errs.append(f"{name} 行数值超出 −100~+100：{L} / {R}")
        if L > R:
            errs.append(f"{name} 行左边的数大于右边：{L} > {R}")
    return errs
