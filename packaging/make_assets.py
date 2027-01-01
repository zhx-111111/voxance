"""生成 MSIX 需要的全部图标尺寸，外加 exe 用的 .ico。

两种来源，按顺序取：

1. `assets/store/icon-1024.png`（可选）—— 想换成自己的品牌图就放这里，脚本优先用它
2. 都没有就用代码画（纯 Pillow，无外部资源）：深蓝到紫的圆角方块 + 五根渐变色声波 + 底部开口圆环

代码画出来的好处是仓库里不用放二进制：clone 下来跑一次脚本就有全部图标，
任何尺寸、任何配色都能改参数重出。

    python packaging/make_assets.py

输出落到 `packaging/msix/Assets/`，`build-msix.ps1` 会整块装进包。MSIX 对每个
视觉元素都有固定尺寸要求，缺一张 MakeAppx 就报错，所以这里一次生成齐。
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "assets" / "store" / "icon-1024.png"
OUT = ROOT / "packaging" / "msix" / "Assets"

BASE = 1024          # 母图边长
SUPERSAMPLE = 2      # 先画大再缩小，边缘才不毛

# 配色（与品牌一致：蓝→紫底，青→紫声波）
BG_TOP = (28, 58, 200)
BG_BOTTOM = (74, 27, 134)
WAVE_FROM = (60, 210, 255)
WAVE_TO = (196, 140, 255)
RING_FROM = (60, 220, 240)
RING_TO = (180, 150, 255)

# 宽版/启动画面的深色渐变底
PLATE_TOP = (11, 16, 48)
PLATE_BOTTOM = (42, 16, 80)


def _lerp(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _vgradient(size: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    """垂直渐变，逐行画 1px 再拉伸，比逐像素快得多。"""
    strip = Image.new("RGB", (1, size))
    for y in range(size):
        strip.putpixel((0, y), _lerp(top, bottom, y / max(1, size - 1)))
    return strip.resize((size, size), Image.BILINEAR).convert("RGBA")


def draw_icon(size: int = BASE) -> Image.Image:
    """代码绘制品牌图标：圆角方块底 + 声波 + 开口圆环，四角透明。"""
    s = size * SUPERSAMPLE
    canvas = Image.new("RGBA", (s, s), (0, 0, 0, 0))

    # 1) 圆角方块底（垂直渐变），用遮罩裁圆角
    plate = _vgradient(s, BG_TOP, BG_BOTTOM)
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.22), fill=255)
    canvas.paste(plate, (0, 0), mask)

    draw = ImageDraw.Draw(canvas)

    # 2) 开口圆环：外径约 0.66s，线宽 0.032s，缺口放在正下方（声波从这里出去）
    ring_out, ring_w = s * 0.66, int(s * 0.032)
    cx = cy = s / 2
    box = [cx - ring_out / 2, cy - ring_out * 0.62, cx + ring_out / 2, cy + ring_out * 0.38]
    steps = 120
    start_deg, end_deg = 130, 50            # PIL 角度顺时针：从 130° 扫到 50°，缺口落在正下方
    for i in range(steps):
        t0 = start_deg + (end_deg - start_deg + 360) % 360 * i / steps
        t1 = start_deg + (end_deg - start_deg + 360) % 360 * (i + 1) / steps
        color = _lerp(RING_FROM, RING_TO, i / max(1, steps - 1))
        draw.arc(box, start=t0, end=t1, fill=(*color, 255), width=ring_w)

    # 3) 五根圆角竖条（声波），中间最高，左右递减
    heights = (0.16, 0.30, 0.44, 0.30, 0.17)
    bar_w = s * 0.052
    gap = s * 0.048
    total_w = bar_w * len(heights) + gap * (len(heights) - 1)
    x = cx - total_w / 2
    base_y = cy + s * 0.055
    for i, h in enumerate(heights):
        bar_h = s * h
        color = _lerp(WAVE_FROM, WAVE_TO, i / (len(heights) - 1))
        draw.rounded_rectangle(
            [x, base_y - bar_h, x + bar_w, base_y],
            radius=bar_w / 2,
            fill=(*color, 255),
        )
        x += bar_w + gap

    return canvas.resize((size, size), Image.LANCZOS)


def load_master() -> Image.Image:
    """优先用自备品牌图；没有就用代码画的。裁掉透明外边距，免得图标显小。"""
    if SRC.exists():
        with Image.open(SRC) as im:
            master = im.convert("RGBA")
    else:
        master = draw_icon()
    bbox = master.getchannel("A").getbbox()
    return master.crop(bbox) if bbox else master


def square(master: Image.Image, size: int) -> Image.Image:
    return master.resize((size, size), Image.LANCZOS)


def plate(size: tuple[int, int]) -> Image.Image:
    w, h = size
    strip = Image.new("RGB", (1, h))
    for y in range(h):
        strip.putpixel((0, y), _lerp(PLATE_TOP, PLATE_BOTTOM, y / max(1, h - 1)))
    return strip.resize((w, h), Image.BILINEAR).convert("RGBA")


def composed(master: Image.Image, size: tuple[int, int], margin: float = 0.16) -> Image.Image:
    """宽版/启动画面：深色渐变底 + 居中的方形图标。"""
    w, h = size
    canvas = plate(size)
    box = int(h * (1 - margin * 2))
    canvas.alpha_composite(square(master, box), ((w - box) // 2, (h - box) // 2))
    return canvas


def main() -> None:
    master = load_master()
    OUT.mkdir(parents=True, exist_ok=True)
    made: list[str] = []

    def save(img: Image.Image, name: str) -> None:
        img.save(OUT / name)
        made.append(f"{name} {img.width}x{img.height}")

    for scale, suffix in ((1, ""), (2, ".scale-200")):
        save(square(master, 44 * scale), f"Square44x44Logo{suffix}.png")
        save(square(master, 150 * scale), f"Square150x150Logo{suffix}.png")
        save(square(master, 310 * scale), f"LargeTile{suffix}.png")
        save(square(master, 50 * scale), f"StoreLogo{suffix}.png")
        save(composed(master, (310 * scale, 150 * scale)), f"Wide310x150Logo{suffix}.png")
        save(composed(master, (620 * scale, 300 * scale), margin=0.10), f"SplashScreen{suffix}.png")

    for t in (16, 24, 32, 48, 256):
        save(square(master, t), f"Square44x44Logo.targetsize-{t}.png")
        save(square(master, t), f"Square44x44Logo.targetsize-{t}_altform-unplated.png")

    master.resize((256, 256), Image.LANCZOS).save(
        OUT / "voxance.ico",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    made.append("voxance.ico 多尺寸")

    print(f"已生成 {len(made)} 个文件 -> {OUT}")
    for line in made:
        print("  ", line)


if __name__ == "__main__":
    main()
