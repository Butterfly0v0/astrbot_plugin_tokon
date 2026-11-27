"""Fetch and parse Tokon pages on puddle.farm.

Tokon data is rendered into the HTML of https://puddle.farm/tokon/.
There is no public JSON API for this game on that site.
"""

from __future__ import annotations

import asyncio
import html
import importlib.util
import logging
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import aiohttp


def _load_names():
    """Load this plugin's names.py by path.

    A bare ``import names`` stays in sys.modules across AstrBot reloads, so
    alias updates never reached the lookup that still held the old module.
    """
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "names.py")
    full_name = "astrbot_plugin_tokon.names"
    spec = importlib.util.spec_from_file_location(full_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载角色名表: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[full_name] = module
    spec.loader.exec_module(module)
    return module


_names = _load_names()
action_slug = _names.action_slug

logger = logging.getLogger("astrbot_plugin_tokon")

BASE_URL = "https://puddle.farm/tokon"
SITE_ORIGIN = "https://puddle.farm"
USER_AGENT = "ebifightclub-tokon-bot/0.1"

_PLAYER_HREF_RE = re.compile(r'href="/tokon/player/(\d+)"[^>]*>([^<]*)</a>', re.IGNORECASE)
_ROW_RE = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.IGNORECASE | re.DOTALL)
_TD_RE = re.compile(r"<td\b[^>]*>(.*?)</td>", re.IGNORECASE | re.DOTALL)
_IMG_RE = re.compile(r"<img\b([^>]*)>", re.IGNORECASE)
_LINK_RE = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.IGNORECASE | re.DOTALL)


class PuddleError(Exception):
    """Failure the chat can show directly."""


@dataclass
class CharacterSlot:
    name: str
    portrait_url: str
    character_id: str = ""


@dataclass
class Composition:
    key: str
    members: list[CharacterSlot]
    games: str
    current: bool = False


@dataclass
class SearchHit:
    player_id: str
    name: str
    platform: str
    rank: str = ""
    position: str = ""


@dataclass
class PlayerProfile:
    player_id: str
    name: str
    platform: str
    rank: str
    rating: str
    global_rank: str
    win_rate: str
    wins: str
    losses: str
    matches: str
    period: str
    scoped: bool
    art_url: str
    rank_icon_url: str
    page_url: str
    team: list[CharacterSlot] = field(default_factory=list)
    compositions: list[Composition] = field(default_factory=list)
    composition_key: str = ""
    updated: str = ""
    recent: list = field(default_factory=list)


@dataclass
class BoardRow:
    position: int
    player_id: str
    name: str
    platform: str
    rank: str
    score: str
    score_unit: str
    members: list[CharacterSlot]
    rank_icon_url: str


@dataclass
class PositionCell:
    win_rate: str
    wins: str
    matches: str


@dataclass
class CharacterRates:
    character: str
    portrait_url: str
    cells: list[PositionCell]


@dataclass
class WinrateReport:
    rows: list[CharacterRates]
    days: str
    matches: str
    master_only: bool
    updated: str = ""


@dataclass
class RecentSet:
    played_at: str
    opponent: str
    platform: str
    result: str
    score: str
    delta: str
    own_team: list[CharacterSlot] = field(default_factory=list)
    opponent_team: list[CharacterSlot] = field(default_factory=list)
    opponent_rank: str = ""
    opponent_rating: str = ""
    rank_icon_url: str = ""


@dataclass
class UsageRow:
    character: str
    share: str
    sample: str
    portrait_url: str


@dataclass
class CompositionUsage:
    rank: str
    members: list[CharacterSlot]
    share: str
    sample: str


@dataclass
class PopularityReport:
    kind: str
    rows: list
    days: str
    matches: str
    teams: str
    master_only: bool
    updated: str = ""


def absolute_url(path: str) -> str:
    if not path:
        return ""
    if path.startswith("http://") or path.startswith("https://"):
        return path
    return urljoin(SITE_ORIGIN, path)


def action_art_url(character: str) -> str:
    slug = action_slug(character)
    if not slug:
        return ""
    return absolute_url(f"/tokon/arena/characters/{slug}-action.webp")


def _clean_text(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw)
    text = html.unescape(text)
    return " ".join(text.split())


def _attr(tag_attrs: str, name: str) -> str:
    match = re.search(rf'{name}\s*=\s*"([^"]*)"', tag_attrs, re.IGNORECASE)
    return html.unescape(match.group(1)) if match else ""


def _portrait_url(img_attrs: str) -> str:
    srcset = _attr(img_attrs, "srcset")
    if srcset:
        best = ""
        best_scale = -1.0
        for part in srcset.split(","):
            bits = part.strip().split()
            if not bits:
                continue
            scale = 1.0
            if len(bits) > 1 and bits[1].endswith("x"):
                try:
                    scale = float(bits[1][:-1])
                except ValueError:
                    scale = 1.0
            if scale >= best_scale:
                best_scale = scale
                best = bits[0]
        if best:
            return absolute_url(best)
    return absolute_url(_attr(img_attrs, "src"))


def _rating_text(raw: str) -> str:
    text = re.sub(r"rating", "", _clean_text(raw), flags=re.IGNORECASE).strip()
    return text


def _games_count(raw: str) -> str:
    match = re.search(r"[\d,]+", _clean_text(raw))
    return match.group(0).replace(",", "") if match else ""


def _format_position(raw: str) -> str:
    text = _clean_text(raw).replace(",", "")
    if text.isdigit():
        return f"#{int(text):,}"
    if text in {"", "—", "-", "–"}:
        return "—"
    return _clean_text(raw) or "—"


def _plain_position(raw: str) -> str:
    text = _clean_text(raw).replace(",", "")
    if text.isdigit():
        return text
    return ""


def _label_block(section: str, label: str) -> str:
    match = re.search(
        rf'<span class="label">\s*{re.escape(label)}\s*</span>(.*?)</div>',
        section,
        re.IGNORECASE | re.DOTALL,
    )
    return match.group(1) if match else ""


def _section(page_html: str, class_name: str) -> str:
    match = re.search(
        rf'<section\b[^>]*class="[^"]*\b{re.escape(class_name)}\b[^"]*"[^>]*>(.*)</section>',
        page_html,
        re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return ""
    body = match.group(1)
    # The first closing section ends this panel. Nested sections are not used here.
    end = re.search(r"</section>", body, re.IGNORECASE)
    return body[: end.start()] if end else body


def parse_team(chunk: str) -> list[CharacterSlot]:
    slots: list[CharacterSlot] = []
    for attrs in _IMG_RE.findall(chunk):
        if "character-portrait" not in _attr(attrs, "class") and "character-portrait" not in attrs:
            continue
        name = _attr(attrs, "alt") or _attr(attrs, "title")
        portrait = _portrait_url(attrs)
        if not name:
            continue
        slots.append(CharacterSlot(name=name, portrait_url=portrait))
    return slots


def _rank_icon(chunk: str, *, full: bool) -> tuple[str, str]:
    for attrs in _IMG_RE.findall(chunk):
        src = _attr(attrs, "src")
        klass = _attr(attrs, "class")
        if "rank-icon" not in klass and "rank" not in src:
            continue
        if full and "rank-icon-full" not in klass:
            continue
        if not full and "rank-icon" not in klass:
            continue
        return _attr(attrs, "alt") or _attr(attrs, "title"), absolute_url(src)
    return "", ""


def _score(chunk: str) -> tuple[str, str]:
    rating = re.search(
        r'class="rank-standing-rating">(.*?)</span>',
        chunk,
        re.IGNORECASE | re.DOTALL,
    )
    if rating:
        text = _rating_text(rating.group(1))
        if text:
            return text, "评分"
    progress = re.search(r'aria-valuenow="(\d+)"', chunk, re.IGNORECASE)
    if progress:
        return f"{progress.group(1)}%", ""
    width = re.search(r'rank-progress-fill"[^>]*style="width:\s*(\d+)%"', chunk, re.IGNORECASE)
    if width:
        return f"{width.group(1)}%", ""
    return "—", ""


def parse_search(page_html: str) -> list[SearchHit]:
    hits: list[SearchHit] = []
    seen: set[str] = set()
    for row in _ROW_RE.findall(page_html):
        link = _PLAYER_HREF_RE.search(row)
        if not link:
            continue
        player_id, name = link.group(1), _clean_text(link.group(2))
        if player_id in seen:
            continue
        seen.add(player_id)
        cells = _TD_RE.findall(row)
        platform = _clean_text(cells[1]) if len(cells) > 1 else ""
        rank = ""
        if len(cells) > 2:
            rank, _icon = _rank_icon(cells[2], full=False)
        position = _plain_position(cells[3]) if len(cells) > 3 else ""
        hits.append(
            SearchHit(
                player_id=player_id,
                name=name,
                platform=platform,
                rank=rank,
                position=position,
            )
        )
    return hits


def _nav(page_html: str, label: str) -> str:
    match = re.search(
        rf'aria-label="{re.escape(label)}">(.*?)</nav>',
        page_html,
        re.IGNORECASE | re.DOTALL,
    )
    return match.group(1) if match else ""


def _composition_key(href: str) -> str:
    query = parse_qs(urlparse(html.unescape(href)).query)
    raw = query.get("composition", [""])[0]
    if not raw:
        raw = unquote(href)
        match = re.search(r"composition=([\d,%]+)", raw)
        raw = match.group(1) if match else ""
    key = unquote(raw).replace(" ", "")
    if key and not re.fullmatch(r"\d{1,3}(?:,\d{1,3}){0,3}", key):
        return ""
    return key


def _parse_compositions(page_html: str) -> list[Composition]:
    nav = _nav(page_html, "Win-rate composition")
    if not nav:
        return []
    compositions: list[Composition] = []
    for attrs, inner in _LINK_RE.findall(nav):
        key = _composition_key(_attr(attrs, "href"))
        members = parse_team(inner)
        games = ""
        sample = re.search(r'class="stat-sample">(.*?)</span>', inner, re.IGNORECASE | re.DOTALL)
        if sample:
            games = _games_count(sample.group(1))
        compositions.append(
            Composition(
                key=key,
                members=members,
                games=games,
                current="aria-current" in attrs.lower(),
            )
        )
    return compositions


def _parse_period(page_html: str) -> str:
    nav = _nav(page_html, "Performance period")
    for attrs, inner in _LINK_RE.findall(nav):
        if "aria-current" in attrs.lower():
            return _clean_text(inner)
    return "1 month"


_CST = timezone(timedelta(hours=8))
_STAMP_RE = re.compile(
    r"([A-Z][a-z]{2,8} \d{1,2}, \d{4}, \d{1,2}:\d{2} [AP]M)",
    re.IGNORECASE,
)


def format_updated(raw: str) -> str:
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    moment: Optional[datetime] = None
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        moment = None
    if moment is None:
        match = _STAMP_RE.search(text)
        if not match:
            return ""
        try:
            moment = datetime.strptime(match.group(1), "%b %d, %Y, %I:%M %p")
        except ValueError:
            return ""
        moment = moment.replace(tzinfo=timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    local = moment.astimezone(_CST)
    return f"{local.month}月{local.day}日 {local.hour:02d}:{local.minute:02d}"


def page_updated(page_html: str) -> str:
    match = re.search(
        r"(?:Last updated|Updated)(?:\s|<!--.*?-->)*"
        r"([A-Z][a-z]{2,8} \d{1,2}, \d{4}, \d{1,2}:\d{2} [AP]M)\s*UTC",
        page_html,
        re.IGNORECASE | re.DOTALL,
    )
    return format_updated(match.group(1)) if match else ""


def parse_player(page_html: str, player_id: str, composition_key: str = "") -> PlayerProfile:
    summary = _section(page_html, "profile-summary")
    if not summary:
        title = re.search(r"<title>(.*?)</title>", page_html, re.IGNORECASE | re.DOTALL)
        title_text = _clean_text(title.group(1)) if title else ""
        if title_text and "Puddle Farm" not in title_text:
            raise PuddleError("没有找到这个玩家。")
        raise PuddleError("这个玩家页暂时解析不了。")

    name_match = re.search(
        r'<h1\b[^>]*>(.*?)</h1>',
        page_html,
        re.IGNORECASE | re.DOTALL,
    )
    name = _clean_text(name_match.group(1)) if name_match else ""
    if not name:
        raise PuddleError("这个玩家页暂时解析不了。")
    platform_match = re.search(
        r'class="platform-badge">(.*?)</span>',
        page_html,
        re.IGNORECASE | re.DOTALL,
    )
    platform = _clean_text(platform_match.group(1)) if platform_match else ""

    rank_block = _label_block(summary, "Rank")
    rank, rank_icon = _rank_icon(rank_block, full=True)
    if not rank:
        rank, rank_icon = _rank_icon(rank_block, full=False)
    rating, _unit = _score(rank_block)
    if rating == "—":
        rating = ""
    position = _format_position(_label_block(summary, "Position"))
    ladder_team = parse_team(_label_block(summary, "Team"))

    performance = _section(page_html, "performance-panel")
    win_block = _label_block(performance, "Win rate")
    record_block = _label_block(performance, "Record")
    games_block = _label_block(performance, "Games")
    win_match = re.search(r"[\d.]+%", _clean_text(win_block))
    record_match = re.search(r"(\d+)\s*[–—-]\s*(\d+)", _clean_text(record_block))
    matches = _games_count(games_block)

    compositions = _parse_compositions(page_html)
    current = next((item for item in compositions if item.current and item.members), None)
    scoped = current is not None
    team = current.members if current else ladder_team
    active_key = current.key if current else ""
    if composition_key and not active_key:
        active_key = composition_key

    point = team[0].name if team else ""
    art = action_art_url(point)
    page_url = f"{BASE_URL}/player/{player_id}"
    if active_key:
        page_url = f"{page_url}?composition={active_key}"

    return PlayerProfile(
        player_id=player_id,
        name=name,
        platform=platform,
        rank=rank,
        rating=rating,
        global_rank=position,
        win_rate=win_match.group(0) if win_match else "—",
        wins=record_match.group(1) if record_match else "",
        losses=record_match.group(2) if record_match else "",
        matches=matches,
        period=_parse_period(page_html),
        scoped=scoped,
        art_url=art,
        rank_icon_url=rank_icon,
        page_url=page_url,
        team=team,
        compositions=compositions,
        composition_key=active_key,
        updated=page_updated(page_html),
        recent=parse_recent_sets(page_html),
    )


def _tight_score(raw: str) -> str:
    return re.sub(r"\s*([–—-])\s*", r"\1", _clean_text(raw))


def parse_recent_sets(page_html: str) -> list[RecentSet]:
    if 'class="sets-table"' not in page_html:
        return []
    sets: list[RecentSet] = []
    for row in re.findall(
        r'<tr class="set-row"[^>]*>.*?</tr>',
        page_html,
        re.IGNORECASE | re.DOTALL,
    ):
        result_match = re.search(r'data-result="([^"]+)"', row, re.IGNORECASE)
        result = result_match.group(1).casefold() if result_match else ""
        cells = _TD_RE.findall(row)
        if len(cells) < 8:
            continue
        opponent_link = re.search(r"<a\b[^>]*>(.*?)</a>", cells[3], re.IGNORECASE | re.DOTALL)
        platform_match = re.search(
            r'class="opponent-platform">(.*?)</span>',
            cells[3],
            re.IGNORECASE | re.DOTALL,
        )
        teams = re.findall(
            r'<span class="character-team"[^>]*>(.*?)</span>',
            cells[4],
            re.IGNORECASE | re.DOTALL,
        )
        opponent_rank, rank_icon = _rank_icon(cells[5], full=False)
        score = _tight_score(cells[6])
        delta = _clean_text(cells[7])
        opponent = _clean_text(opponent_link.group(1)) if opponent_link else ""
        if not opponent and not score:
            continue
        sets.append(
            RecentSet(
                played_at=format_updated(cells[1]),
                opponent=opponent,
                platform=_clean_text(platform_match.group(1)) if platform_match else "",
                result=result,
                score=score,
                delta=delta,
                own_team=parse_team(teams[0]) if teams else [],
                opponent_team=parse_team(teams[1]) if len(teams) > 1 else [],
                opponent_rank=opponent_rank,
                opponent_rating=_rating_text(cells[5]),
                rank_icon_url=rank_icon,
            )
        )
    return sets


def parse_leaderboard(page_html: str) -> list[BoardRow]:
    rows: list[BoardRow] = []
    for row in _ROW_RE.findall(page_html):
        link = _PLAYER_HREF_RE.search(row)
        if not link:
            continue
        cells = _TD_RE.findall(row)
        if len(cells) < 5:
            continue
        position_text = _clean_text(cells[0]).replace(",", "")
        if not position_text.isdigit():
            continue
        rank, rank_icon = _rank_icon(cells[3], full=False)
        score, unit = _score(cells[3])
        rows.append(
            BoardRow(
                position=int(position_text),
                player_id=link.group(1),
                name=_clean_text(link.group(2)),
                platform=_clean_text(cells[2]),
                rank=rank,
                score=score,
                score_unit=unit,
                members=parse_team(cells[4]),
                rank_icon_url=rank_icon,
            )
        )
    return rows


def _sample_pair(raw: str) -> tuple[str, str]:
    text = _clean_text(raw)
    match = re.search(r"([\d,]+)\s*/\s*([\d,]+)", text)
    if not match:
        return "", ""
    return match.group(1), match.group(2)


def _position_rows(page_html: str) -> list[CharacterRates]:
    rows: list[CharacterRates] = []
    for row in _ROW_RE.findall(page_html):
        cells = _TD_RE.findall(row)
        if len(cells) < 5:
            continue
        name_match = re.search(r"<strong>(.*?)</strong>", cells[0], re.IGNORECASE | re.DOTALL)
        if not name_match:
            continue
        img = _IMG_RE.search(cells[0])
        portrait = _portrait_url(img.group(1)) if img else ""
        parsed: list[PositionCell] = []
        for cell in cells[1:5]:
            rate_match = re.search(
                r'class="stat-value">(.*?)</span>',
                cell,
                re.IGNORECASE | re.DOTALL,
            )
            sample_match = re.search(
                r'class="stat-sample">(.*?)</span>',
                cell,
                re.IGNORECASE | re.DOTALL,
            )
            wins, matches = _sample_pair(sample_match.group(1) if sample_match else "")
            rate = _clean_text(rate_match.group(1)) if rate_match else "—"
            parsed.append(PositionCell(win_rate=rate or "—", wins=wins, matches=matches))
        rows.append(
            CharacterRates(
                character=_clean_text(name_match.group(1)),
                portrait_url=portrait,
                cells=parsed,
            )
        )
    return rows


def _stats_meta(page_html: str) -> tuple[str, str, str, bool, str]:
    desc = ""
    desc_match = re.search(
        r'class="muted stats-description">(.*?)</p>',
        page_html,
        re.IGNORECASE | re.DOTALL,
    )
    if desc_match:
        desc = _clean_text(desc_match.group(1))
    days_match = re.search(r"(\d+)\s+days", desc, re.IGNORECASE)
    matches_match = re.search(r"([\d,]+)\s+matches", desc, re.IGNORECASE)
    teams_match = re.search(r"([\d,]+)\s+teams", desc, re.IGNORECASE)
    toggle = re.search(
        r'class="master-only-toggle"[^>]*aria-label="([^"]*)"',
        page_html,
        re.IGNORECASE,
    )
    master_only = bool(toggle and "disable" in toggle.group(1).casefold())
    return (
        days_match.group(1) if days_match else "",
        matches_match.group(1) if matches_match else "",
        teams_match.group(1) if teams_match else "",
        master_only,
        page_updated(page_html),
    )


def _sample_label(raw: str) -> str:
    text = _clean_text(raw)
    paired = re.search(r"([\d,]+)\s+of\s+([\d,]+)", text, re.IGNORECASE)
    if paired:
        return f"{paired.group(1)} / {paired.group(2)}"
    appearances = re.search(r"([\d,]+)\s+appearances", text, re.IGNORECASE)
    if appearances:
        return appearances.group(1)
    return text


def _stat_value(cell: str) -> str:
    match = re.search(r'class="stat-value">(.*?)</span>', cell, re.IGNORECASE | re.DOTALL)
    return _clean_text(match.group(1)) if match else "—"


def _stat_sample(cell: str) -> str:
    match = re.search(r'class="stat-sample">(.*?)</span>', cell, re.IGNORECASE | re.DOTALL)
    return _sample_label(match.group(1) if match else "")


def parse_winrate(page_html: str) -> WinrateReport:
    days, matches, _teams, master_only, updated = _stats_meta(page_html)
    return WinrateReport(
        rows=_position_rows(page_html),
        days=days,
        matches=matches,
        master_only=master_only,
        updated=updated,
    )


def _parse_overall_usage(page_html: str) -> list[UsageRow]:
    table = re.search(
        r'<table class="overall-popularity-table">(.*?)</table>',
        page_html,
        re.IGNORECASE | re.DOTALL,
    )
    if not table:
        return []
    rows: list[UsageRow] = []
    for row in _ROW_RE.findall(table.group(1)):
        cells = _TD_RE.findall(row)
        if len(cells) < 3:
            continue
        name_match = re.search(r"<strong>(.*?)</strong>", cells[1], re.IGNORECASE | re.DOTALL)
        if not name_match:
            continue
        img = _IMG_RE.search(cells[1])
        rows.append(
            UsageRow(
                character=_clean_text(name_match.group(1)),
                share=_stat_value(cells[2]),
                sample=_stat_sample(cells[2]),
                portrait_url=_portrait_url(img.group(1)) if img else "",
            )
        )
    return rows


def _parse_composition_usage(page_html: str) -> list[CompositionUsage]:
    table = re.search(
        r'<table class="composition-popularity-table">(.*?)</table>',
        page_html,
        re.IGNORECASE | re.DOTALL,
    )
    if not table:
        return []
    rows: list[CompositionUsage] = []
    for row in _ROW_RE.findall(table.group(1)):
        cells = _TD_RE.findall(row)
        if len(cells) < 3:
            continue
        members = parse_team(cells[1])
        if not members:
            continue
        rows.append(
            CompositionUsage(
                rank=_clean_text(cells[0]),
                members=members,
                share=_stat_value(cells[2]),
                sample=_stat_sample(cells[2]),
            )
        )
    return rows


def parse_popularity(page_html: str, kind: str) -> PopularityReport:
    days, matches, teams, master_only, updated = _stats_meta(page_html)
    if kind == "overall":
        rows: list = _parse_overall_usage(page_html)
    elif kind == "composition":
        rows = _parse_composition_usage(page_html)
    else:
        kind = "position"
        rows = _position_rows(page_html)
    if not rows:
        raise PuddleError("角色使用率暂时解析不了。")
    return PopularityReport(
        kind=kind,
        rows=rows,
        days=days,
        matches=matches,
        teams=teams,
        master_only=master_only,
        updated=updated,
    )


def pick_composition(compositions: list[Composition], names: list[str]) -> Optional[Composition]:
    wanted = {name.casefold() for name in names}
    if not wanted:
        return None
    matches: list[tuple[bool, int, Composition]] = []
    for comp in compositions:
        if not comp.members:
            continue
        have = {member.name.casefold() for member in comp.members}
        if not wanted <= have:
            continue
        try:
            games = int(comp.games.replace(",", "") or "0")
        except ValueError:
            games = 0
        matches.append((have == wanted, games, comp))
    if not matches:
        return None
    matches.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return matches[0][2]


class PuddleClient:
    def __init__(self, timeout_sec: int = 20) -> None:
        self.timeout_sec = max(5, int(timeout_sec))

    def _timeout(self) -> aiohttp.ClientTimeout:
        return aiohttp.ClientTimeout(total=self.timeout_sec)

    async def _get_html(self, url: str, params: Optional[dict[str, str]] = None) -> str:
        try:
            async with aiohttp.ClientSession(
                timeout=self._timeout(),
                headers={"User-Agent": USER_AGENT, "Accept": "text/html"},
            ) as session:
                async with session.get(url, params=params or None) as resp:
                    if resp.status == 404:
                        if "/player/" in url:
                            raise PuddleError("没有找到这个玩家。")
                        raise PuddleError("没有找到这一页。")
                    if resp.status >= 400:
                        raise PuddleError(f"puddle.farm 返回了 {resp.status}。")
                    return await resp.text()
        except PuddleError:
            raise
        except (aiohttp.ClientError, TimeoutError) as exc:
            logger.warning("页面请求失败 %s: %s", url, exc)
            raise PuddleError("暂时连不上 puddle.farm。") from exc

    async def search(self, query: str) -> list[SearchHit]:
        page = await self._get_html(f"{BASE_URL}/search", {"q": query})
        return parse_search(page)

    async def player(self, player_id: str, composition: str = "") -> PlayerProfile:
        if not re.fullmatch(r"\d{6,}", player_id):
            raise PuddleError("玩家 ID 格式不对。")
        if composition and not re.fullmatch(r"\d{1,3}(?:,\d{1,3}){0,3}", composition):
            raise PuddleError("队伍参数不对。")
        params = {"composition": composition} if composition else None
        page = await self._get_html(f"{BASE_URL}/player/{player_id}", params)
        try:
            return parse_player(page, player_id, composition)
        except PuddleError:
            logger.warning("玩家页解析失败: %s composition=%s", player_id, composition or "-")
            raise

    async def leaderboard(self, character_id: str = "") -> tuple[list[BoardRow], str]:
        params: dict[str, str] = {}
        if character_id:
            if not re.fullmatch(r"\d{1,3}", character_id):
                raise PuddleError("角色参数不对。")
            params["pointCharacter"] = character_id
        page = await self._get_html(f"{BASE_URL}/", params or None)
        rows = parse_leaderboard(page)
        if not rows and "/tokon/player/" in page:
            raise PuddleError("排行榜暂时解析不了。")
        return rows, page_updated(page)

    async def popularity(self, kind: str = "position", master_only: bool = False) -> PopularityReport:
        if kind not in {"position", "overall", "composition"}:
            kind = "position"
        path = {
            "position": "/popularity",
            "overall": "/popularity/overall",
            "composition": "/popularity/composition",
        }[kind]
        params = {"masterOnly": "true"} if master_only else None
        page = await self._get_html(f"{BASE_URL}{path}", params)
        return parse_popularity(page, kind)

    async def winrate(self, master_only: bool = False) -> WinrateReport:
        params = {"masterOnly": "true"} if master_only else None
        page = await self._get_html(f"{BASE_URL}/winrate", params)
        report = parse_winrate(page)
        if not report.rows:
            raise PuddleError("角色胜率暂时解析不了。")
        return report

    async def read_bytes(self, urls: list[str]) -> list[Optional[bytes]]:
        if not urls:
            return []

        async def _one(session: aiohttp.ClientSession, url: str) -> Optional[bytes]:
            if not url:
                return None
            try:
                async with session.get(url) as resp:
                    if resp.status != 200:
                        return None
                    return await resp.read()
            except (aiohttp.ClientError, TimeoutError):
                logger.info("图片下载失败: %s", url)
                return None

        try:
            async with aiohttp.ClientSession(
                timeout=self._timeout(),
                headers={"User-Agent": USER_AGENT, "Accept": "image/webp,image/*"},
            ) as session:
                return list(await asyncio.gather(*(_one(session, url) for url in urls)))
        except (aiohttp.ClientError, TimeoutError) as exc:
            logger.warning("图片会话失败: %s", exc)
            return [None] * len(urls)
