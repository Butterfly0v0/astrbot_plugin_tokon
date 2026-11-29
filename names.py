"""Tokon character, rank, and position names.

Display names follow the Simplified Chinese names on the PlayStation
Hong Kong character guide. Aliases cover the English site names, older
spellings, and the short names people actually type.
"""

from __future__ import annotations

import re

# (English name on puddle.farm, 简中官名, extra aliases)
# 官名来自 PlayStation 香港简中角色指南。
_CHARACTERS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("Captain America", "美国队长", ("美队", "自由哨兵", "Cap")),
    ("Ms. Marvel", "惊奇女士", ("惊奇少女", "卡玛拉", "小惊奇", "无双女士", "Ms Marvel")),
    ("Iron Man", "钢铁侠", ("钢铁人", "铁人", "金刚不坏")),
    ("Hulk", "浩克", ("绿巨人", "破界者")),
    ("Storm", "暴风女", ("元素女皇",)),
    ("Star-Lord", "星爵", ("Star Lord", "星爵爷", "法外狂徒")),
    ("Blade", "刀锋战士", ("刀锋", "危险日行者")),
    ("Doctor Doom", "毁灭博士", ("末日博士", "杜姆", "Doom", "拉菲维亚帝王")),
    ("Spider-Man", "蜘蛛侠", ("蜘蛛人", "小蜘蛛", "Spider Man", "你的好邻居")),
    ("Magik", "魔剑客", ("秘客", "密客", "魔姬", "伊利亚娜", "地狱边境恶魔")),
    ("Carnage", "屠杀", ("卡内奇", "猩红杀手")),
    ("Ghost Rider", "恶灵骑士", ("幽灵骑士", "GhostRider", "复仇之灵")),
    ("Wolverine", "金刚狼", ("狼叔", "武器X")),
    ("Green Goblin", "绿魔", ("绿恶魔", "GreenGoblin", "疯狂祸害")),
    ("Danger", "危境", ("危险", "无情机器人")),
    ("Peni Parker", "潘妮·帕克", ("佩妮·帕克", "佩妮帕克", "潘妮帕克", "佩妮", "潘妮", "小佩妮", "萌系少女")),
    ("Black Panther", "黑豹", ("BlackPanther", "瓦坎达女王")),
    ("Magneto", "万磁王", ("磁力之王",)),
    ("Loki", "洛基", ("诡计之神",)),
    ("Deadpool", "死侍", ("嘴炮雇佣兵",)),
    ("Champion", "冠军", ("冠军者", "The Champion", "原始重击者")),
    ("Phoenix Cyclops", "凤凰雷光眼", ("大射", "镭射眼", "凤凰大射", "黑凤凰", "雷光眼", "独眼龙", "凤凰", "凤凰独眼龙", "赛克洛普斯", "Cyclops", "宇宙之焰")),
)

# puddle.farm 队长位筛选的 pointCharacter，和排行榜角色条一致。
_CHARACTER_IDS = {
    "Captain America": "0",
    "Ms. Marvel": "1",
    "Iron Man": "2",
    "Hulk": "3",
    "Storm": "4",
    "Star-Lord": "5",
    "Blade": "6",
    "Doctor Doom": "7",
    "Spider-Man": "8",
    "Magik": "9",
    "Carnage": "10",
    "Ghost Rider": "11",
    "Wolverine": "12",
    "Green Goblin": "13",
    "Danger": "14",
    "Peni Parker": "15",
    "Black Panther": "16",
    "Magneto": "17",
    "Loki": "18",
    "Deadpool": "19",
    "Champion": "22",
    "Phoenix Cyclops": "23",
}

# 站内全身立绘。凤凰雷光眼和冠军目前没有这套图，调用方会改用头像。
_ACTION_SLUGS = {
    "Captain America": "captain-america",
    "Ms. Marvel": "ms-marvel",
    "Iron Man": "iron-man",
    "Hulk": "hulk",
    "Storm": "storm",
    "Star-Lord": "star-lord",
    "Blade": "blade",
    "Doctor Doom": "doctor-doom",
    "Spider-Man": "spider-man",
    "Magik": "magik",
    "Carnage": "carnage",
    "Ghost Rider": "ghost-rider",
    "Wolverine": "wolverine",
    "Green Goblin": "green-goblin",
    "Danger": "danger",
    "Peni Parker": "peni-parker",
    "Black Panther": "black-panther",
    "Magneto": "magneto",
    "Loki": "loki",
    "Deadpool": "deadpool",
}

_RANK_TIERS = {
    "unranked": "未定段",
    "bronze": "青铜",
    "silver": "白银",
    "gold": "黄金",
    "platinum": "白金",
    "diamond": "钻石",
    "vibranium": "振金",
    "master": "大师",
}

POSITIONS = ("队长", "射击", "垂直", "突击")

_RANGE_ZH = {
    "1 month": "近1个月",
    "3 months": "近3个月",
    "6 months": "近6个月",
    "all time": "全部时间",
}

_DISPLAY: dict[str, str] = {}
_EXACT: dict[str, set[str]] = {}
_NORMS: dict[str, set[str]] = {}
_SKIP = {"和", "与", "的", "&", "and"}


def _norm(text: str) -> str:
    text = text.casefold().strip()
    text = text.replace("·", "").replace("・", "")
    text = re.sub(r"[\s.．\-—'']+", "", text)
    return text


def _add(english: str, text: str) -> None:
    key = _norm(text)
    if not key:
        return
    _EXACT.setdefault(key, set()).add(english)
    _NORMS.setdefault(english, set()).add(key)


for _english, _chinese, _aliases in _CHARACTERS:
    _DISPLAY[_english] = _chinese
    _add(_english, _english)
    _add(_english, _chinese)
    for _alias in _aliases:
        _add(_english, _alias)


def resolve_character(query: str) -> str | None:
    """Return the site's English character name, or None when it is not unique."""
    key = _norm(query)
    if not key:
        return None
    owners = _EXACT.get(key)
    if owners:
        if len(owners) == 1:
            return next(iter(owners))
        return None
    if len(key) < 2:
        return None
    hits: list[str] = []
    for english, norms in _NORMS.items():
        if any(key in name for name in norms):
            hits.append(english)
    if len(hits) == 1:
        return hits[0]
    return None


def resolve_roster(query: str) -> tuple[list[str], str]:
    """Split a team query into English names.

    The second value is the first piece that is not a character.
    """
    pieces = [
        part
        for part in re.split(
            r"[\s,，、/|+＋]+|(?<=\S)和(?=\S)|(?<=\S)与(?=\S)",
            query.strip(),
        )
        if part
    ]
    names: list[str] = []
    index = 0
    while index < len(pieces):
        if pieces[index].casefold() in _SKIP or pieces[index] in _SKIP:
            index += 1
            continue
        found_at = 0
        found = ""
        for end in range(len(pieces), index, -1):
            chunk = " ".join(pieces[index:end])
            if chunk.casefold() in _SKIP or chunk in _SKIP:
                continue
            english = resolve_character(chunk)
            if english:
                found_at = end
                found = english
                break
        if not found:
            return [], pieces[index]
        names.append(found)
        index = found_at
    return names, ""


def character_zh(name: str) -> str:
    english = resolve_character(name)
    if english:
        return _DISPLAY.get(english, name)
    return name


def character_id(name: str) -> str | None:
    english = resolve_character(name)
    if not english:
        return None
    return _CHARACTER_IDS.get(english)


def action_slug(name: str) -> str:
    english = resolve_character(name)
    if not english:
        return ""
    return _ACTION_SLUGS.get(english, "")


def team_zh(names: list[str]) -> str:
    return " / ".join(character_zh(name) for name in names if name)


def rank_zh(rank: str) -> str:
    key = re.sub(r"\s+", " ", rank).strip().casefold()
    if not key:
        return rank
    match = re.fullmatch(r"([a-z]+)(?:\s*([123]))?", key.replace(" ", ""))
    if not match:
        match = re.fullmatch(r"([a-z]+)(?:\s+([123]))?", key)
    if not match:
        return rank
    tier = _RANK_TIERS.get(match.group(1))
    if not tier:
        return rank
    division = match.group(2)
    return f"{tier}{division}" if division else tier


def range_zh(label: str) -> str:
    key = " ".join(label.split()).casefold()
    return _RANGE_ZH.get(key, label)
