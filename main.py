"""AstrBot 插件：查询 puddle.farm 上的漫威斗魂玩家段位并发送资料卡。

指令统一以 tokon 开头，priority=15。
AstrBot 里数字更大的处理器先执行：TOP8 是 20，startggbot 是 10。
本插件只在命中自己的指令时 stop_event，避免抢走「查询」「帮助」「TOP8」。
群里未识别的 @ 会由 startggbot 回复「未知指令」，所以本插件必须排在它前面。
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import logging
import os
import re
import sys
import time
from typing import Any, Optional

import astrbot.api.message_components as Comp
from astrbot.api import AstrBotConfig
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register

logger = logging.getLogger("astrbot_plugin_tokon")

PLUGIN_NAME = "astrbot_plugin_tokon"
_PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
LEGACY_DATA_DIR = os.path.join(_PLUGIN_DIR, "data")

COMMANDS = (
    "tokon帮助",
    "tokon绑定",
    "tokon解绑",
    "tokon排行榜",
    "tokon排行",
    "tokon最近对局",
    "tokon使用率",
    "tokon对局",
    "tokon胜率",
    "tokon",
)
_BOARD_LIMIT = 50
_RECENT_DEFAULT = 4
_RECENT_LIMIT = 20
_COMP_USAGE_LIMIT = 15
_PLAYER_QUERY_RE = re.compile(r"^(\d{10,})(?:\s+(.+))?$")
_ART_MIN = 300

if _PLUGIN_DIR not in sys.path:
    sys.path.insert(0, _PLUGIN_DIR)


def _load_local_module(module_name: str):
    module_path = os.path.join(_PLUGIN_DIR, f"{module_name}.py")
    if not os.path.isfile(module_path):
        raise ImportError(f"缺少插件模块文件: {module_path}")
    full_name = f"astrbot_plugin_tokon.{module_name}"
    spec = importlib.util.spec_from_file_location(full_name, module_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载插件模块: {module_name}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[full_name] = module
    spec.loader.exec_module(module)
    return module


_client = _load_local_module("client")
_card = _load_local_module("card")
_names = _load_local_module("names")
_board = _load_local_module("board")

PuddleClient = _client.PuddleClient
PuddleError = _client.PuddleError
PlayerProfile = _client.PlayerProfile
SearchHit = _client.SearchHit
pick_composition = _client.pick_composition
character_zh = _names.character_zh
rank_zh = _names.rank_zh
range_zh = _names.range_zh
resolve_character = _names.resolve_character
resolve_roster = _names.resolve_roster
character_id = _names.character_id
team_zh = _names.team_zh
POSITIONS = _names.POSITIONS
CardData = _card.CardData
open_image = _card.open_image
render_card = _card.render_card
render_leaderboard = _board.render_leaderboard
render_position_board = _board.render_position_board
render_character_rates = _board.render_character_rates
render_usage = _board.render_usage
render_compositions = _board.render_compositions
render_recent = _board.render_recent


def _ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def _resolve_plugin_data_dir() -> str:
    persistent_dir = LEGACY_DATA_DIR
    try:
        from astrbot.core.utils.astrbot_path import get_astrbot_plugin_data_path

        persistent_dir = os.path.join(get_astrbot_plugin_data_path(), PLUGIN_NAME)
    except ImportError:
        try:
            from astrbot.core.utils.astrbot_path import get_astrbot_data_path

            persistent_dir = os.path.join(get_astrbot_data_path(), "plugin_data", PLUGIN_NAME)
        except ImportError:
            logger.warning("无法获取 AstrBot plugin_data 路径，回退到插件目录 data/。")
    _ensure_dir(persistent_dir)
    return persistent_dir


def _read_json(path: str, default: Any) -> Any:
    if not os.path.isfile(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError):
        logger.warning("读取 JSON 失败: %s", path)
        return default


def _write_json(path: str, payload: Any) -> None:
    _ensure_dir(os.path.dirname(path))
    temp_path = f"{path}.tmp"
    with open(temp_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    os.replace(temp_path, path)


def _choose_exact(hits: list[SearchHit], query: str) -> Optional[SearchHit]:
    needle = " ".join(query.split())
    exact = [hit for hit in hits if hit.name == needle]
    if len(exact) == 1:
        return exact[0]
    folded = [hit for hit in hits if hit.name.casefold() == needle.casefold()]
    if len(folded) == 1:
        return folded[0]
    return None


_CARD_KEEP = 30
_CLEANUP_INTERVAL_SEC = 6 * 3600
_IMAGE_SUFFIXES = {".webp", ".png", ".jpg", ".jpeg", ".img"}


def _cleanup_files(
    cache_dir: str,
    max_age_sec: int,
    keep_latest: int = 0,
    suffixes: Optional[set[str]] = None,
) -> int:
    try:
        entries = []
        for name in os.listdir(cache_dir):
            path = os.path.join(cache_dir, name)
            if not os.path.isfile(path):
                continue
            if suffixes is not None and os.path.splitext(name)[1].lower() not in suffixes:
                continue
            entries.append((os.path.getmtime(path), path))
    except OSError:
        return 0
    entries.sort(reverse=True)
    now = time.time()
    removed = 0
    for index, (mtime, path) in enumerate(entries):
        expired = max_age_sec >= 0 and now - mtime > max_age_sec
        overflow = keep_latest > 0 and index >= keep_latest
        if not expired and not overflow:
            continue
        try:
            os.remove(path)
            removed += 1
        except OSError:
            pass
    return removed


@register(
    "astrbot_plugin_tokon",
    "Butterfly0v0",
    "查询 puddle.farm 上的漫威斗魂玩家段位",
    "0.1.0",
)
class TokonRankPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig = None):
        super().__init__(context)
        self.context = context
        self.config = config or AstrBotConfig({})
        self.data_dir = _resolve_plugin_data_dir()
        self.bindings_path = os.path.join(self.data_dir, "bindings.json")
        self.image_dir = os.path.join(self.data_dir, "images")
        self.card_dir = os.path.join(self.data_dir, "cards")
        _ensure_dir(self.image_dir)
        _ensure_dir(self.card_dir)
        self._cache: dict[str, tuple[float, Any]] = {}
        self._last_query: dict[str, float] = {}
        self._cleanup_task: Optional[asyncio.Task] = None
        self._reload_settings()

    async def initialize(self) -> None:
        self._cleanup_task = asyncio.create_task(self._cleanup_loop())

    async def terminate(self) -> None:
        task = self._cleanup_task
        self._cleanup_task = None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    async def _cleanup_loop(self) -> None:
        try:
            while True:
                try:
                    await asyncio.to_thread(self._sweep_temp_files)
                except Exception:
                    logger.exception("清理临时文件失败")
                await asyncio.sleep(_CLEANUP_INTERVAL_SEC)
        except asyncio.CancelledError:
            return

    def _cfg_int(self, key: str, default: int) -> int:
        if not self.config:
            return default
        try:
            value = self.config.get(key)
        except Exception:
            return default
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def _reload_settings(self) -> None:
        self.timeout_sec = max(5, self._cfg_int("request_timeout_sec", 20))
        self.cache_sec = max(0, self._cfg_int("cache_sec", 60))
        self.cooldown_sec = max(0, self._cfg_int("cooldown_sec", 5))
        self.max_results = max(1, self._cfg_int("max_results", 5))
        self.card_keep_sec = max(1, self._cfg_int("card_keep_hours", 24)) * 3600
        self.image_keep_sec = max(1, self._cfg_int("image_keep_days", 7)) * 86400
        self.client = PuddleClient(self.timeout_sec)

    def _sweep_temp_files(self) -> None:
        removed_cards = _cleanup_files(
            self.card_dir,
            max_age_sec=self.card_keep_sec,
            keep_latest=_CARD_KEEP,
            suffixes={".png"},
        )
        removed_images = _cleanup_files(
            self.image_dir,
            max_age_sec=self.image_keep_sec,
            suffixes=_IMAGE_SUFFIXES,
        )
        if removed_cards or removed_images:
            logger.info("已清理临时文件：资料卡 %s 张，缓存图 %s 张", removed_cards, removed_images)

    def _cache_get(self, key: str) -> Any:
        item = self._cache.get(key)
        if not item:
            return None
        stored_at, value = item
        if self.cache_sec and time.monotonic() - stored_at > self.cache_sec:
            self._cache.pop(key, None)
            return None
        return value

    def _cache_set(self, key: str, value: Any) -> None:
        self._cache[key] = (time.monotonic(), value)
        if len(self._cache) > 300:
            oldest = sorted(self._cache.items(), key=lambda item: item[1][0])[:100]
            for old_key, _ in oldest:
                self._cache.pop(old_key, None)

    def _load_bindings(self) -> dict[str, Any]:
        data = _read_json(self.bindings_path, {})
        return data if isinstance(data, dict) else {}

    def _sender_id(self, event: AstrMessageEvent) -> str:
        for attr in ("get_sender_id", "sender_id", "user_id"):
            value = getattr(event, attr, None)
            if callable(value):
                try:
                    return str(value())
                except Exception:
                    continue
            if value is not None:
                return str(value)
        sender = getattr(event, "sender", None)
        if sender:
            uid = getattr(sender, "user_id", None) or getattr(sender, "id", None)
            if uid is not None:
                return str(uid)
        return ""

    def _is_group_message(self, event: AstrMessageEvent) -> bool:
        try:
            return bool(event.get_group_id())
        except Exception:
            msg_type = str(getattr(event, "get_message_type", lambda: "")() or "")
            return "group" in msg_type.lower()

    def _bot_self_id(self, event: AstrMessageEvent) -> str:
        getter = getattr(event, "get_self_id", None)
        if callable(getter):
            try:
                value = getter()
                if value:
                    return str(value)
            except Exception:
                pass
        return str(getattr(event, "self_id", "") or "")

    def _is_at_bot(self, event: AstrMessageEvent) -> bool:
        self_id = self._bot_self_id(event)
        if not self_id:
            return False
        message_obj = getattr(event, "message_obj", None)
        chain = getattr(message_obj, "message", None) if message_obj else None
        if not chain:
            return False
        for seg in chain:
            if isinstance(seg, Comp.At):
                at_id = str(
                    getattr(seg, "qq", "")
                    or getattr(seg, "id", "")
                    or getattr(seg, "user_id", "")
                    or ""
                )
                if at_id == self_id:
                    return True
        return False

    def _extract_command_text(self, event: AstrMessageEvent) -> str:
        text = (getattr(event, "message_str", None) or "").strip()
        if text.startswith("/"):
            text = text.lstrip("/").strip()
        text = re.sub(r"^@\S+\s*", "", text)
        return text.strip()

    def _match_command(self, text: str) -> tuple[Optional[str], str]:
        folded = text.casefold()
        for cmd in COMMANDS:
            if not folded.startswith(cmd):
                continue
            rest = text[len(cmd) :].strip()
            return cmd, rest
        return None, ""

    def _should_handle(self, event: AstrMessageEvent) -> bool:
        text = self._extract_command_text(event)
        cmd, _ = self._match_command(text)
        if cmd is None:
            return False
        if self._is_group_message(event):
            return self._is_at_bot(event)
        return True

    def _cooling_down(self, event: AstrMessageEvent) -> bool:
        if self.cooldown_sec <= 0:
            return False
        sender = self._sender_id(event)
        if not sender:
            return False
        last = self._last_query.get(sender, 0.0)
        return time.monotonic() - last < self.cooldown_sec

    def _mark_query(self, event: AstrMessageEvent) -> None:
        sender = self._sender_id(event)
        if sender:
            self._last_query[sender] = time.monotonic()

    async def _search(self, query: str) -> list[SearchHit]:
        key = f"search:{query.casefold()}"
        cached = self._cache_get(key)
        if cached is not None:
            return cached
        hits = await self.client.search(query)
        self._cache_set(key, hits)
        return hits

    async def _profile(self, player_id: str, composition: str = "") -> PlayerProfile:
        key = f"player:{player_id}:{composition or '-'}"
        cached = self._cache_get(key)
        if isinstance(cached, PlayerProfile):
            return cached
        profile = await self.client.player(player_id, composition)
        self._cache_set(key, profile)
        return profile

    def _image_path(self, url: str) -> str:
        digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
        suffix = os.path.splitext(url.split("?", 1)[0])[1].lower()
        if suffix not in {".webp", ".png", ".jpg", ".jpeg"}:
            suffix = ".img"
        return os.path.join(self.image_dir, f"{digest}{suffix}")

    def _read_cached_image(self, path: str) -> Optional[Any]:
        if not os.path.isfile(path) or os.path.getsize(path) <= 32:
            return None
        try:
            with open(path, "rb") as handle:
                image = open_image(handle.read())
            try:
                os.utime(path, None)
            except OSError:
                pass
            return image
        except Exception:
            logger.info("缓存图片损坏: %s", path)
            return None

    async def _load_images(self, urls: list[str]) -> list[Optional[Any]]:
        images: list[Optional[Any]] = [None] * len(urls)
        missing: list[tuple[int, str, str]] = []
        for index, url in enumerate(urls):
            if not url:
                continue
            path = self._image_path(url)
            cached = self._read_cached_image(path)
            if cached is not None:
                images[index] = cached
                continue
            missing.append((index, url, path))
        if not missing:
            return images
        blobs = await self.client.read_bytes([url for _, url, _ in missing])
        for (index, _url, path), blob in zip(missing, blobs):
            if not blob:
                continue
            try:
                images[index] = open_image(blob)
            except Exception:
                logger.info("图片无法解码: %s", _url)
                continue
            try:
                with open(path, "wb") as handle:
                    handle.write(blob)
            except OSError:
                pass
        return images

    def _period_label(self, profile: PlayerProfile) -> str:
        period = range_zh(profile.period) if profile.period else "近1个月"
        scope = "该队伍" if profile.scoped else "全部队伍"
        return f"{period} · {scope}"

    async def _build_card(self, profile: PlayerProfile) -> str:
        urls = [profile.art_url, profile.rank_icon_url]
        urls.extend(member.portrait_url for member in profile.team[:4])
        images = await self._load_images(urls)
        art = images[0] if images else None
        if art is not None and min(art.size) < _ART_MIN:
            art = None
        rank_icon = images[1] if len(images) > 1 else None
        portraits = [image for image in images[2:] if image is not None]
        out_path = os.path.join(
            self.card_dir,
            f"{profile.player_id}_{profile.composition_key or 'all'}_{int(time.time() * 1000)}.png",
        )
        card = CardData(
            name=profile.name,
            platform=profile.platform,
            rank=rank_zh(profile.rank),
            team=team_zh([member.name for member in profile.team]),
            rating=profile.rating,
            global_rank=profile.global_rank,
            win_rate=profile.win_rate,
            wins=profile.wins,
            losses=profile.losses,
            matches=profile.matches,
            period=self._period_label(profile),
            unit="评分" if profile.rating else "",
            updated=profile.updated,
            art=art,
            rank_icon=rank_icon,
            portraits=portraits,
        )
        await asyncio.to_thread(render_card, card, out_path)
        self._sweep_temp_files()
        return out_path

    def _hits_text(self, hits: list[SearchHit]) -> str:
        shown = hits[: self.max_results]
        lines = ["找到多名玩家，请用 ID 再查一次："]
        for hit in shown:
            platform = f" · {hit.platform}" if hit.platform else ""
            rank = f" · {rank_zh(hit.rank)}" if hit.rank else ""
            position = f" · #{int(hit.position):,}" if hit.position.isdigit() else ""
            lines.append(f"· {hit.name}{platform}{rank}{position} · {hit.player_id}")
        hidden = len(hits) - len(shown)
        if hidden > 0:
            lines.append(f"还有 {hidden} 个，把名字写得更完整一些。")
        if shown:
            lines.append(f"示例：tokon {shown[0].player_id}")
        return "\n".join(lines)

    def _composition_miss(self, profile: PlayerProfile, names: list[str]) -> str:
        lines = [f"近一段时间没有包含{team_zh(names)}的队伍。"]
        shown: list[str] = []
        for comp in profile.compositions:
            if not comp.members:
                continue
            label = team_zh([member.name for member in comp.members])
            games = f"（{comp.games}场）" if comp.games else ""
            shown.append(f"· {label}{games}")
            if len(shown) >= 5:
                break
        if shown:
            lines.append("打过的队伍：")
            lines.extend(shown)
        return "\n".join(lines)

    async def _resolve_query(self, query: str) -> tuple[Optional[PlayerProfile], str]:
        query = " ".join(query.split())
        if not query:
            return None, "请发送玩家名或 ID。\n示例：tokon Eduardo_Hook"
        if len(query) > 80:
            return None, "名字太长了。"

        id_match = _PLAYER_QUERY_RE.fullmatch(query)
        if id_match:
            return await self._load_with_roster(id_match.group(1), id_match.group(2) or "")

        hits = await self._search(query)
        chosen = _choose_exact(hits, query)
        if chosen:
            return await self._load_with_roster(chosen.player_id, "")

        parts = query.split()
        if len(parts) >= 2:
            for size in range(min(4, len(parts) - 1), 0, -1):
                name = " ".join(parts[:-size])
                roster = " ".join(parts[-size:])
                if not resolve_roster(roster)[0]:
                    continue
                name_hits = await self._search(name)
                picked = _choose_exact(name_hits, name)
                if picked is None and len(name_hits) == 1:
                    picked = name_hits[0]
                if picked:
                    return await self._load_with_roster(picked.player_id, roster)

        if not hits:
            return None, f"没有找到「{query}」。"
        if len(hits) == 1:
            return await self._load_with_roster(hits[0].player_id, "")
        return None, self._hits_text(hits)

    async def _load_with_roster(
        self, player_id: str, roster_text: str
    ) -> tuple[Optional[PlayerProfile], str]:
        profile = await self._profile(player_id)
        roster_text = roster_text.strip()
        if not roster_text:
            return profile, ""
        names, unknown = resolve_roster(roster_text)
        if unknown or not names:
            return None, f"没有找到角色「{unknown or roster_text}」。"
        if len(names) > 4:
            return None, "一支队伍最多 4 个角色。"
        comp = pick_composition(profile.compositions, names)
        if comp is None:
            return None, self._composition_miss(profile, names)
        if comp.key and comp.key != profile.composition_key:
            profile = await self._profile(player_id, comp.key)
            if profile.composition_key != comp.key:
                return None, "暂时打不开这个队伍的胜率。"
        return profile, ""

    async def _send_card(self, event: AstrMessageEvent, profile: PlayerProfile, prefix: str = ""):
        path = await self._build_card(profile)
        chain = [Comp.Image.fromFileSystem(path)]
        if prefix:
            chain.append(Comp.Plain(prefix))
        try:
            yield event.chain_result(chain)
        except Exception:
            logger.exception("chain 发图失败，回退 image_result")
            yield event.image_result(path)
            if prefix:
                yield event.plain_result(prefix)

    def _help_text(self) -> str:
        return "\n".join(
            [
                "漫威斗魂段位查询",
                "群聊请 @ 我",
                "tokon <玩家名或ID>",
                "tokon <玩家名或ID> <角色>",
                "角色名可以用中文、别称或英文，例如死侍、美队、Spider-Man",
                "写了角色时，胜率改用近一段时间里包含这些角色、场次最多的队伍",
                "tokon（查询已绑定的玩家）",
                "tokon绑定 <玩家名或ID>",
                "tokon解绑",
                "tokon排行 [角色] [人数]",
                "按队长位筛选。默认前 10，最多 50。例如 tokon排行 蜘蛛侠 20",
                "tokon胜率 [角色] [大师]",
                "四个站位是队长、射击、垂直、突击。不写角色则发送全部角色",
                "tokon使用率 [站位|总体|队伍] [大师]",
                "默认按四个站位。总体是角色出场占比，队伍是常见组合的前 15",
                "tokon对局 [玩家名或ID] [角色] [数量]",
                "默认 4 组，最多 20。例如 tokon对局 EX PLAYER 10",
                "tokon帮助",
                "",
                "数据来自 puddle.farm，段位和头像以该站页面为准。",
            ]
        )

    @filter.event_message_type(filter.EventMessageType.ALL, priority=15)
    async def on_mention_command(self, event: AstrMessageEvent):
        if not self._should_handle(event):
            return

        self._reload_settings()
        text = self._extract_command_text(event)
        cmd, args = self._match_command(text)
        if not cmd:
            return

        try:
            if cmd == "tokon帮助":
                yield event.plain_result(self._help_text())
            elif cmd == "tokon解绑":
                async for result in self._handle_unbind(event):
                    yield result
            elif cmd == "tokon绑定":
                async for result in self._handle_bind(event, args):
                    yield result
            elif cmd in {"tokon排行", "tokon排行榜"}:
                async for result in self._handle_board(event, args):
                    yield result
            elif cmd == "tokon胜率":
                async for result in self._handle_rates(event, args):
                    yield result
            elif cmd == "tokon使用率":
                async for result in self._handle_usage(event, args):
                    yield result
            elif cmd in {"tokon对局", "tokon最近对局"}:
                async for result in self._handle_recent(event, args):
                    yield result
            else:
                async for result in self._handle_query(event, args):
                    yield result
        except PuddleError as exc:
            yield event.plain_result(str(exc))
        except Exception:
            logger.exception("漫威斗魂查询失败")
            yield event.plain_result("查询失败，请稍后再试。")
        event.stop_event()

    async def _handle_unbind(self, event: AstrMessageEvent):
        sender = self._sender_id(event)
        if not sender:
            yield event.plain_result("没有读到你的用户 ID，无法解绑。")
            return
        bindings = self._load_bindings()
        if sender not in bindings:
            yield event.plain_result("你还没有绑定漫威斗魂玩家。")
            return
        removed = bindings.pop(sender)
        _write_json(self.bindings_path, bindings)
        name = removed.get("name") if isinstance(removed, dict) else ""
        label = f"：{name}" if name else ""
        yield event.plain_result(f"已解除绑定{label}。")

    async def _handle_bind(self, event: AstrMessageEvent, args: str):
        if self._cooling_down(event):
            yield event.plain_result("查询有点频繁，请稍后再试。")
            return
        query = args.strip()
        if not query:
            yield event.plain_result("用法：tokon绑定 <玩家名或ID>")
            return
        self._mark_query(event)
        profile, message = await self._resolve_query(query)
        if message and profile is None:
            yield event.plain_result(message)
            return
        if profile is None:
            yield event.plain_result("没有绑定到玩家。")
            return
        sender = self._sender_id(event)
        if not sender:
            yield event.plain_result("没有读到你的用户 ID，无法绑定。")
            return
        bindings = self._load_bindings()
        bindings[sender] = {
            "player_id": profile.player_id,
            "name": profile.name,
            "platform": profile.platform,
        }
        _write_json(self.bindings_path, bindings)
        prefix = f"已绑定 {profile.name}"
        async for result in self._send_card(event, profile, prefix):
            yield result

    async def _handle_query(self, event: AstrMessageEvent, args: str):
        if self._cooling_down(event):
            yield event.plain_result("查询有点频繁，请稍后再试。")
            return
        query = args.strip()
        if not query:
            sender = self._sender_id(event)
            stored = self._load_bindings().get(sender) if sender else None
            if not isinstance(stored, dict) or not stored.get("player_id"):
                yield event.plain_result("用法：tokon <玩家名或ID>\n绑定自己：tokon绑定 <玩家名或ID>")
                return
            query = str(stored["player_id"])
        self._mark_query(event)
        profile, message = await self._resolve_query(query)
        if message and profile is None:
            yield event.plain_result(message)
            return
        if profile is None:
            yield event.plain_result("没有找到这个玩家。")
            return
        async for result in self._send_card(event, profile):
            yield result

    def _parse_board_args(self, args: str) -> tuple[str, int, bool]:
        character_parts: list[str] = []
        limit = 10
        clamped = False
        for token in args.split():
            if token.isdigit():
                limit = int(token)
                continue
            character_parts.append(token)
        if limit < 1:
            limit = 1
        if limit > _BOARD_LIMIT:
            limit = _BOARD_LIMIT
            clamped = True
        return " ".join(character_parts), limit, clamped

    def _parse_rate_args(self, args: str) -> tuple[str, bool]:
        master_only = False
        parts: list[str] = []
        for token in args.split():
            folded = token.casefold()
            if token in {"大师", "宗师"} or folded == "master":
                master_only = True
            elif token in {"全部", "全段"} or folded == "all":
                master_only = False
            else:
                parts.append(token)
        return " ".join(parts), master_only

    async def _images_by_url(self, urls: list[str]) -> dict[str, Any]:
        unique: list[str] = []
        seen: set[str] = set()
        for url in urls:
            if url and url not in seen:
                seen.add(url)
                unique.append(url)
        images = await self._load_images(unique)
        return {url: image for url, image in zip(unique, images) if image is not None}

    async def _send_image(self, event: AstrMessageEvent, path: str, note: str = ""):
        chain = [Comp.Image.fromFileSystem(path)]
        if note:
            chain.append(Comp.Plain(note))
        try:
            yield event.chain_result(chain)
        except Exception:
            logger.exception("chain 发图失败，回退 image_result")
            yield event.image_result(path)
            if note:
                yield event.plain_result(note)

    async def _handle_board(self, event: AstrMessageEvent, args: str):
        if self._cooling_down(event):
            yield event.plain_result("查询有点频繁，请稍后再试。")
            return
        character_query, limit, clamped = self._parse_board_args(args)
        character_key = ""
        character_label = "全角色"
        if character_query:
            english = resolve_character(character_query)
            character_key = character_id(character_query) or ""
            if not english or not character_key:
                yield event.plain_result(f"没有找到角色「{character_query}」。")
                return
            character_label = character_zh(english)
        self._mark_query(event)
        cache_key = f"board:{character_key or 'all'}"
        cached = self._cache_get(cache_key)
        if cached is None:
            rows, updated = await self.client.leaderboard(character_key)
            cached = (rows, updated)
            self._cache_set(cache_key, cached)
        rows, updated = cached
        shown = list(rows[:limit])
        if not shown:
            yield event.plain_result("这个排行榜还没有玩家。")
            return
        portrait_urls = [member.portrait_url for row in shown for member in row.members]
        portraits = await self._images_by_url(portrait_urls)
        icons = await self._images_by_url([row.rank_icon_url for row in shown])
        title = "排行榜"
        subtitle = f"{character_label} · 队长位 · 前{len(shown)}"
        if character_label == "全角色":
            subtitle = f"全角色 · 前{len(shown)}"
        out_path = os.path.join(
            self.card_dir,
            f"board_{character_key or 'all'}_{limit}_{int(time.time() * 1000)}.png",
        )
        await asyncio.to_thread(
            render_leaderboard,
            shown,
            out_path,
            title,
            subtitle,
            portraits,
            icons,
            character_zh,
            rank_zh,
            updated,
        )
        self._sweep_temp_files()
        note = f"最多显示前 {_BOARD_LIMIT} 名。" if clamped else ""
        async for result in self._send_image(event, out_path, note):
            yield result

    def _rate_subtitle(self, report, master_only: bool) -> str:
        cohort = "大师" if report.master_only or master_only else "全部对局"
        days = f"近{report.days}天" if report.days else "近30天"
        matches = f" · {report.matches}场" if report.matches else ""
        return f"{days}{matches} · {cohort}"

    async def _handle_rates(self, event: AstrMessageEvent, args: str):
        if self._cooling_down(event):
            yield event.plain_result("查询有点频繁，请稍后再试。")
            return
        character_query, master_only = self._parse_rate_args(args)
        english = ""
        if character_query:
            english = resolve_character(character_query) or ""
            if not english:
                yield event.plain_result(f"没有找到角色「{character_query}」。")
                return
        self._mark_query(event)
        cache_key = f"rates:{'master' if master_only else 'all'}"
        report = self._cache_get(cache_key)
        if report is None:
            report = await self.client.winrate(master_only)
            self._cache_set(cache_key, report)
        subtitle = self._rate_subtitle(report, master_only)
        if english:
            row = next(
                (item for item in report.rows if item.character.casefold() == english.casefold()),
                None,
            )
            if row is None:
                yield event.plain_result(f"胜率表里没有{character_zh(english)}。")
                return
            portraits = await self._images_by_url([row.portrait_url])
            out_path = os.path.join(
                self.card_dir,
                f"rates_{character_id(english) or 'x'}_{'master' if master_only else 'all'}_{int(time.time() * 1000)}.png",
            )
            await asyncio.to_thread(
                render_character_rates,
                row,
                out_path,
                f"{character_zh(english)} 站位胜率",
                subtitle,
                portraits.get(row.portrait_url),
                POSITIONS,
                report.updated,
            )
        else:
            portraits = await self._images_by_url([row.portrait_url for row in report.rows])
            out_path = os.path.join(
                self.card_dir,
                f"rates_all_{'master' if master_only else 'all'}_{int(time.time() * 1000)}.png",
            )
            await asyncio.to_thread(
                render_position_board,
                report.rows,
                out_path,
                "角色站位胜率",
                subtitle,
                portraits,
                POSITIONS,
                character_zh,
                True,
                report.updated,
            )
        self._sweep_temp_files()
        async for result in self._send_image(event, out_path):
            yield result

    def _stats_subtitle(self, report, master_only: bool, extra: str = "") -> str:
        cohort = "大师" if report.master_only or master_only else "全部对局"
        days = f"近{report.days}天" if report.days else "近30天"
        matches = f" · {report.matches}场" if report.matches else ""
        teams = f" · {report.teams}支队伍" if report.teams else ""
        tail = f" · {extra}" if extra else ""
        return f"{days}{matches}{teams} · {cohort}{tail}"

    def _parse_usage_args(self, args: str) -> tuple[str, bool, str]:
        kinds = {
            "站位": "position",
            "位置": "position",
            "总体": "overall",
            "整体": "overall",
            "角色": "overall",
            "队伍": "composition",
            "组合": "composition",
        }
        kind = "position"
        master_only = False
        for token in args.split():
            if token == "大师" or token.casefold() == "master":
                master_only = True
                continue
            mapped = kinds.get(token)
            if mapped is None:
                return "", False, "用法：tokon使用率 [站位|总体|队伍] [大师]"
            kind = mapped
        return kind, master_only, ""

    async def _handle_usage(self, event: AstrMessageEvent, args: str):
        if self._cooling_down(event):
            yield event.plain_result("查询有点频繁，请稍后再试。")
            return
        kind, master_only, error = self._parse_usage_args(args)
        if error:
            yield event.plain_result(error)
            return
        self._mark_query(event)
        cache_key = f"usage:{kind}:{'master' if master_only else 'all'}"
        report = self._cache_get(cache_key)
        if report is None:
            report = await self.client.popularity(kind, master_only)
            self._cache_set(cache_key, report)
        if not report.rows:
            yield event.plain_result("没有读到角色使用率。")
            return
        stamp = int(time.time() * 1000)
        cohort = "master" if master_only else "all"
        if kind == "overall":
            portraits = await self._images_by_url([row.portrait_url for row in report.rows])
            out_path = os.path.join(self.card_dir, f"usage_overall_{cohort}_{stamp}.png")
            await asyncio.to_thread(
                render_usage,
                report.rows,
                out_path,
                "角色使用率",
                self._stats_subtitle(report, master_only, "总体"),
                portraits,
                character_zh,
                report.updated,
            )
        elif kind == "composition":
            shown = list(report.rows[:_COMP_USAGE_LIMIT])
            portraits = await self._images_by_url(
                [member.portrait_url for row in shown for member in row.members]
            )
            out_path = os.path.join(self.card_dir, f"usage_comp_{cohort}_{stamp}.png")
            await asyncio.to_thread(
                render_compositions,
                shown,
                out_path,
                "队伍使用率",
                self._stats_subtitle(report, master_only, f"前{len(shown)}"),
                portraits,
                report.updated,
            )
        else:
            portraits = await self._images_by_url([row.portrait_url for row in report.rows])
            out_path = os.path.join(self.card_dir, f"usage_pos_{cohort}_{stamp}.png")
            await asyncio.to_thread(
                render_position_board,
                report.rows,
                out_path,
                "角色使用率",
                self._stats_subtitle(report, master_only, "按站位"),
                portraits,
                POSITIONS,
                character_zh,
                False,
                report.updated,
            )
        self._sweep_temp_files()
        async for result in self._send_image(event, out_path):
            yield result

    def _parse_recent_args(self, args: str) -> tuple[str, int, bool, bool]:
        parts: list[str] = []
        limit = _RECENT_DEFAULT
        explicit = False
        clamped = False
        for token in args.split():
            if not explicit and token.isdigit() and len(token) <= 3:
                limit = int(token)
                explicit = True
                continue
            parts.append(token)
        if limit < 1:
            limit = 1
        if limit > _RECENT_LIMIT:
            limit = _RECENT_LIMIT
            clamped = True
        return " ".join(parts), limit, clamped, explicit

    async def _resolve_player(self, query: str) -> tuple[Optional[PlayerProfile], list[str], str]:
        query = " ".join(query.split())
        if not query:
            return None, [], "请发送玩家名或 ID。"
        if len(query) > 80:
            return None, [], "名字太长了。"
        id_match = _PLAYER_QUERY_RE.fullmatch(query)
        if id_match:
            roster = (id_match.group(2) or "").strip()
            names: list[str] = []
            if roster:
                names, unknown = resolve_roster(roster)
                if unknown or not names:
                    return None, [], f"没有找到角色「{unknown or roster}」。"
            return await self._profile(id_match.group(1)), names, ""
        hits = await self._search(query)
        chosen = _choose_exact(hits, query)
        if chosen:
            return await self._profile(chosen.player_id), [], ""
        parts = query.split()
        if len(parts) >= 2:
            for size in range(min(4, len(parts) - 1), 0, -1):
                name = " ".join(parts[:-size])
                roster = " ".join(parts[-size:])
                names, unknown = resolve_roster(roster)
                if unknown or not names:
                    continue
                name_hits = await self._search(name)
                picked = _choose_exact(name_hits, name)
                if picked is None and len(name_hits) == 1:
                    picked = name_hits[0]
                if picked:
                    return await self._profile(picked.player_id), names, ""
        if not hits:
            return None, [], f"没有找到「{query}」。"
        if len(hits) == 1:
            return await self._profile(hits[0].player_id), [], ""
        return None, [], self._hits_text(hits)

    async def _handle_recent(self, event: AstrMessageEvent, args: str):
        if self._cooling_down(event):
            yield event.plain_result("查询有点频繁，请稍后再试。")
            return
        query, limit, clamped, explicit = self._parse_recent_args(args)
        if not query:
            sender = self._sender_id(event)
            stored = self._load_bindings().get(sender) if sender else None
            if not isinstance(stored, dict) or not stored.get("player_id"):
                yield event.plain_result(
                    "用法：tokon对局 <玩家名或ID> [角色] [数量]\n"
                    "默认 4 组，最多 20。例如 tokon对局 EX PLAYER 10"
                )
                return
            query = str(stored["player_id"])
        self._mark_query(event)
        profile, names, message = await self._resolve_player(query)
        if message and profile is None:
            yield event.plain_result(message)
            return
        if profile is None:
            yield event.plain_result("没有找到这个玩家。")
            return
        shown = list(profile.recent)
        if names:
            wanted = {name.casefold() for name in names}
            shown = [
                row
                for row in shown
                if wanted <= {member.name.casefold() for member in row.own_team}
            ]
        short = len(shown) < limit
        shown = shown[:limit]
        if not shown:
            if names:
                yield event.plain_result(f"最近对局里没有包含{team_zh(names)}的记录。")
                return
            yield event.plain_result("没有读到最近对局。")
            return
        portrait_urls = [
            member.portrait_url
            for row in shown
            for member in [*row.own_team, *row.opponent_team]
        ]
        portraits = await self._images_by_url(portrait_urls)
        icons = await self._images_by_url([row.rank_icon_url for row in shown])
        bits = [profile.name]
        if profile.platform:
            bits.append(profile.platform)
        if names:
            bits.append(team_zh(names))
        bits.append(f"{len(shown)}组")
        out_path = os.path.join(
            self.card_dir,
            f"recent_{profile.player_id}_{int(time.time() * 1000)}.png",
        )
        await asyncio.to_thread(
            render_recent,
            shown,
            out_path,
            "最近对局",
            " · ".join(bits),
            portraits,
            icons,
            profile.updated,
        )
        self._sweep_temp_files()
        notes: list[str] = []
        if clamped:
            notes.append(f"最多显示 {_RECENT_LIMIT} 组。")
        if explicit and short:
            notes.append(f"只有这 {len(shown)} 组。")
        async for result in self._send_image(event, out_path, "".join(notes)):
            yield result
