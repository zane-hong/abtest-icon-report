"""识别调度：按 RECOGNIZE_MODE 选择 local / ai / local_then_ai（ABTEST_SPEC 3.1）。"""
from __future__ import annotations

from PIL import Image

from . import ai, local
from .base import Recognition, validate

__all__ = ["recognize", "Recognition", "validate", "local", "ai"]


def recognize(image_path_or_img, mode: str = "local_then_ai", ai_profile: dict | None = None,
              ai_timeout: float = 60.0) -> Recognition:
    image = image_path_or_img if isinstance(image_path_or_img, Image.Image) else Image.open(image_path_or_img)
    image.load()
    if mode == "ai":
        return ai.recognize(image, ai_profile, ai_timeout)

    try:
        rec = local.recognize(image)
    except Exception as e:  # noqa: BLE001  本地异常也不能让流程崩
        rec = Recognition(method="local", image_size=image.size, errors=[f"本地识别异常：{e}"])
    if rec.ok or mode == "local":
        return rec

    # local_then_ai：本地校验不通过 → 有 AI 配置则再试一次
    if not ai_profile:
        rec.notes.append("本地识别未通过校验，且未配置 AI 接口，请手动修正")
        return rec
    ai_rec = ai.recognize(image, ai_profile, ai_timeout)
    if ai_rec.ok:
        ai_rec.notes.insert(0, "本地识别未通过校验（" + "；".join(rec.errors) + "），已改用 AI 识别")
        return ai_rec
    # 两者都不通过：返回错误更少的那个，交给用户手动修正
    best = rec if len(rec.errors) <= len(ai_rec.errors) else ai_rec
    best.notes.append("本地与 AI 识别均未通过校验，请手动修正")
    return best
