"""生成 MSIX 需要的全部图标尺寸，外加 exe 用的 .ico。

两种来源，按顺序取：

1. `assets/store/icon-1024.png`（可选）—— 想换成自己的品牌图就放这里，脚本优先用它
2. 都没有就用代码画（纯 Pillow）：希沃产品页那种斜置绿卡 + 白色 Voice + 右下三个白点

代码画出来的好处是仓库里不用放二进制：clone 下来跑一次脚本就有全部图标，
卡片用遮罩+一次旋转画，四角透明；字走本机粗体字体表（缺字体时退到内置字体，形状会变一点）。

    python packaging/make_assets.py

输出落到 `packaging/msix/Assets/`，`build-msix.ps1` 会整块装进包。MSIX 对每个
视觉元素都有固定尺寸要求，缺一张 MakeAppx 就报错，所以这里一次生成齐。
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "assets" / "store" / "icon-1024.png"
OUT = ROOT / "packaging" / "msix" / "Assets"

BASE = 1024          # 母图边长
SUPERSAMPLE = 2      # 先画大再缩小，边缘才不毛

# 造型跟着希沃自家产品页那一排走（希沃白板5 的 EN、希沃授课助手的 Link）：
# 一张略微倾斜的圆角卡片，右下露出第二层的边，上面一行纯白粗字，右下角一个小记号。
# 所以这里是：斜置绿卡 + 白色 Voice + 右下三个白点（语音）。
CARD_TOP = (43, 212, 105)      # 卡片渐变：上亮绿
CARD_BOT = (10, 150, 62)       # 下深绿
LAYER_TOP = (32, 190, 92)      # 底下那层的边（比主卡深一档）
LAYER_BOT = (8, 128, 52)
GLYPH = (255, 255, 255)

CARD_W = 0.80         # 相对边长：卡片宽
CARD_H = 0.68         # 卡片高
CARD_R = 0.19         # 圆角（相对卡片高）
CARD_ANGLE = 7        # 倾斜角，逆时针为正；希沃那排大约 5~8 度
WORD = "Voice"        # 卡片上印的字

PLATE_TOP = (8, 46, 26)       # 宽版/启动图的深绿底
PLATE_BOTTOM = (4, 22, 13)

# 字形要粗、要几何，但各机器字体不同 —— 按这个顺序找，找不到就退到 PIL 默认字体。
_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/lato/Lato-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
)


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


def _load_word_font(px: int):
    """按候选表找一款粗体；都没有就用 PIL 内置字体（字会小，但不崩）。"""
    for path in _FONT_CANDIDATES:
        try:
            return ImageFont.truetype(path, px)
        except Exception:
            continue
    return ImageFont.load_default()


def _card(s: int, w: float, h: float, radius: float,
          top: tuple[int, int, int], bottom: tuple[int, int, int],
          angle: float, dx: float = 0.0, dy: float = 0.0,
          word: str | None = None) -> Image.Image:
    """画一张（可选带字的）倾斜卡片，返回整幅大小的透明图层。

    角度与位移都在旋转前就位，最后整层旋转一次 —— 分几次转会把边缘切出细缝。
    """
    layer = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    box = [(s - w) / 2 + dx, (s - h) / 2 + dy, (s + w) / 2 + dx, (s + h) / 2 + dy]
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle(box, radius=radius, fill=255)
    layer.paste(_diag_gradient(s, top, bottom), (0, 0), mask)

    if word:
        draw = ImageDraw.Draw(layer)
        px = int(h * 0.345)
        font = _load_word_font(px)
        while font.getlength(word) > w * 0.76 and px > 8:
            px -= 2
            font = _load_word_font(px)
        cx = (box[0] + box[2]) / 2
        cy = (box[1] + box[3]) / 2 - h * 0.02
        draw.text((cx, cy), word, font=font, fill=(*GLYPH, 255), anchor="mm")

        # 右下角三个白点，越往右越大：希沃卡片右下那个小记号的等价物
        r = s * 0.017
        bx = box[2] - s * 0.098
        by = box[3] - s * 0.072
        for i in range(3):
            rr = r * (1 - 0.22 * i)
            draw.ellipse([bx - i * s * 0.036 - rr, by - rr,
                          bx - i * s * 0.036 + rr, by + rr], fill=(*GLYPH, 240))

    return layer.rotate(angle, resample=Image.BICUBIC, center=(s / 2, s / 2))


def draw_icon(size: int = BASE) -> Image.Image:
    """品牌图标：希沃产品页那排的样子 —— 斜置的圆角卡片，卡面印白色粗字。

    卡片斜 7°（逆时针，右侧抬高），底下再垫一层同形卡片往右下错开一点，
    露出那圈边缘；右下角三个白点是「希沃卡片上那个小记号」的等价物。
    和「希沃白板 EN」「授课助手 Link」「视频展台 Camera」是同一套视觉。
    """
    s = size * SUPERSAMPLE
    canvas = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    w, h = s * CARD_W, s * CARD_H
    radius = h * CARD_R

    canvas.alpha_composite(_card(s, w, h, radius, LAYER_TOP, LAYER_BOT, CARD_ANGLE,
                                 dx=s * 0.034, dy=s * 0.027))
    canvas.alpha_composite(_card(s, w, h, radius, CARD_TOP, CARD_BOT, CARD_ANGLE,
                                 word=WORD))
    return canvas.resize((size, size), Image.LANCZOS)


def load_master() -> Image.Image:
    """优先用自备品牌图；没有就用代码画的。

    裁掉透明外边距（免得图标显小），再补成正方形 —— 斜卡片的 bbox 不是正方，
    不补的话缩到 44×44 会被横向拉扁。最后留 4% 边距，贴边太满在任务栏里很挤。
    """
    if SRC.exists():
        with Image.open(SRC) as im:
            master = im.convert("RGBA")
    else:
        master = draw_icon()
    bbox = master.getchannel("A").getbbox()
    if bbox:
        master = master.crop(bbox)
    side = max(master.size)
    square_canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square_canvas.alpha_composite(
        master, ((side - master.width) // 2, (side - master.height) // 2))
    pad = max(1, int(side * 0.04))
    framed = Image.new("RGBA", (side + pad * 2, side + pad * 2), (0, 0, 0, 0))
    framed.alpha_composite(square_canvas, (pad, pad))
    return framed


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
