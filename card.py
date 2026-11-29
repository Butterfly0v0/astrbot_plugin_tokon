"""Compose the Tokon player card from puddle.farm artwork."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from io import BytesIO
from typing import Optional

from PIL import Image, ImageChops, ImageDraw, ImageFont

_BASE_W, _BASE_H = 760, 452
H = 1080
_SCALE = H / _BASE_H
W = round(_BASE_W * _SCALE)


def _u(value: float) -> int:
    return int(round(value * _SCALE))


def beijing_now() -> str:
    moment = datetime.now(timezone(timedelta(hours=8)))
    return (
        f"{moment.month}月{moment.day}日 "
        f"{moment.hour:02d}:{moment.minute:02d}:{moment.second:02d}"
    )


# puddle.farm/tokon 的 arena 浅色主题。
BG = (244, 239, 228, 255)
HERO = (231, 217, 184, 255)
PANEL = (255, 253, 247, 255)
CREAM = (255, 253, 247, 255)
INK = (23, 25, 29, 255)
TEXT = INK
MUTED = (100, 96, 91, 255)
GOLD = (207, 43, 52, 255)
LINE = (37, 38, 41, 255)
CHIP = PANEL
WIN = (24, 117, 69, 255)
LOSS = (195, 39, 50, 255)
ZEBRA = (245, 240, 229, 255)
TRACK = (227, 218, 200, 255)

_FONT_DIR = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
_YAHEI_BD = os.path.join(_FONT_DIR, "msyhbd.ttc")
_YAHEI = os.path.join(_FONT_DIR, "msyh.ttc")
_SEGOE_BD = os.path.join(_FONT_DIR, "segoeuib.ttf")
_SEGOE = os.path.join(_FONT_DIR, "segoeui.ttf")
_MALGUN_BD = os.path.join(_FONT_DIR, "malgunbd.ttf")
_MALGUN = os.path.join(_FONT_DIR, "malgun.ttf")


@dataclass
class CardData:
    name: str
    platform: str
    rank: str
    team: str
    rating: str
    global_rank: str
    win_rate: str
    wins: str
    losses: str
    matches: str
    period: str
    unit: str = "评分"
    updated: str = ""
    art: Optional[Image.Image] = None
    rank_icon: Optional[Image.Image] = None
    portraits: list[Image.Image] = field(default_factory=list)


def open_image(data: bytes) -> Image.Image:
    with Image.open(BytesIO(data)) as image:
        return image.convert("RGBA")


def _font(size: int, *paths: str) -> ImageFont.ImageFont:
    for path in paths:
        if path and os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _text_size(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> tuple[int, int]:
    box = draw.textbbox((0, 0), text, font=font)
    return box[2] - box[0], box[3] - box[1]


def _fit_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    start: int,
    minimum: int,
    *paths: str,
) -> ImageFont.ImageFont:
    size = start
    font = _font(size, *paths)
    while size > minimum and _text_size(draw, text, font)[0] > max_width:
        size -= 2
        font = _font(size, *paths)
    return font


def _has_hangul(text: str) -> bool:
    return any("\uac00" <= ch <= "\ud7a3" for ch in text)


def _font_paths(text: str, bold: bool) -> tuple[str, ...]:
    if _has_hangul(text):
        if bold:
            return (_MALGUN_BD, _MALGUN, _YAHEI_BD, _YAHEI, _SEGOE_BD)
        return (_MALGUN, _MALGUN_BD, _YAHEI, _SEGOE)
    if any(ord(ch) > 127 for ch in text):
        return (_YAHEI_BD, _YAHEI, _SEGOE_BD) if bold else (_YAHEI, _SEGOE)
    return (_SEGOE_BD, _YAHEI_BD, _SEGOE) if bold else (_SEGOE, _YAHEI)


def font_for(size: int, text: str, *, bold: bool = False) -> ImageFont.ImageFont:
    return _font(size, *_font_paths(text, bold))


def _name_fonts(name: str) -> tuple[str, ...]:
    return _font_paths(name, True)


def _paste(base: Image.Image, image: Image.Image, xy: tuple[int, int]) -> None:
    x, y = xy
    src_x = max(0, -x)
    src_y = max(0, -y)
    dest_x = max(0, x)
    dest_y = max(0, y)
    width = min(image.width - src_x, base.width - dest_x)
    height = min(image.height - src_y, base.height - dest_y)
    if width <= 0 or height <= 0:
        return
    piece = image.crop((src_x, src_y, src_x + width, src_y + height))
    base.alpha_composite(piece, (dest_x, dest_y))


def _content_box(image: Image.Image, threshold: int = 40) -> tuple[int, int, int, int]:
    alpha = image.getchannel("A")
    sample_w = 240
    sample_h = max(1, round(image.height * sample_w / image.width))
    sample = alpha.resize((sample_w, sample_h), Image.Resampling.BOX)
    pixels = sample.load()
    min_count = max(2, round(sample_w * 0.012))
    rows = [sum(pixels[x, y] > threshold for x in range(sample_w)) for y in range(sample_h)]
    cols = [sum(pixels[x, y] > threshold for y in range(sample_h)) for x in range(sample_w)]
    ys = [index for index, count in enumerate(rows) if count >= min_count]
    xs = [index for index, count in enumerate(cols) if count >= min_count]
    if not xs or not ys:
        return (0, 0, image.width, image.height)
    pad_x = max(2, round(image.width * 0.008))
    pad_y = max(2, round(image.height * 0.008))
    left = max(0, round(xs[0] * image.width / sample_w) - pad_x)
    top = max(0, round(ys[0] * image.height / sample_h) - pad_y)
    right = min(image.width, round((xs[-1] + 1) * image.width / sample_w) + pad_x)
    bottom = min(image.height, round((ys[-1] + 1) * image.height / sample_h) + pad_y)
    return (left, top, right, bottom)


def _place_art(base: Image.Image, art: Image.Image) -> None:
    image = art.convert("RGBA")
    left, top, right, bottom = _content_box(image)
    content_w = max(1, right - left)
    content_h = max(1, bottom - top)
    pad_top = _u(14)
    pad_bottom = _u(8)
    pad_right = _u(12)
    max_w = max(1, W - pad_right)
    max_h = max(1, H - pad_top - pad_bottom)
    scale = min(max_w / content_w, max_h / content_h)
    resized = image.resize(
        (max(1, round(image.width * scale)), max(1, round(image.height * scale))),
        Image.Resampling.LANCZOS,
    )
    content_right = round(right * scale)
    content_top = round(top * scale)
    content_bottom = round(bottom * scale)
    x = W - pad_right - content_right
    y = H - pad_bottom - content_bottom
    if y + content_top < pad_top:
        y = pad_top - content_top
    shade = Image.new("RGBA", resized.size, INK[:3] + (0,))
    shade.putalpha(resized.getchannel("A").point(lambda value: int(value * 0.22)))
    _paste(base, shade, (x + _u(8), y + _u(9)))
    _paste(base, resized, (x, y))


def _left_scrim(
    base: Image.Image,
    solid_until: int,
    clear_at: int,
    color: tuple[int, int, int],
    max_alpha: int = 255,
) -> None:
    width, height = base.size
    row = Image.new("L", (width, 1), 0)
    pixels = row.load()
    span = max(clear_at - solid_until, 1)
    for x in range(width):
        if x <= solid_until:
            pixels[x, 0] = max_alpha
        elif x >= clear_at:
            pixels[x, 0] = 0
        else:
            t = (x - solid_until) / span
            t = t * t * (3 - 2 * t)
            pixels[x, 0] = int(max_alpha * (1 - t))
    mask = row.resize((width, height))
    veil = Image.new("RGBA", base.size, color + (255,))
    veil.putalpha(mask)
    base.alpha_composite(veil)


def _aa_disc(size: int, inset: int = 0, samples: int = 4) -> Image.Image:
    big = max(1, size * samples)
    pad = max(0, inset) * samples
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).ellipse((pad, pad, big - 1 - pad, big - 1 - pad), fill=255)
    return mask.resize((size, size), Image.Resampling.LANCZOS)


def _aa_ring(size: int, width: int, color: tuple[int, int, int, int], samples: int = 4) -> Image.Image:
    big = max(1, size * samples)
    stroke = max(samples, width * samples)
    outer_mask = Image.new("L", (big, big), 0)
    inner_mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(outer_mask).ellipse((0, 0, big - 1, big - 1), fill=255)
    ImageDraw.Draw(inner_mask).ellipse(
        (stroke, stroke, big - 1 - stroke, big - 1 - stroke),
        fill=255,
    )
    ring_mask = ImageChops.subtract(outer_mask, inner_mask).resize((size, size), Image.Resampling.LANCZOS)
    ring = Image.new("RGBA", (size, size), color[:3] + (0,))
    ring.putalpha(ring_mask)
    return ring


def _contain(image: Image.Image, box: int) -> Image.Image:
    image = image.convert("RGBA")
    scale = min(box / image.width, box / image.height)
    size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
    return image.resize(size, Image.Resampling.LANCZOS)


def _circle(image: Image.Image, size: int) -> Image.Image:
    icon = image.resize((size, size), Image.Resampling.LANCZOS)
    ring_w = max(2, size // 16)
    mask = _aa_disc(size, inset=max(1, ring_w // 2))
    circled = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    circled.paste(icon, (0, 0), mask)
    circled.alpha_composite(_aa_ring(size, ring_w, INK))
    return circled


def _halftone(size: tuple[int, int], spacing: int, color: tuple[int, int, int], alpha: int) -> Image.Image:
    """Dots that fade in toward the right, matching the site hero mask."""
    width, height = size
    mask = Image.new("L", size, 0)
    pixels = mask.load()
    step = max(4, spacing)
    radius = 1
    for y in range(step // 2, height, step):
        for x in range(step // 2, width, step):
            tone = int(alpha * x / max(width - 1, 1))
            if tone <= 0:
                continue
            for dy in range(-radius, radius + 1):
                yy = y + dy
                if yy < 0 or yy >= height:
                    continue
                for dx in range(-radius, radius + 1):
                    if dx * dx + dy * dy > radius * radius:
                        continue
                    xx = x + dx
                    if 0 <= xx < width:
                        pixels[xx, yy] = max(pixels[xx, yy], tone)
    layer = Image.new("RGBA", size, color + (0,))
    layer.putalpha(mask)
    return layer


def _burst(canvas: Image.Image) -> None:
    size = _u(430)
    stroke = _u(36)
    ring = _aa_ring(size, stroke, GOLD)
    # skewX(-10deg). Extra width keeps the shifted left edge inside the image.
    skew = 0.176
    extra = int(round(size * skew)) + 2
    skewed = ring.transform(
        (size + extra, size),
        Image.Transform.AFFINE,
        (1, skew, -extra, 0, 1, 0),
        resample=Image.Resampling.BICUBIC,
    )
    _paste(canvas, skewed, (canvas.width - size + _u(30) - extra, -_u(46)))


def _aa_rounded_rect(
    size: tuple[int, int],
    radius: int,
    fill: tuple[int, int, int, int],
    outline: Optional[tuple[int, int, int, int]] = None,
    outline_width: int = 0,
    samples: int = 4,
) -> Image.Image:
    width, height = size
    big = (max(1, width * samples), max(1, height * samples))
    image = Image.new("RGBA", big, (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    radius_px = max(0, radius * samples)
    if outline and outline_width > 0:
        stroke = max(samples, outline_width * samples)
        draw.rounded_rectangle((0, 0, big[0] - 1, big[1] - 1), radius=radius_px, fill=outline)
        draw.rounded_rectangle(
            (stroke, stroke, big[0] - 1 - stroke, big[1] - 1 - stroke),
            radius=max(0, radius_px - stroke),
            fill=fill,
        )
    else:
        draw.rounded_rectangle((0, 0, big[0] - 1, big[1] - 1), radius=radius_px, fill=fill)
    return image.resize(size, Image.Resampling.LANCZOS)


def render_card(data: CardData, out_path: str) -> None:
    canvas_w = W if data.art is not None else _u(540)
    canvas = Image.new("RGBA", (canvas_w, H), HERO if data.art is not None else BG)
    canvas.alpha_composite(_halftone(canvas.size, _u(7), (121, 101, 74), 85))
    if data.art is not None:
        _burst(canvas)
        # Between the ring and the type. The figure stays above this veil.
        _left_scrim(canvas, _u(470), _u(700), HERO[:3], max_alpha=220)
        _place_art(canvas, data.art)

    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, _u(6), H), fill=GOLD)

    f_kicker = _font(_u(14), _SEGOE, _YAHEI)
    f_rating = _font(_u(42), _SEGOE_BD, _YAHEI_BD, _SEGOE)
    f_unit = _font(_u(16), _YAHEI, _SEGOE)
    f_stat = _font(_u(24), _SEGOE_BD, _YAHEI_BD, _SEGOE)
    f_label = _font(_u(14), _YAHEI, _SEGOE)
    f_small = _font(_u(16), _YAHEI, _SEGOE)

    x0 = _u(28)
    draw.text((x0, _u(16)), "MARVEL TOKON: FIGHTING SOULS", font=f_kicker, fill=MUTED)

    name = data.name or "Unknown"
    name_y = _u(42)
    f_name = _fit_font(draw, name, _u(330), _u(40), _u(22), *_name_fonts(name))
    draw.text((x0, name_y), name, font=f_name, fill=TEXT)
    if data.platform:
        pill = data.platform
        left, top, right, bottom = draw.textbbox((0, 0), pill, font=f_small)
        ink_w, ink_h = right - left, bottom - top
        pad_x, pad_y = _u(10), _u(5)
        pill_w, pill_h = ink_w + pad_x * 2, ink_h + pad_y * 2
        name_box = draw.textbbox((0, 0), name, font=f_name)
        px = x0 + name_box[2] + _u(12)
        py = name_y + (name_box[1] + name_box[3] - pill_h) // 2
        if px + pill_w <= _u(470):
            _paste(canvas, _aa_rounded_rect((pill_w, pill_h), 0, INK), (px, py))
            draw.text((px + pad_x - left, py + pad_y - top), pill, font=f_small, fill=CREAM)

    rank_y = _u(108)
    text_x = x0
    if data.rank_icon is not None:
        icon = _contain(data.rank_icon, _u(84))
        icon_y = rank_y + max(0, (_u(78) - icon.height) // 2)
        _paste(canvas, icon, (x0 - _u(4), icon_y))
        text_x = x0 + icon.width + _u(12)
    rank_text = data.rank or "—"
    team_text = data.team or "—"
    text_max = max(_u(160), _u(450) - text_x)
    f_rank = _fit_font(draw, rank_text, text_max, _u(22), _u(14), _YAHEI_BD, _YAHEI, _SEGOE_BD)
    f_team = _fit_font(draw, team_text, text_max, _u(16), _u(11), _YAHEI, _SEGOE)
    draw.text((text_x, rank_y + _u(12)), rank_text, font=f_rank, fill=GOLD)
    draw.text((text_x, rank_y + _u(42)), team_text, font=f_team, fill=TEXT)

    rating_y = _u(198)
    rating_text = data.rating or "—"
    draw.text((x0, rating_y), rating_text, font=f_rating, fill=TEXT)
    rating_w, _ = _text_size(draw, rating_text, f_rating)
    if data.unit and rating_text != "—":
        draw.text((x0 + rating_w + _u(10), rating_y + _u(22)), data.unit, font=f_unit, fill=MUTED)

    rate_known = bool(data.win_rate) and data.win_rate != "—"
    chips = [
        (data.global_rank or "—", "全球排名", GOLD),
        (data.win_rate or "—", "胜率", WIN if rate_known else MUTED),
        (data.matches or "—", "对局", TEXT),
    ]
    chip_y = _u(258)
    chip_w, chip_h = _u(152), _u(68)
    gap = _u(10)
    for index, (value, label, color) in enumerate(chips):
        x = x0 + index * (chip_w + gap)
        _paste(
            canvas,
            _aa_rounded_rect((chip_w, chip_h), _u(2), (23, 25, 29, 28)),
            (x + _u(4), chip_y + _u(4)),
        )
        _paste(
            canvas,
            _aa_rounded_rect(
                (chip_w, chip_h),
                _u(2),
                CHIP,
                outline=LINE,
                outline_width=max(1, _u(2)),
            ),
            (x, chip_y),
        )
        value_font = _fit_font(draw, value, chip_w - _u(20), _u(24), _u(16), _SEGOE_BD, _YAHEI_BD)
        draw.text((x + _u(12), chip_y + _u(8)), value, font=value_font, fill=color)
        draw.text((x + _u(12), chip_y + _u(38)), label, font=f_label, fill=MUTED)

    record_y = _u(342)
    cursor = x0
    if data.wins and data.losses:
        win_label = f"{data.wins}胜"
        draw.text((cursor, record_y), win_label, font=f_small, fill=WIN)
        cursor += _text_size(draw, win_label, f_small)[0] + _u(6)
        draw.text((cursor, record_y), "/", font=f_small, fill=MUTED)
        cursor += _text_size(draw, "/", f_small)[0] + _u(6)
        loss_label = f"{data.losses}负"
        draw.text((cursor, record_y), loss_label, font=f_small, fill=LOSS)
        cursor += _text_size(draw, loss_label, f_small)[0] + _u(12)
    if data.period:
        draw.text((cursor, record_y), data.period, font=f_small, fill=MUTED)

    if data.portraits:
        other_y = _u(376)
        label = "队伍"
        draw.text((x0, other_y + _u(6)), label, font=f_label, fill=MUTED)
        label_w, _ = _text_size(draw, label, f_label)
        icon_size = _u(32)
        icon_x = x0 + label_w + _u(10)
        for portrait in data.portraits[:4]:
            if icon_x + icon_size > _u(500):
                break
            _paste(canvas, _circle(portrait, icon_size), (icon_x, other_y))
            icon_x += icon_size + _u(6)

    foot_font = _font(_u(13), _YAHEI, _SEGOE)
    foot = f"数据更新 {data.updated}" if data.updated else "puddle.farm/tokon"
    draw.text((x0, H - _u(26)), foot, font=foot_font, fill=MUTED)
    cursor = x0 + _text_size(draw, foot, foot_font)[0] + _u(18)
    if data.updated:
        credit = "puddle.farm/tokon"
        draw.text((cursor, H - _u(26)), credit, font=foot_font, fill=MUTED)
        cursor += _text_size(draw, credit, foot_font)[0] + _u(18)
    # 秒数让每次生成的像素都不同，避免 QQ 把同一张图当成之前那张。
    draw.text((cursor, H - _u(26)), f"查询 {beijing_now()}", font=foot_font, fill=MUTED)

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    rgb = Image.new("RGB", canvas.size, BG[:3])
    rgb.paste(canvas, mask=canvas.getchannel("A"))
    rgb.save(out_path, "PNG", optimize=True)
