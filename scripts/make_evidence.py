#!/usr/bin/env python3
"""板书评估报告 · 证据截图生成器

从板书原图裁剪证据截图，可选红框标注模式。
输出无损 PNG；低分辨率裁剪自动放大增强。

用法:
    python3 make_evidence.py <原图路径> <spec.json> <输出目录>

spec.json 格式（box 为归一化坐标，顶部原点）:
    [
      {"label": "例1", "mode": "crop",     "box": [0.05, 0.10, 0.60, 0.22]},
      {"label": "补切片", "mode": "annotate", "box": [0.05, 0.30, 0.60, 0.42]}
    ]
  - mode=crop     只裁剪该区域（用于「不用改」维度的原文证据）
  - mode=annotate 在该区域外围画红色虚线框 + 「建议补在这里」（用于需改进项）

坐标说明: box = [x1, y1, x2, y2]，均为 0~1 归一化，y1 是区域上边缘（从图顶部往下算）。
输出: <outdir>/01_例1.png … 以及打印 manifest JSON（含文件路径与像素尺寸）到 stdout。
"""
import json
import os
import re
import sys

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

MIN_WIDTH = 300          # 裁剪宽度低于此值视为低分辨率，触发增强
UPSCALE = 2              # 放大倍数
PAD = 0.02               # 裁剪时四周外扩（归一化）
ANNOTATE_PAD = 0.06      # 标注模式上下文外扩（归一化），让红框周围留有板书上下文


def clamp(v):
    return max(0.0, min(1.0, v))


def slugify(label, idx):
    s = re.sub(r'[\\/:*?"<>|\s]+', '_', str(label)).strip('_') or 'item'
    return f"{idx:02d}_{s}"


def enhance_if_small(img):
    if img.width >= MIN_WIDTH:
        return img, False
    w = img.width * UPSCALE
    h = img.height * UPSCALE
    img = img.resize((w, h), Image.LANCZOS)
    img = img.filter(ImageFilter.UnsharpMask(radius=2, percent=180, threshold=2))
    img = ImageEnhance.Contrast(img).enhance(1.12)
    return img, True


def crop_box(src, box, pad):
    W, H = src.size
    x1 = clamp(box[0] - pad)
    y1 = clamp(box[1] - pad)
    x2 = clamp(box[2] + pad)
    y2 = clamp(box[3] + pad)
    px = (int(x1 * W), int(y1 * H), int(x2 * W), int(y2 * H))
    return src.crop(px)


def make_crop(src, spec):
    img, enhanced = enhance_if_small(crop_box(src, spec["box"], PAD))
    return img, enhanced


def make_annotate(src, spec):
    box = spec["box"]
    ctx = crop_box(src, box, ANNOTATE_PAD)
    img, enhanced = enhance_if_small(ctx)
    draw = ImageDraw.Draw(img)
    pad_ratio = ANNOTATE_PAD
    # 红框在上下文裁剪图内的位置（按同样的归一化换算）
    bx1, by1 = clamp(box[0] - pad_ratio), clamp(box[1] - pad_ratio)
    w_norm = (clamp(box[2] + pad_ratio) - bx1)
    h_norm = (clamp(box[3] + pad_ratio) - by1)
    fx1 = (box[0] - bx1) / max(w_norm, 1e-6) * img.width
    fy1 = (box[1] - by1) / max(h_norm, 1e-6) * img.height
    fx2 = (box[2] - bx1) / max(w_norm, 1e-6) * img.width
    fy2 = (box[3] - by1) / max(h_norm, 1e-6) * img.height
    fx1 = max(2, min(img.width - 3, fx1))
    fx2 = max(3, min(img.width - 2, fx2))
    fy1 = max(2, min(img.height - 3, fy1))
    fy2 = max(3, min(img.height - 2, fy2))
    draw_dashed_rect(draw, (fx1, fy1, fx2, fy2), color=(220, 38, 38), dash=9, width=4)
    label = spec.get("label") or "建议补在这里"
    text = f"建议补在这里 · {label}" if label != "建议补在这里" else "建议补在这里"
    draw_label_tag(draw, (fx1, max(0, fy1 - 34)), text)
    return img, enhanced


def draw_dashed_rect(draw, rect, color, dash=9, width=4):
    x1, y1, x2, y2 = rect
    def dashed_line(p1, p2):
        import math
        length = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        if length <= 0:
            return
        n = max(1, int(length // (dash * 2)) + 1)
        for i in range(n):
            t0 = (i * dash * 2) / length
            t1 = min(1.0, (i * dash * 2 + dash) / length)
            a = (p1[0] + (p2[0] - p1[0]) * t0, p1[1] + (p2[1] - p1[1]) * t0)
            b = (p1[0] + (p2[0] - p1[0]) * t1, p1[1] + (p2[1] - p1[1]) * t1)
            draw.line([a, b], fill=color, width=width)
    dashed_line((x1, y1), (x2, y1))
    dashed_line((x2, y1), (x2, y2))
    dashed_line((x2, y2), (x1, y2))
    dashed_line((x1, y2), (x1, y1))


def draw_label_tag(draw, pos, text):
    x, y = int(pos[0]), int(pos[1])
    try:
        from PIL import ImageFont
        font = ImageFont.truetype("/System/Library/Fonts/PingFang.ttc", 26)
    except Exception:
        font = ImageFont.load_default()
    tw = draw.textlength(text, font=font)
    th = 34
    tx = min(max(4, x), 4000)
    draw.rectangle([tx, y, tx + tw + 18, y + th + 8], fill=(220, 38, 38))
    draw.text((tx + 9, y + 4), text, fill=(255, 255, 255), font=font)


def main():
    if len(sys.argv) != 4:
        print(__doc__)
        sys.exit(1)
    image_path, spec_path, outdir = sys.argv[1:4]
    src = Image.open(image_path).convert("RGB")
    with open(spec_path, encoding="utf-8") as f:
        specs = json.load(f)
    os.makedirs(outdir, exist_ok=True)
    manifest = {"source": os.path.abspath(image_path), "source_size": list(src.size), "files": []}
    for i, spec in enumerate(specs, 1):
        mode = spec.get("mode", "crop")
        if mode == "annotate":
            img, enhanced = make_annotate(src, spec)
        else:
            img, enhanced = make_crop(src, spec)
        name = slugify(spec.get("label", "evidence"), i) + ".png"
        path = os.path.join(outdir, name)
        img.save(path, format="PNG", optimize=False)  # 无损 PNG，保证清晰
        manifest["files"].append({
            "label": spec.get("label", ""),
            "mode": mode,
            "file": os.path.abspath(path),
            "size": list(img.size),
            "enhanced": enhanced,
        })
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
