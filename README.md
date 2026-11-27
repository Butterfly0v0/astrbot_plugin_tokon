# astrbot_plugin_tokon

AstrBot 插件：查询 [puddle.farm](https://puddle.farm/tokon) 上的漫威斗魂（MARVEL Tōkon: Fighting Souls）玩家段位，并回复一张带立绘和队伍头像的资料卡。

指令都以 `tokon` 开头，不会占用「查询」「帮助」「绑定」或 `TOP8`。

## 安装

```bash
cd AstrBot/data/plugins
git clone https://github.com/Butterfly0v0/astrbot_plugin_tokon.git
```

重载插件。依赖见 `requirements.txt`（`aiohttp`、`pillow`）。

## 用法

群聊里需要 @ 机器人。

| 指令 | 说明 |
|------|------|
| `tokon <玩家名或ID>` | 查询玩家。胜率默认是近 1 个月的全部队伍 |
| `tokon <玩家名或ID> <角色>` | 改看包含这些角色、场次最多的那支队伍 |
| `tokon` | 查询已绑定的玩家 |
| `tokon绑定 <玩家名或ID>` | 绑定玩家 |
| `tokon解绑` | 解除绑定 |
| `tokon排行 [角色] [人数]` | 排行榜图片。按队长位筛选，默认前 10，最多 50 |
| `tokon胜率 [角色] [大师]` | 四个站位的胜率。不写角色则发送全部角色 |
| `tokon使用率 [站位\|总体\|队伍] [大师]` | 近 30 天的角色出场占比。队伍显示常见组合的前 15 |
| `tokon对局 [玩家] [角色] [数量]` | 最近对局。默认 4 组，最多 20。`tokon最近对局` 同样可用 |
| `tokon帮助` | 查看说明 |

角色名可以用简中、常见别称或英文，例如 `死侍`、`美队`、`Spider-Man`。段位显示为青铜、白银、黄金、白金、钻石、振金和大师，分阶保留数字。

站位对应网站上的 Leader、Shooter、Vertical、Assault，显示为队长、射击、垂直、突击。

## 配置

| 配置项 | 说明 |
|--------|------|
| `request_timeout_sec` | 访问 puddle.farm 的超时，默认 20 秒 |
| `cache_sec` | 同一玩家的缓存时间，默认 60 秒 |
| `cooldown_sec` | 每个用户的查询间隔，默认 5 秒。帮助和解绑不受限 |
| `max_results` | 重名时最多列出几位玩家，默认 5 |
| `card_keep_hours` | 生成的图片保留多久，默认 24 小时，并且最多留 30 张 |
| `image_keep_days` | 下载的立绘和头像多久没用就删，默认 7 天 |

## 更新记录

见 [CHANGELOG.md](./CHANGELOG.md)。
