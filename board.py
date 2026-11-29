"""Leaderboard and position win-rate images."""

from __future__ import annotations

import importlib.util
import os
import sys
from typing import Optional

from PIL import Image, ImageDraw

_DIR = os.path.dirname(os.path.abspath(__file__))


def _load_card():
    """Load this plugin's card.py from disk.

    A leftover module in this process would keep the previous card.py after
    a plugin update. Always execute the file next to this module.
    """
    path = os.path.join(_DIR, "card.py")
    full_name = "astrbot_plugin_tokon.card"
    spec = importlib.util.spec_from_file_location(full_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载资料卡模块: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[full_name] = module
    spec.loader.exec_module(module)
    return module


_card = _load_card()
BG = _card.BG
GOLD = _card.GOLD
LOSS = _card.LOSS
MUTED = _card.MUTED
TEXT = _card.TEXT
WIN = _card.WIN
ZEBRA = _card.ZEBRA
TRACK = _card.TRACK
_SEGOE = _card._SEGOE
_SEGOE_BD = _card._SEGOE_BD
_YAHEI = _card._YAHEI
_YAHEI_BD = _card._YAHEI_BD
_circle = _card._circle
_contain = _card._contain
_font = _card._font
_paste = _card._paste
_text_size = _card._text_size
font_for = _card.font_for
beijing_now = _card.beijing_now

_SCALE = 2


def _p(value: float) -> int:
    return int(round(value * _SCALE))


_WIDTH = _p(920)


def _ellipsis(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> str:
    if _text_size(draw, text, font)[0] <= max_width:
        return text
    trimmed = text
    while trimmed and _text_size(draw, trimmed + "…", font)[0] > max_width:
        trimmed = trimmed[:-1]
    return (trimmed + "…") if trimmed else "…"


def _rate_color(rate: str) -> tuple[int, int, int, int]:
    try:
        value = float(rate.replace("%", "").replace(",", "").strip())
    except ValueError:
        return TEXT
    if value >= 53:
        return WIN
    if value <= 47:
        return LOSS
    return TEXT


def _prepare(width: int, height: int) -> Image.Image:
    return Image.new("RGBA", (width, height), BG)


def _finish(canvas: Image.Image, out_path: str) -> None:
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    rgb = Image.new("RGB", canvas.size, BG[:3])
    rgb.paste(canvas, mask=canvas.getchannel("A"))
    rgb.save(out_path, "PNG", optimize=True)


def _header(canvas: Image.Image, title: str, subtitle: str) -> int:
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, _p(5), canvas.height), fill=GOLD)
    kicker_font = _font(_p(13), _SEGOE, _YAHEI)
    title_font = _font(_p(28), _YAHEI_BD, _SEGOE_BD)
    sub_font = _font(_p(15), _YAHEI, _SEGOE)
    x = _p(28)
    draw.text((x, _p(18)), "MARVEL TOKON: FIGHTING SOULS", font=kicker_font, fill=MUTED)
    draw.text((x, _p(42)), title, font=title_font, fill=TEXT)
    draw.text((x, _p(82)), subtitle, font=sub_font, fill=GOLD)
    return _p(118)


def _footer(canvas: Image.Image, y: int, updated: str = "", queried: str = "") -> None:
    draw = ImageDraw.Draw(canvas)
    font = _font(_p(12), _YAHEI, _SEGOE)
    if updated:
        draw.text((_p(28), y), f"数据更新 {updated}", font=font, fill=MUTED)
        credit = "puddle.farm/tokon"
        credit_w = _text_size(draw, credit, font)[0]
        draw.text((_WIDTH - _p(28) - credit_w, y), credit, font=font, fill=MUTED)
    else:
        draw.text((_p(28), y), "puddle.farm/tokon", font=font, fill=MUTED)
    if queried:
        draw.text((_p(28), y + _p(18)), f"查询 {queried}", font=font, fill=MUTED)


def render_leaderboard(
    rows: list,
    out_path: str,
    title: str,
    subtitle: str,
    portraits: dict[str, Image.Image],
    rank_icons: dict[str, Image.Image],
    character_zh=None,
    rank_zh=None,
    updated: str = "",
) -> None:
    row_h = _p(58)
    height = _p(118) + row_h * max(1, len(rows)) + _p(42)
    canvas = _prepare(_WIDTH, height)
    y = _header(canvas, title, subtitle)
    draw = ImageDraw.Draw(canvas)
    body_font = _font(_p(14), _YAHEI, _SEGOE)
    small_font = _font(_p(12), _YAHEI, _SEGOE)
    pos_font = _font(_p(18), _SEGOE_BD, _YAHEI_BD)
    score_font = _font(_p(16), _YAHEI_BD, _SEGOE_BD)
    icon = _p(32)
    for index, row in enumerate(rows):
        if index % 2 == 0:
            draw.rectangle((_p(16), y, _WIDTH - _p(16), y + row_h - _p(6)), fill=ZEBRA)
        pos_color = GOLD if row.position <= 3 else TEXT
        draw.text((_p(24), y + _p(14)), str(row.position), font=pos_font, fill=pos_color)
        name_font = font_for(_p(16), row.name or "", bold=True)
        name = _ellipsis(draw, row.name or "—", name_font, _p(168))
        draw.text((_p(70), y + _p(8)), name, font=name_font, fill=TEXT)
        if row.platform:
            draw.text((_p(70), y + _p(30)), row.platform, font=small_font, fill=MUTED)
        portrait_x = _p(250)
        for member in row.members[:4]:
            portrait = portraits.get(member.portrait_url)
            if portrait is not None:
                _paste(canvas, _circle(portrait, icon), (portrait_x, y + _p(10)))
            portrait_x += icon + _p(4)
        rank_name = rank_zh(row.rank) if rank_zh else row.rank
        rank_icon = rank_icons.get(row.rank_icon_url)
        rank_x = _p(430)
        if rank_icon is not None:
            fitted = _contain(rank_icon, icon)
            _paste(canvas, fitted, (rank_x, y + _p(10) + (icon - fitted.height) // 2))
            rank_x += fitted.width + _p(8)
        draw.text(
            (rank_x, y + _p(16)),
            _ellipsis(draw, rank_name or "—", body_font, _p(150)),
            font=body_font,
            fill=GOLD,
        )
        score = row.score or "—"
        score_w = _text_size(draw, score, score_font)[0]
        draw.text((_WIDTH - _p(28) - score_w, y + _p(8)), score, font=score_font, fill=TEXT)
        unit = row.score_unit or ""
        if unit:
            unit_w = _text_size(draw, unit, small_font)[0]
            draw.text((_WIDTH - _p(28) - unit_w, y + _p(30)), unit, font=small_font, fill=MUTED)
        y += row_h
    _footer(canvas, y + _p(4), updated)
    _finish(canvas, out_path)


def render_position_board(
    rows: list,
    out_path: str,
    title: str,
    subtitle: str,
    portraits: dict[str, Image.Image],
    role_labels: tuple[str, ...],
    character_zh=None,
    color_rates: bool = True,
    updated: str = "",
) -> None:
    row_h = _p(48)
    height = _p(118) + _p(28) + row_h * max(1, len(rows)) + _p(42)
    canvas = _prepare(_WIDTH, height)
    y = _header(canvas, title, subtitle)
    draw = ImageDraw.Draw(canvas)
    head_font = _font(_p(13), _YAHEI, _SEGOE)
    name_font = _font(_p(15), _YAHEI, _SEGOE)
    rate_font = _font(_p(15), _YAHEI_BD, _SEGOE_BD)
    icon = _p(30)
    columns = (_p(300), _p(450), _p(600), _p(750))
    for label, column in zip(role_labels, columns):
        draw.text((column, y), label, font=head_font, fill=MUTED)
    y += _p(28)
    for index, row in enumerate(rows):
        if index % 2 == 0:
            draw.rectangle((_p(16), y, _WIDTH - _p(16), y + row_h - _p(4)), fill=ZEBRA)
        portrait = portraits.get(row.portrait_url)
        text_x = _p(28)
        if portrait is not None:
            _paste(canvas, _circle(portrait, icon), (_p(24), y + _p(6)))
            text_x = _p(62)
        label = character_zh(row.character) if character_zh else row.character
        draw.text(
            (text_x, y + _p(12)),
            _ellipsis(draw, label or "—", name_font, _p(200)),
            font=name_font,
            fill=TEXT,
        )
        for cell, column in zip(row.cells, columns):
            rate = cell.win_rate or "—"
            ink = _rate_color(rate) if color_rates else TEXT
            draw.text((column, y + _p(12)), rate, font=rate_font, fill=ink)
        y += row_h
    _footer(canvas, y + _p(4), updated)
    _finish(canvas, out_path)


def render_character_rates(
    row,
    out_path: str,
    title: str,
    subtitle: str,
    portrait: Optional[Image.Image],
    role_labels: tuple[str, ...],
    updated: str = "",
) -> None:
    row_h = _p(64)
    height = _p(118) + row_h * max(1, len(role_labels)) + _p(42)
    canvas = _prepare(_WIDTH, height)
    y = _header(canvas, title, subtitle)
    draw = ImageDraw.Draw(canvas)
    name_font = _font(_p(18), _YAHEI_BD, _SEGOE_BD)
    rate_font = _font(_p(20), _YAHEI_BD, _SEGOE_BD)
    small_font = _font(_p(13), _YAHEI, _SEGOE)
    icon = _p(40)
    bar_w = _p(220)
    for index, (label, cell) in enumerate(zip(role_labels, row.cells)):
        if index % 2 == 0:
            draw.rectangle((_p(16), y, _WIDTH - _p(16), y + row_h - _p(6)), fill=ZEBRA)
        text_x = _p(28)
        if portrait is not None:
            _paste(canvas, _circle(portrait, icon), (_p(24), y + _p(8)))
            text_x = _p(76)
        draw.text((text_x, y + _p(16)), label, font=name_font, fill=TEXT)
        rate = cell.win_rate or "—"
        try:
            value = float(rate.replace("%", "").replace(",", "").strip())
        except ValueError:
            value = 0
        bar_x = _p(250)
        bar_y = y + _p(24)
        draw.rounded_rectangle(
            (bar_x, bar_y, bar_x + bar_w, bar_y + _p(12)),
            radius=_p(6),
            fill=TRACK,
        )
        fill_w = max(0, min(bar_w, int(bar_w * value / 100)))
        if fill_w > 0:
            draw.rounded_rectangle(
                (bar_x, bar_y, bar_x + fill_w, bar_y + _p(12)),
                radius=_p(6),
                fill=_rate_color(rate),
            )
        draw.text((bar_x + bar_w + _p(16), y + _p(14)), rate, font=rate_font, fill=_rate_color(rate))
        if cell.wins and cell.matches:
            detail = f"{cell.wins}胜 / {cell.matches}场"
            detail_w = _text_size(draw, detail, small_font)[0]
            draw.text((_WIDTH - _p(28) - detail_w, y + _p(20)), detail, font=small_font, fill=MUTED)
        y += row_h
    _footer(canvas, y + _p(4), updated)
    _finish(canvas, out_path)


def _share_value(share: str) -> float:
    try:
        return float(share.replace("%", "").replace(",", "").strip())
    except ValueError:
        return 0.0


def _result_color(result: str) -> tuple[int, int, int, int]:
    if result == "win":
        return WIN
    if result == "loss":
        return LOSS
    return TEXT


def _delta_color(delta: str, result: str) -> tuple[int, int, int, int]:
    if not delta or delta == "—":
        return MUTED
    if delta.startswith("+"):
        return WIN
    if delta[:1] in {"-", "−", "–"}:
        return LOSS
    return _result_color(result)


def _team_icons(
    canvas: Image.Image,
    members: list,
    portraits: dict[str, Image.Image],
    x: int,
    y: int,
    size: int,
) -> int:
    for member in members[:4]:
        portrait = portraits.get(member.portrait_url)
        if portrait is not None:
            _paste(canvas, _circle(portrait, size), (x, y))
        x += size + _p(2)
    return x


def render_usage(
    rows: list,
    out_path: str,
    title: str,
    subtitle: str,
    portraits: dict[str, Image.Image],
    character_zh=None,
    updated: str = "",
) -> None:
    row_h = _p(44)
    height = _p(118) + row_h * max(1, len(rows)) + _p(42)
    canvas = _prepare(_WIDTH, height)
    y = _header(canvas, title, subtitle)
    draw = ImageDraw.Draw(canvas)
    name_font = _font(_p(16), _YAHEI, _SEGOE)
    rate_font = _font(_p(16), _YAHEI_BD, _SEGOE_BD)
    small_font = _font(_p(13), _YAHEI, _SEGOE)
    icon = _p(32)
    bar_w = _p(180)
    peak = max((_share_value(row.share) for row in rows), default=0.0)
    for index, row in enumerate(rows):
        if index % 2 == 0:
            draw.rectangle((_p(16), y, _WIDTH - _p(16), y + row_h - _p(4)), fill=ZEBRA)
        portrait = portraits.get(row.portrait_url)
        text_x = _p(28)
        if portrait is not None:
            _paste(canvas, _circle(portrait, icon), (_p(24), y + _p(4)))
            text_x = _p(64)
        label = character_zh(row.character) if character_zh else row.character
        draw.text(
            (text_x, y + _p(10)),
            _ellipsis(draw, label or "—", name_font, _p(180)),
            font=name_font,
            fill=TEXT,
        )
        bar_x = _p(280)
        bar_y = y + _p(16)
        draw.rounded_rectangle(
            (bar_x, bar_y, bar_x + bar_w, bar_y + _p(10)),
            radius=_p(5),
            fill=TRACK,
        )
        if peak > 0:
            fill_w = max(0, min(bar_w, int(bar_w * _share_value(row.share) / peak)))
            if fill_w > 0:
                draw.rounded_rectangle(
                    (bar_x, bar_y, bar_x + fill_w, bar_y + _p(10)),
                    radius=_p(5),
                    fill=GOLD,
                )
        share = row.share or "—"
        draw.text((bar_x + bar_w + _p(12), y + _p(8)), share, font=rate_font, fill=TEXT)
        detail = row.sample or ""
        if detail:
            detail_w = _text_size(draw, detail, small_font)[0]
            draw.text((_WIDTH - _p(28) - detail_w, y + _p(12)), detail, font=small_font, fill=MUTED)
        y += row_h
    _footer(canvas, y + _p(4), updated)
    _finish(canvas, out_path)


def render_compositions(
    rows: list,
    out_path: str,
    title: str,
    subtitle: str,
    portraits: dict[str, Image.Image],
    updated: str = "",
) -> None:
    row_h = _p(48)
    height = _p(118) + row_h * max(1, len(rows)) + _p(42)
    canvas = _prepare(_WIDTH, height)
    y = _header(canvas, title, subtitle)
    draw = ImageDraw.Draw(canvas)
    rank_font = _font(_p(16), _SEGOE_BD, _YAHEI_BD)
    rate_font = _font(_p(16), _YAHEI_BD, _SEGOE_BD)
    small_font = _font(_p(13), _YAHEI, _SEGOE)
    icon = _p(32)
    for index, row in enumerate(rows):
        if index % 2 == 0:
            draw.rectangle((_p(16), y, _WIDTH - _p(16), y + row_h - _p(4)), fill=ZEBRA)
        rank = str(row.rank or index + 1)
        rank_color = GOLD if rank.isdigit() and int(rank) <= 3 else TEXT
        draw.text((_p(24), y + _p(12)), rank, font=rank_font, fill=rank_color)
        _team_icons(canvas, row.members, portraits, _p(70), y + _p(6), icon)
        share = row.share or "—"
        draw.text((_p(250), y + _p(12)), share, font=rate_font, fill=TEXT)
        detail = row.sample or ""
        if detail:
            detail_w = _text_size(draw, detail, small_font)[0]
            draw.text((_WIDTH - _p(28) - detail_w, y + _p(14)), detail, font=small_font, fill=MUTED)
        y += row_h
    _footer(canvas, y + _p(4), updated)
    _finish(canvas, out_path)


def render_recent(
    rows: list,
    out_path: str,
    title: str,
    subtitle: str,
    portraits: dict[str, Image.Image],
    rank_icons: dict[str, Image.Image],
    updated: str = "",
) -> None:
    row_h = _p(62)
    height = _p(118) + row_h * max(1, len(rows)) + _p(60)
    canvas = _prepare(_WIDTH, height)
    y = _header(canvas, title, subtitle)
    draw = ImageDraw.Draw(canvas)
    time_font = _font(_p(13), _YAHEI, _SEGOE)
    small_font = _font(_p(12), _YAHEI, _SEGOE)
    score_font = _font(_p(16), _SEGOE_BD, _YAHEI_BD)
    icon = _p(26)
    for index, row in enumerate(rows):
        if index % 2 == 0:
            draw.rectangle((_p(16), y, _WIDTH - _p(16), y + row_h - _p(6)), fill=ZEBRA)
        played = (row.played_at or "").split(" ", 1)
        date = played[0] if played and played[0] else "—"
        clock = played[1] if len(played) > 1 else ""
        draw.text((_p(24), y + _p(10)), date, font=time_font, fill=MUTED)
        if clock:
            draw.text((_p(24), y + _p(32)), clock, font=time_font, fill=MUTED)
        name_font = font_for(_p(15), row.opponent or "", bold=True)
        name = _ellipsis(draw, row.opponent or "—", name_font, _p(150))
        draw.text((_p(130), y + _p(8)), name, font=name_font, fill=TEXT)
        if row.platform:
            draw.text((_p(130), y + _p(32)), row.platform, font=small_font, fill=MUTED)
        cursor = _team_icons(canvas, row.own_team, portraits, _p(300), y + _p(14), icon)
        if row.own_team and row.opponent_team:
            draw.text((cursor + _p(4), y + _p(18)), "vs", font=small_font, fill=MUTED)
            cursor += _p(28)
        _team_icons(canvas, row.opponent_team, portraits, cursor, y + _p(14), icon)
        rank_icon = rank_icons.get(row.rank_icon_url)
        rank_x = _p(690)
        if rank_icon is not None:
            fitted = _contain(rank_icon, icon)
            _paste(canvas, fitted, (rank_x, y + _p(14) + (icon - fitted.height) // 2))
        if row.opponent_rating:
            draw.text((rank_x + icon + _p(6), y + _p(18)), row.opponent_rating, font=small_font, fill=MUTED)
        score = row.score or "—"
        score_w = _text_size(draw, score, score_font)[0]
        draw.text((_p(820) - score_w, y + _p(18)), score, font=score_font, fill=_result_color(row.result))
        delta = row.delta or "—"
        delta_w = _text_size(draw, delta, score_font)[0]
        draw.text(
            (_WIDTH - _p(24) - delta_w, y + _p(18)),
            delta,
            font=score_font,
            fill=_delta_color(delta, row.result),
        )
        y += row_h
    _footer(canvas, y + _p(4), updated, beijing_now())
    _finish(canvas, out_path)
