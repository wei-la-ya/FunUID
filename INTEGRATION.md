# FunUID 整体系统关联

> 这份文档描述「一条消息从 QQ 进来，到 FunUID 处理完发回去」的完整链路，
> 以及每一跳的字段契约、配置开关和常见故障对照。
> 插件内部设计见 [DESIGN.md](DESIGN.md)，用法见 [README.md](README.md)。

---

## 1. 拓扑

```
QQ 客户端
   │  (官方机器人 API / WebSocket)
   ▼
QQBotfork           E:\bot\Yunzai\plugins\QQBotfork      ← 适配器，仓库 m0_69204072/QQBotfork
   │  SDK: qq-official-bot@1.2.3
   ▼
Yunzai (TRSS)       E:\bot\Yunzai                        ← Bot 事件循环 / 插件加载
   │  Bot.on('message') → makeGSUidReportMsg
   ▼
ws-plugin           E:\bot\Yunzai\plugins\ws-plugin      ← 桥接，仓库 m0_69204072/ws-plugin-fork
   │  WebSocket
   ▼
GsCore              E:\bot\gsuid_core  (.venv)           ← 框架：触发器 / 权限 / 数据库 / WebConsole
   │  SV.on_* → 插件处理函数
   ▼
FunUID              D:\code\FunUID  ─(Junction)→  E:\bot\gsuid_core\gsuid_core\plugins\FunUID
   │  utils/* 玩法 + utils/database/models.py
   ▼
SQLite              E:\bot\gsuid_core\data\GsData.db     （表名小写 fun*）
资源                D:\code\FunUID\FunUID\resources\…   （谐音梗图包 / 小猪立绘）
```

反向（回消息）走同一条链：

```
FunUID → GsCore bot.send(List[Message]) → ws-plugin makeGSUidSendMsg
       → QQBotfork send*Msg（markdown raw 模式 + keyboard 段）→ QQ
```

---

## 2. 每一跳的契约

### 2.1 入站：QQ → GsCore

| 环节 | 关键处理 |
| --- | --- |
| SDK | `MessageEvent.parse` 把 `author` / `member` / `mentions` 归一成 `sender`；`removeAt()` 默认会删掉 `<@!openid>` |
| QQBotfork | `makeFriendMessage` / `makeGroupMessage` 组装 Yunzai 事件；补 `sender.nickname`（`author.username`）、`sender.card`（`author.member_nickname`）、`sender.avatar`、`sender.role`（`author.member_role`）、`sender.group_name` |
| ws-plugin | `makeGSUidReportMsg`：`sender: { ...e.sender, user_id, role }`，另算 `user_pm`（主人1 / 群主2 / 管理3 / 成员6） |
| GsCore | `handler.py` 把 `msg.sender` 原样塞进 `Event.sender`（`Dict[str, Any]`，不过滤未知键）；`at` 段命中 `bot_self_id` 才置 `is_tome/at_bot` |

**`Event.sender` 里 FunUID 会用到的键**

| 键 | 来源 | 用途 |
| --- | --- | --- |
| `nickname` | `author.username` | 展示名（回落） |
| `card` | `author.member_nickname` | 群名片（优先展示） |
| `avatar` | `author.avatar` | 头像 |
| `role` | `author.member_role` | owner/admin/member |
| `group_name` | `/v2/groups/{openid}/info`（QQBotfork 拉取并缓存） | 功德榜 / 小猪排行标题 |
| `permissions` | SDK 归一化（群消息恒 `['normal']`） | 无人使用，仅存于事件 |

FunUID 一律通过 `utils/event_fields.py` 取：`sender_name` / `sender_avatar` / `group_name` / `short_uid`。

### 2.2 出站：消息段与按钮

`utils/msg.py` 的 `panel(content, rows)` 产出 `[markdown, buttons]` 两条 Message。

**按钮 action（严格按 GsCore 定义）**

```
GsCore action=1（回调） → ws-plugin 'input'    → QQBotfork type=1（回调，bot 侧存 data）
GsCore action=2（命令） → ws-plugin 'callback' → QQBotfork type=2 + enter（点击=用户发这段文本）
```

| 用途 | action | 效果 |
| --- | --- | --- |
| 普通命令按钮（敲/钓鱼/今日小猪/查看答案…） | `2` | 点击直接发送 data，可重复点 |
| 格子按钮（舒尔特 `st|sid|nonce|num`、找守岸人 `sk|sid|nonce|名字`） | `1` | 回调注入 payload |

`_button_payload()` 额外补 `enter = (action == 2)`，让命令按钮在私聊里点一下就走。

**图片**

- 本地图 → `Message(type="image", data="base64://…")`，桥接端上传后内嵌进同一条 Markdown
- Markdown 里的 `![](url)` 只认 http(s)，所以谐音梗题面用远程 URL 兜底表
- 立绘透明区先合到卡片底色再切圆角（否则透明像素 RGB=0 会露黑底）

### 2.3 触发链

```
on_fullmatch("敲")             → funuid_woodfish.knock
on_regex("^抢答\s+(.+)$")      → 谐音梗答题（裸「抢答」= 手速赛）
on_regex("^st\|sid\|nonce\|num$") → 舒尔特点击
on_regex("^sk\|sid\|nonce\|名字$") → 找守岸人点击
```

`nonce` 用 `secrets.token_hex(4)`，`compare_digest` 校验；手打裸命令或伪造 payload 一律静默忽略。

---

## 3. 配置矩阵

| 位置 | 键 | 作用 |
| --- | --- | --- |
| `config/QQBot.yaml` | `markdown: {<self_id>: raw}` | **必须开**，否则按钮被单独发成 keyboard 帧，QQ 报 `40034011 无效 markdown content` |
| `config/QQBot.yaml` | `bot.removeAt` | 默认删 `<@!id>`；设 `false` 才保留 at 段（GsCore 的 `at_bot` 依赖它，但 bot 的 openid ≠ appid，仍需适配） |
| `config/QQBot.yaml` | `sendButton` | 未开全局 MD 时是否单独发按钮 |
| FunUID 配置 | `grid_callback_button` | `true`=格子用回调按钮；`false`=退化成命令按钮 |
| FunUID 配置 | `shore_*` / `schulte_*` / `xieyin_*` / `pig_*` / `fish_*` / `race_*` / `woodfish_*` | 各玩法开关与数值 |
| 代码内常量 | `GROUP_INFO_TTL` | QQBotfork 群名缓存 30 天 |

---

## 4. 数据与资源

| 类别 | 位置 | 说明 |
| --- | --- | --- |
| 玩法账本 | `GsData.db` 的 `funmerit` / `funfishrecord` / `funkeybox` / `funracestreak` / `funxieyinscore` / `funpigdaily` / `funpigcollection` / `funpigroast` / `funpigcharge` / `funschulterecord` / `funshorescore` / `funchatstat` / `funsuperpower*` | 18 张表，表名小写 |
| 谐音梗题库 | `resources/xieyin_levels.json`（1935 题） | 与 xyg 题库逐条重合 |
| 谐音梗图包 | `data/FunUID/xieyin_images/`（4542 张 200×114，数据目录、不进 git） | 外置 CNB `weila.icu/xieyingeng-image`（仅图），启动/同步浅克隆补齐；题库 json 唯一在 `resources/xieyin_levels.json` |
| 小猪资源 | `resources/pig_resources/manifest.json`（266 文件 14.1 MB） | 启动同步到 `data/FunUID/pig_resources` |
| 群名缓存（Yunzai 侧） | `E:\bot\Yunzai\data\qqbot-group-names.db` | 表 `group_info(group_id, group_name, updated_at)` |

---

## 5. 故障对照表

| 现象 | 根因 | 处理 |
| --- | --- | --- |
| `40034011 无效 markdown content` | QQBot.yaml 没给该 bot 开 `markdown: raw`，按钮单独成帧 | 加 `markdown: {<self_id>: raw}` |
| 按钮点了没反应 | action 与桥接映射不匹配（历史反转问题） | 普通按钮 `2`、格子按钮 `1`；改 ws-plugin 的 `toGSButton` 时两边一起改 |
| 点击显示「这局已经结束了」 | 结算任务被自己 cancel，结果没发出去 | `_drop()` 跳过 `asyncio.current_task()` |
| 找守岸人冷却中没提示 | 命令层丢了 `start()` 的返回值 | `if messages: await bot.send(messages)` |
| 立绘黑底 | `putalpha(mask)` 覆盖了原 alpha | 先 `alpha_composite` 到卡片底色再切圆角 |
| 群名一直是空 | payload 无 `group_name`；需另调 `/v2/groups/{openid}/info` | QQBotfork 已带 30 天缓存；首条消息可能还没有 |
| 昵称显示「群友1234」 | 适配器没给 `nickname`/`card` | 检查 QQBotfork 的 sender 映射 |
| 投票报 `NOT NULL constraint failed: funsuperpowervote.group_id` | 老库有该列、模型没有 | 模型补字段 + 插件自建 schema 补列 |
| 谐音梗战绩 500 | 老库缺 `robbed`/`failed` 列 | `_FUNUID_SCHEMA_PATCHES` 自动补 |
| 手速赛开不了新一轮 | 过期但无人抢的轮次仍占着 `ROUNDS` | `start_round` 里先判过期并作废 |

---

## 6. 已知限制

1. **core 不落库群名**：`CoreGroup.group_name` 仍为空，WebConsole 群列表、AI 群名上下文看不到；群名只在 `Event.sender` 与 FunUID 展示里生效。
2. **谐音梗 664 道无图题**：只发文字题面。
3. **进程内状态**：谐音梗当前题、舒尔特/找守岸人对局都在内存，重启即失效（积分与战绩已落库）。
4. **回调按钮的一次性**：QQBotfork 的回调表默认 `once=true` 且 5 分钟 TTL，所以格子按钮适合「一局点一次」；需要连点的场景请用命令按钮。
5. **群名首条缺失**：某群第一次收到消息时缓存为空，后台拉取完成后从第二条起生效。
