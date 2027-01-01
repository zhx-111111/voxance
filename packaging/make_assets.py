"""生成 MSIX 需要的全部图标尺寸，外加 exe 用的 .ico。

两种来源，按顺序取：

1. `assets/store/icon-1024.png`（可选）—— 想换成自己的品牌图就放这里，脚本优先用它
2. 都没有就用代码画（纯 Pillow，无外部资源）：希沃那套的绿底圆角方块 + 白色 VX + 右下角声波弧

代码画出来的好处是仓库里不用放二进制：clone 下来跑一次脚本就有全部图标，
字形是折线画的，不依赖系统字体，换台机器形状不变。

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

# 配色：跟着希沃那一套走 —— 亮绿到深绿的圆角方块 + 纯白字形。
# 「希沃白板5」的 EN 图标就是这个路子：满底色块 + 一笔粗白字母 + 右下角一个小符号，
# 所以这里是绿底 + 白色 VX + 右下角三道声波弧。
BG_TOP = (47, 217, 104)       # #2FD968 左上
BG_BOTTOM = (14, 160, 66)     # #0EA042 右下
GLYPH = (255, 255, 255)       # 字母与记号一律纯白
EDGE_LIGHT = (255, 255, 255)  # 顶部高光

PLATE_TOP = (8, 46, 26)       # 宽版/启动图的深绿底
PLATE_BOTTOM = (4, 22, 13)


def _lerp(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _diag_gradient(size: int, a: tuple[int, int, int], b: tuple[int, int, int]) -> Image.Image:
    """左上 -> 右下的对角渐变。先在小图上逐像素算，再放大：渐变本来就没有细节。"""
    n = 64
    small = Image.new("RGB", (n, n))
    px = small.load()
    for y in range(n):
        for x in range(n):
            px[x, y] = _lerp(a, b, (x + y) / (2 * (n - 1)))
    return small.resize((size, size), Image.BICUBIC).convert("RGBA")


def draw_icon(size: int = BASE) -> Image.Image:
    """品牌图标：希沃式绿底圆角方块 + 白色粗体 VX + 右下角三道声波弧。

    字形不是字体渲染的，是用折线画的 —— 换台机器、缺字体，出来的形状也一样；
    宽笔画 + 方头端点正是「EN」那种几何粗体的样子。
    """
    s = size * SUPERSAMPLE
    canvas = Image.new("RGBA", (s, s), (0, 0, 0, 0))

    # 1) 圆角方块底（对角渐变），四角保持透明
    plate = _diag_gradient(s, BG_TOP, BG_BOTTOM)
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.22), fill=255)
    canvas.paste(plate, (0, 0), mask)

    draw = ImageDraw.Draw(canvas)

    # 2) 白色 VX：两个字一组居中，笔画宽度 0.10s，字高 0.365s
    stroke = int(s * 0.10)
    top = s * 0.315
    bot = top + s * 0.365
    half = s * 0.048                       # 两字之间的空当
    letter = s * 0.268                     # 单字宽度
    group = letter * 2 + half
    x0 = (s - group) / 2
    vx0, vx1 = x0, x0 + letter
    xx0, xx1 = x0 + letter + half, x0 + group

    white = (*GLYPH, 255)
    # V：一条三点折线，joint="curve" 让底部拐角是圆的
    draw.line([(vx0 + stroke / 2, top), ((vx0 + vx1) / 2, bot), (vx1 - stroke / 2, top)],
              fill=white, width=stroke, joint="curve")
    # X：两条对角，端点方头
    draw.line([(xx0 + stroke / 2, top), (xx1 - stroke / 2, bot)], fill=white, width=stroke)
    draw.line([(xx0 + stroke / 2, bot), (xx1 - stroke / 2, top)], fill=white, width=stroke)

    # 3) 右下角三道声波弧：替代「希沃白板」那个 +，表示这是语音
    cx, cy = s * 0.855, s * 0.845
    arc_w = max(2, int(s * 0.026))
    for i, r in enumerate((0.052, 0.090, 0.128)):
        rr = s * r
        draw.arc([cx - rr, cy - rr, cx + rr, cy + rr], start=200, end=340,
                 fill=(*GLYPH, 255 - i * 18), width=arc_w)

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
