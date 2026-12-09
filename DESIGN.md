# FunUID 设计文档

> 从 Yunzai 版（`qqbot-fun-plugin`）迁移到 GsCore 的完整记录：
> 做了什么、为什么这么做、踩了哪些坑。

---

## 0. 迁移总览

| | Yunzai 版 | GsCore 版 |
| --- | --- | --- |
| 存储 | 扁平 JSON KV（`store.js`） | SQLModel 表（11 张） |
| 发消息 | `e.reply([markdown段, button段])` | `bot.send([Message(markdown), Message(buttons)])` |
| 按钮 | `{text, callback, once:false}` | `Button(text, data, pressed_text)` |
| 配置 | 手写 `config.json` + 自己 merge | `StringConfig` + `CONFIG_DEFAULT`，WebConsole 可视编辑 |
| 帮助 | 无 | `register_help` + `get_new_help` 出图 |
| 状态 | 无 | `register_status` 挂到 `core状态` |
| 后台 | 无 | `@site.register_admin` 十一张表可视管理 |
| 定时 | 无（靠日期 key） | 无（保留日期 key 的方案） |

**核心逻辑 100% 保留**：98 条鱼、稀有度权重、世界事件槽位算法、抢答状态机、审核链、报告分词。

---

## 1. 目录结构

```
FunUID/                          ← 插件根（仓库名）
├── __init__.py                  ← 外壳，留空
├── __nest__.py                  ← 空文件，声明嵌套加载
├── pyproject.toml
├── ruff.toml / .vscode/
├── ICON.png
├── resources/
│   ├── superpower_seed.json     ← 927 道题库种子
│   ├── xieyin_levels.json       ← 1935 道谐音梗题库（移植自 xieyin-plugin）
│   ├── pig.json                 ← 165 只小猪图鉴（移植自 rollpig-plus）
│   └── xieyin_images/           ← 可选：谐音梗双格图（默认不存在，纯文字题面）
├── tools/                        ← 开发期自检脚本
└── FunUID/                       ← 内层同名包
    ├── __init__.py               ← Plugins(...) 声明插件（无前缀）
    ├── __full__.py               ← 空文件
    ├── version.py
    ├── funuid_fish/              ← 钓鱼命令
    ├── funuid_woodfish/          ← 木鱼命令（含上香）
    ├── funuid_shop/              ← 商店命令（积分/功德都在这花）
    ├── funuid_superpower/        ← 超能力命令
    ├── funuid_xieyin/            ← 谐音梗命令
    ├── funuid_pig/               ← 今日小猪命令
    ├── funuid_schulte/           ← 舒尔特方格命令
    ├── funuid_shore/             ← 找守岸人命令
    ├── funuid_sign/              ← 每日签到
    ├── funuid_profile/           ← 昵称/头像缓存
    ├── funuid_food/              ← 吃什么
    ├── funuid_daily/             ← 每日密码
    ├── funuid_hub/               ← 系统主页
    ├── funuid_help/              ← 帮助
    ├── funuid_config/            ← 配置
    └── utils/                    ← 全部业务逻辑
        ├── data.py               ← 常量（鱼/水域/事件/香档/宝箱等级）
        ├── logic.py              ← 纯函数（事件/抽取/Markdown）
        ├── msg.py                ← 消息构造
        ├── database/models.py    ← 18 张表 + 查询方法
        ├── resource/RESOURCE_PATH.py
        ├── fish.py / woodfish.py
        ├── shop.py               ← 商店目录 + 购买结算
        ├── points.py / signin.py
        ├── superpower.py
        ├── xieyin.py / pig.py    ← 移植玩法
        ├── schulte.py            ← 舒尔特方格（对局在内存）
        ├── shore.py              ← 找守岸人（延迟出现 + 超时判负）
        ├── pig_resource.py       ← 小猪资源同步（官方清单）
        ├── card.py               ← 卡片排版（小猪卡 / 结果卡 / 图鉴 / 题面）
        └── hub.py                ← 串联层（钱包 / 开箱 / 世界事件）
```

---

## 2. 架构分层

```
funuid_xxx/__init__.py   命令层：只做「收参数 → 调 logic → bot.send」
        ↓
utils/*.py               业务层：拼面板、算结果
        ↓
utils/database/models.py 数据层：所有 SQL 都在 classmethod 里
        ↓
utils/logic.py           纯函数层：无 IO，可单测
```

**为什么这么分**：三层都能单独测。`test_logic.py` 测纯函数，`test_db.py` 测数据层，
`test_panels.py` 测业务层产出的消息。一共 273 项断言，全都不需要启动 Bot。

### 2.1 代码红线执行情况

按 skill §17 自查过，逐条对应：

| 红线 | 本插件做法 |
| --- | --- |
| 禁止 `try/except` | **零处**（超能力的「用户自定义正则」也因此改成了子串关键词） |
| 禁止 `cast()` | 零处 |
| 禁止 `type: ignore` 掩盖自身代码 | 零处 |
| 禁止 `getattr(obj, name, default)` | 零处；配置读取用 `isinstance` 守卫到具体 `Gs*Config` 类型 |
| 禁止 `Any` | 零处；动态结构用 `TypedDict`（`Question` / `ModerationResult`） |
| 禁止同步阻塞函数 | 零处；全部 `async`，IO 走 `httpx`/框架封装 |

一处需要说明的：`dict.get(key, meaningful_default)` 仍在使用，但只出现在
**计数聚合**（`word_map.get(word, 0) + 1`）和**查表默认值**（`bonus.get(rarity, 1)`）这类
语义明确的场合，默认值本身有业务含义；不用它来掩盖「键应该存在但不存在」的类型漏洞。

---

## 3. 数据模型

原 Yunzai 版用扁平 JSON KV，迁到 GsCore 后改成 SQLModel。18 张表：

| 表 | 主键维度 | 说明 |
| --- | --- | --- |
| `FunMerit` | user + bot + group | 功德账本 |
| `FunFishRecord` | + fish_id | 图鉴，每条鱼一行 |
| `FunFishStat` | user + bot + group | 竿数 / 钓点 / 抛竿券 |
| `FunKeybox` | user + bot + group | 碎片 / 钥匙 / 开箱数 |
| `FunSuperpower` | bot + day | 当日题目（一天一条，全局） |
| `FunSuperpowerVote` | bot + day + user | 每人每天一条（等价原版 `user{}`） |
| `FunSuperpowerComment` | bot + day + seq | 评论 + 审核状态（`seq` 为当天编号） |
| `FunXieyinScore` | user + bot + group | 谐音梗积分（等价原版 `zset` + `hash`） |
| `FunPigDaily` | user + bot + date | 今日小猪（每天一只，抽过不改） |
| `FunPigCollection` | user + bot + pig_id | 猪圈图鉴：`copies` / `growth_bonus` |
| `FunPigRoast` | 一行一次烤 | 烤猪流水，排行榜与被烤统计的来源 |
| `FunPigCharge` | user + bot | 烤群友配额 + 上次结算时间 |
| `FunSchulteRecord` | 一行一次完成 | 舒尔特用时；排行取每人最快 |
| `FunShoreScore` | user + bot | 找守岸人积分 / 成功 / 失败 / 最快 / 上次开局时间（冷却） |

### 3.1 三个设计决定

**① 一行一实体，不做 JSON 塞字段**

原版图鉴是 `{"p01": 3, "r07": 1}` 一个对象。迁过来变成每鱼一行。
好处是 WebConsole 能直接看/改单条，坏处是查询变多——但图鉴最多 1050 行，无所谓。

**② 列表型字段存字符串**

`FunChatStat.hours`（24 小时分布）和 `words`（高频词）序列化成 `"0,0,3,..."` 和 `"加班:12,bug:3"`。
不嵌 JSON 列，是为了让 WebConsole 能直接显示，也避免 SQLModel 的 JSON 列类型兼容问题。

**③ 所有写操作都在 model 的 classmethod 里**

不在业务层直接改字段再"指望它保存"。因为 `@with_session` 每次开新 session，
跨调用改内存对象不保证落库。所以有 `add_fragment` / `use_key` / `consume_cast` 这种
「读改写包成一个方法」的写法。

这是**踩过的坑**：最初测试里直接 `box.keys += 1`，结果读回来还是 0。

---

## 4. 消息与按钮

### 4.1 Markdown 必须用 dict

```python
# ✅ 正确
Message(type="markdown", data={"content": content})

# ❌ 错误：GsCore 会把它当模板字符串匹配，匹配失败就原样发出，QQ 拒绝
MessageSegment.markdown(content)
```

依据是 Core 自带插件 `MdAtTool/__init__.py` 的注释：

> 必须直接构造 `Message(type="markdown", data={"content": ...})`，
> **不能**用 `MessageSegment.markdown(字符串)`——后者的 data 是字符串，
> SDK 会把字符串塞进官方 API 的 markdown 字段导致发送失败（要求 {content} 对象）。

`utils/msg.py` 里 `md_message()` 统一了这个构造。

### 4.2 按钮 data = 用户会打的那句话

```python
Button(text="抛竿", data="抛竿", pressed_text="抛竿")
```

`data` 会作为**用户消息**重新走一遍触发器。所以：

- 不能带 `#`（`command_start` 默认空）
- 不能带插件前缀（本插件无前缀，写了也没人认）
- 必须能被某条命令命中

这条规则写了专门的检查脚本 `check_button_targets.py`，扫描全部 141 个按钮验证落点。

### 4.2b 命令按钮 vs 回调按钮（`action` 字段）

框架 skill《按钮与 Markdown 适配》§6.2 / §8.3 的定义：

| `action` | 点击后发生什么 |
| --- | --- |
| `2` 命令按钮 | 等于用户**发送 `data` 这段文本**，直接进命令链 |
| `1` 回调按钮 | 平台发**交互/通知事件**（QQ 官方是 `InteractionCreateEvent`），适配器取出 `button_data` 当文本上报，再走命令链 |
| `0` 跳转链接 | 打开 URL |
| `-1` 自适应 | 多数平台按 `2` 处理 |

**容易搞混的点**：平台随机生成的是**交互事件 id**（适配器拿它 `put_interaction(ev.id, code=0)` 应答），
不是我们的 `data`。`data` 永远是我们自己写的那串文本，所以「点格子 → 发 `st|sid|7` → 正则命中」
这条路在两种按钮上都成立。

### 4.2c 按钮 action：1 回调 / 2 命令（端到端固定）

`gsuid_core/message_models.py`：

```python
action: Literal[-1, 0, 1, 2] = -1  # 0跳转按钮，1回调按钮，2命令按钮, 【-1自适应】
```

桥接链路已按这个定义固定，**不再看 `toCallback`**：

| 层 | 规则 |
| --- | --- |
| QQBot-Plugin（原 QQBotfork）`makeButton` | `input` → **回调**（`action.type=1`，bot 侧存 data，点击注入）；`callback` → **命令**（`action.type=2` + `enter`，点击等于用户发送这段文本）；`link` → `type=0` |
| ws-plugin `toGSButton` | GsCore `1`(回调) → `input`；`2`(命令) → `callback` |
| 本插件 | 普通命令按钮 `action=2`（命令，补 `enter: true`）；格子按钮 `action=1`（回调，`st\|sid\|nonce\|…` 注入） |

SDK 侧（`qq-official-bot`）：`Action.type` 就是 `0/1/2`，`enter` 只对 `type=2` 有意义；
每个按钮的 `id` 是 `randomUUID()`，回调表按这个 id 存，点击事件里的
`resolved.button_id` 与之对应。

--- | --- | --- | --- | --- |
| 无参数命令（木鱼/敲/钓鱼/今日小猪…） | `2` 命令 | `input` + `enter: true` | `type 2` + `enter` | 直接发送命令文本，可重复点 |
| 格子（舒尔特 / 找守岸人） | `1` 回调 | `callback` | `type 1` + 回调表 | 注入 `st\|sid\|nonce\|…` payload |

`enter` 由 `utils/msg.py` 的 `_button_payload` 补：`action == 2` 时为 `true`，
回调 / 跳转按钮为 `false`。`grid_callback_button=False` 时格子退回 `2`（命令按钮）。

--- | --- |
| `守岸人` | 不匹配任何触发器 |
| `sk|守岸人` | 少字段，不匹配 |
| `sk|deadbeef|守岸人` | 少 nonce，不匹配 |
| `sk|deadbeef|cafe1234|守岸人` | 匹配正则，但 nonce 对不上 → 静默忽略（不加分不扣分） |

`nonce` 与 `sid` 都是每局用 `secrets.token_hex(4)` 现生成的 32 bit 随机串，
既不展示也不落日志，所以「手打 payload 冒充点击」需要猜 64 bit，实际做不到；
校验用 `secrets.compare_digest`，且一局结算后 `sid` 立即作废（一次性）。

回调按钮的代价是**依赖适配器实现 skill §8.3 的回调上报**（把 `button_data` 当 text 重新
走命令链）。如果部署的适配器没实现，点击会没反应——这时把 `grid_callback_button` 关掉，
自动退回命令按钮即可。

### 4.3 表格

GFM 管道表格，`logic.md_table()` 生成。三条硬要求（都在代码里强制）：

1. 表头 + 分隔行缺一不可
2. 表格块前后各留空行
3. 单元格里的 `|` 换全角 `｜`，否则劈列

### 4.4 无前缀，以及帮助图 eg 的坑

`get_new_help()` 内部对每条命令做的是 **字符串直接拼接**：

```python
eg = plugin_prefix + command["eg"]     # draw_new_plugin_help.py:432
```

拼接**不加空格**。所以只要给这个插件配了前缀，就必然出问题：

| 配置 | 用户实际要打 | 帮助图显示 |
| --- | --- | --- |
| `force_prefix=["钓"]` + eg `钓 钓鱼` | — | `钓钓 钓鱼` ← 前缀写了两次 |
| `force_prefix=["钓"]` + eg `钓鱼` | `钓钓鱼` | `钓钓鱼` ← 能打，但像口吃 |
| `force_prefix=[]` + eg `钓鱼` | `钓鱼` | `钓鱼` ✅ |

「钓」既是前缀又是「钓鱼 / 钓点」的首字，框架又是纯字符串相加，**没有一种写法能
让前缀形态读起来正常**。结论：`Plugins(prefix=[], force_prefix=[], allow_empty_prefix=True)`，
一条前缀都不配，只有裸命令一种形态。

配套的两条约束：

| 规则 | 原因 |
| --- | --- |
| eg 一律写裸命令，且必须是真实命令词 | 帮助图是用户唯一会照着打的东西 |
| 渲染时显式传 `plugin_prefix=""` | 防止有人把 `get_plugin_available_prefix()` 塞回来 |

另有一个连带问题：**帮助命令不能叫 `帮助`**。无前缀之后 `sv_help` 的
`on_command("帮助")` 会直接盖掉 Core 的 `on_fullmatch("帮助")`（插件一览），
所以改用独有词 `娱乐帮助` / `FunUID帮助` / `funuid帮助`，并且必须是
`on_fullmatch`——`on_command` 会把 `娱乐帮助xxx` 一起吃进去。

`tools/check_help_eg.py` 校验：① eg 没有重复带前缀 ② eg 命中真实触发器
③ 渲染确实传了空 `plugin_prefix`。

改完 help.json 记得清缓存：`data/help/FunUID_6.jpg` 是按插件名 + pm 命名的
磁盘缓存，`get_new_help` 命中就直接返回旧图，删掉并重启 Core 才会重画。

---

## 5. 触发器选择（最关键的一节）

### 5.1 框架的真实匹配语义

读 `gsuid_core/trigger.py` 得到的结论：

```python
if kind == "command":
    if msg.startswith(self._head):   # ← 裸前缀匹配！
        return True
elif kind == "fullmatch":
    if msg == self._head:
        return True
```

`self._head = prefix + keyword`，而本插件 `prefix=""`（允许无前缀），
所以 **`on_command("抢答")` 会匹配 `抢答抢`、`抢答等等`、`抢答战报`**。

### 5.2 因此的命名规则

| 场景 | 用什么 | 原因 |
| --- | --- | --- |
| 有子命令的主命令（`抢答` / `抢答抢`） | **`on_fullmatch`** | 否则主命令吃掉所有按钮 |
| 确实需要带参数的（`评论 xxx` / `超能力赞 3`） | `on_command` | 天然需要前缀匹配 |
| 参数可能缺失的 | `on_command` + 内部判空 | |

**踩过的 4 处真实 bug**（`check_trigger_conflicts.py` 抓出来的）：

- `on_command("功德")` 吃掉 `功德榜`
- `on_command("抢答")` 吃掉 `抢答抢` / `抢答等等` / `抢答战报`
- `on_command("超能力")` 吃掉全部 `超能力*` 按钮
- `on_command("钓鱼")` 吃掉 `钓鱼首页`

全部改成 `on_fullmatch` 后清零。

### 5.3 命令词表

| 分组 | 命令 |
| --- | --- |
| 钓鱼 | 钓鱼 / 抛竿 / 钓点 / 切池塘… / 图鉴 / 钥匙 / 开宝箱 |
| 木鱼 | 木鱼 / 敲 / 连敲十下 / 上香 / 功德榜 |
| 抢答 | 抢答 / 抢答抢 / 抢答等等 / 抢答战报 |
| 报告 | 群报告 / 统计状态 |
| 超能力 | `on_regex(刷新)?[今昨明][日天]超能力` / 按下 / 不按 / 评论 / 查看评论 / 点赞评论 / 点踩评论 |
| 超能力审核（主人） | 待审核评论 / 通过评论 / 拒绝评论 / 一键通过评论 / 通过审核 / 拒绝审核 / 查看待审核 |
| 谐音梗 | 谐音梗挑战 / `on_regex ^抢答\\s+(.+)$` / 查看答案 / 谐音梗排行榜 / 我的战绩 / 结束挑战 |
| 今日小猪 | 今日小猪 / 随机小猪 / 猪圈 / 烤猪 / 烤群友 / 加急生火 / 昨日小猪 / 小猪排行 / 小猪图鉴详情 / 同步小猪资源（主人） |
| 舒尔特 | 开始训练 / 结束训练 / 舒尔特排行 / `on_regex ^st\|([0-9a-f]+)\|(\d+)$`（点格子） |
| 找守岸人 | 找守岸人 / 守岸人战绩 / `on_regex ^sk\|([0-9a-f]+)\|(.+)$`（点角色） |
| 主页 | 首页 / 钱包 / 娱乐帮助 |

**没有跨命令的词**（`功德` 与 `功德榜` 共存但前者是 fullmatch），检查脚本验证 0 冲突。

超能力的「今日/昨日/明日」用 `on_regex` 是因为原版就是一条正则
`^#?(刷新)?[今昨明][日天]超能力$`；框架的 `on_regex` 对去掉前缀后的文本做
`findall`，语义等价。

---

## 6. 世界事件

```python
slot = int(now // (90*60))          # 90 分钟一槽
event = WORLD_EVENTS[hash(slot) % len(WORLD_EVENTS)]
```

用**时间槽 + sha256 哈希**而不是随机数，换来三件事：

1. **天然同步**——所有群、所有机器人算出同一个事件，零存储
2. **不需要 cron**——到点自己变，进程重启不跳变
3. **可预告**——能算「下一场」

`quietEvery=3`：约 1/3 的槽是「☁️ 平静」。**如果加成永久存在就等于没有加成**。

事件只改**收益系数**（`merit` / `rare` / `night`），不改概率表——
否则图鉴进度会被随机天气搞成完全不可预期。

---

## 7. 串联设计

### 7.1 两套货币 + 一家商店

功德与积分不是「金币/积分/鱼币」那种多套货币：它们**产出不重叠、用途不重叠**，
唯一的公共出口是商店（`utils/shop.py`）。

```
功德：木鱼（200/天封顶）/ 钓鱼 → 买断钓点、商店、香火
积分：签到 / 谐音梗 / 舒尔特 / 守岸人 / 小猪 / 卖鱼 → 商店、积分榜
商店：两币同价买 材料 / 钥匙 / 抛竿券 / 符；聚德铃是唯一明码兑换（400 积分 → 100 功德）
```

三条线保证「买→换对面货币」不会变成印钞机：

1. 开箱返还 ≤ 钥匙基准价（默认 30%~80%，热潮也不许超 100%）
2. 鱼饵 50/个，而池塘单竿期望功德只有 2.83
3. 聚德铃 0.25 的汇率比开箱的 0.3~0.8 更差 —— 想换功德，还是得去开箱/钓鱼

**每日上限只限敲木鱼**（`woodfish_daily_cap`）：它不是「功德日上限」，钓鱼、开箱、
香火里程碑都不受它约束。这样玩家不会因为上限到了就退出，还能换玩法继续产出。

### 7.2 钓点用「功德/积分买断」，不是累计门槛

```python
async def unlocked_waters(user_id, bot_id, group_id) -> set[str]   # utils/water.py
def is_water_unlocked(water, unlocked) -> bool:
    return water == "pond" or water in unlocked
```

买断凭证是背包物品 `water_<key>`，一次付费永久有效；价格 = `WATERS[key].unlock_merit`，
**功德与积分同价**（`#解锁钓点 河湾` / `#解锁钓点 河湾 积分`）。

演进过程（两个坑都踩过）：

1. 最早用**可花余额**判定 → 上香/买饵之后已解锁的钓点被锁回去
2. 改成**累计获得功德**（`earned`，只增不减）→ 不会倒退，但玩家没法主动决定
   "先买河湾还是先买钥匙"，而且看着数字觉得"我明明花过钱的"
3. 现在是**消耗制**：花钱买断、写入背包、永久有效。`earned` 只用来展示"累计获得"，
   不再参与解锁判定

### 7.3 碎片挂在已有行为上

碎片不是独立打卡点，而是`抛竿`和`敲`的副产品：

```python
msgs = await do_cast(...)
frag_tip = await maybe_drop_fragment(...)   # 拼到消息末尾
```

这样碎片成了「去玩别的功能」的理由，而不是又一个要单独记着的入口。

### 7.4 开箱 → 抛竿券 → 钓鱼 的闭环

开箱不发鱼，发「稀有抛竿券」（按等级存在 `FunItem`，`ticket_wood` / `ticket_gold` …）。
下一竿自动消耗**最高级**一张，稀有率 ×2（普通）到 ×12（珍品）。

**加成是乘算**：`世界事件 × 券 × 渔汛符`，上限 `RARE_BOOST_CAP = 80`（正常最高 ×72）。
因为 `roll_fish` 只放大非普通鱼的权重，叠满的效果是「普通鱼被挤出去」，
传说率从 0.3% 涨到 1.6%，但期望功德只从 3.4 涨到 9.0 —— 收益在图鉴，不在钱（见 ECOSYSTEM 2.5）。

**箱内是抽的，不是必给**：先掷件数（0~3，普通 40% 空箱、秘银 8%），再逐件抽池子
（同档位券 / 碎片 / 积分 / 同档位钥匙 / 降档券）。功德是另一条线，按钥匙价 30%~80% 保底返现。
必给的话，每天一片碎片就能稳定换 1~3 张券，券的稀缺性直接归零 —— 所以这里必须是概率。

**为什么不在开箱时直接给鱼**：那会让 fishing 和 keybox 互相 import 成环。
券是单向依赖——keybox 只写 `FunItem`，fish 只读和消耗。

**钥匙也只有一本账**：`FunItem` 的 `key_wood` / `key_iron` …；`FunKeybox`
只管碎片、开箱计数和「今天掉没掉片」。早期两处都记账，结果钱包显示 5 把钥匙、
开箱却说没有 —— 现在 `add_fragment` 只报「该合成了」，由 `hub.maybe_drop_fragment`
写给 `FunItem`。

### 7.5 移植玩法不进功德经济

谐音梗与小猪各自带账本：`FunXieyinScore`（群积分）与
`FunPigCollection`（猪圈 EX）。**故意不接功德**：

- 谐音梗是「答题竞速」，接功德会和抢答的收益口径打架；
- 小猪的成长是「收集 + 每日固定」，接功德等于给每天上线发钱，通胀；
- 舒尔特是纯手速成绩，只进自己的全服榜；
- 找守岸人是「+5 / -1」的独立积分，不碰功德，避免和钓鱼的收益口径打架。

两个玩法的入口挂在主页（`utils/hub.py` 的进度表多了「谐音梗积分」「猪圈」两行，
按钮多了谐音梗 / 今日小猪 / 猪圈），保持「一个系统」的门面，但账本分开。

---

## 8. 移植玩法

> 这四个玩法走**独立积分系统**（`utils/points.py` + `FunPoint` 表）：
> 答对 / 完成 / 抽到发积分，用于 `积分榜` 与称号；**不与功德互通**。
> 两套货币的边界见 [ECOSYSTEM.md](ECOSYSTEM.md)。

### 8.1 谐音梗猜谜 ← xyg-plugin（玩法）+ xieyin-plugin（题库）

**玩法按 xyg 来**（它比 xieyin 版更完整：战绩、被抢答、结束挑战）：

| xyg（原版） | 这里 | 说明 |
| --- | --- | --- |
| `谐音梗挑战` 直接覆盖当前题 | 同 | 不做「还有一题没答」拦截 |
| 每题 100 秒 | `xieyin_expire`（默认 100） | 到点后台任务公布答案（xyg 只在抢答时才发现超时） |
| `抢答 <答案>` 去空格比较 | 同 | 原词或谐音后词都算对 |
| 答错 → `fail_count+1` + 记参与者 | 同 | 不结束本题，回剩余秒数 |
| 答对 → `correct/rob +1`，其他人 `robbed +1` | 同 | 本轮「答错过的人」才算被抢答 |
| 答对 / 看答案后**立刻**发下一题 | 同 | 去掉原先 2 秒延迟 |
| `谐音梗排行榜` 全局 TOP10 | 同 | 跨群按人汇总 `score` |
| `我的战绩` / `游玩次数` | 同 | 答对 / 抢答 / 被抢答 / 答错 |
| `结束挑战` | 同 | 关闭当前题并公布答案 |
| Redis 存 game_state / scores | 进程内存 + `FunXieyinScore` | 局内状态重启作废，战绩落库 |
| 文字与两张图交替 | 同（图片作为消息段） | 用**本地图包**的 `base64://` 图片段，桥接端会内嵌进同一条 Markdown；不自己拼图 |

**`抢答` 的命名冲突**（必须记一笔）：本插件「手速抢答」已经占了
``on_fullmatch("抢答")``，所以谐音梗只能用正则 ``^抢答\s+(.+)$``（带空格才算答题）。
裸 `抢答` = 手速赛，`抢答 答案` = 谐音梗；面板里也不放「抢答」按钮，避免点下去进错玩法。

题库：`xieyin-plugin` 的 1935 道题 + 1271 张双格图；`xyg-plugin` 的 1271 道题
与之逐条重合（id / 答案 / 谐音字全一致）。题图外置到 CNB 资源库
`weila.icu/xieyingeng-image`（公开、单提交、**仅题图**），插件浅克隆/增量 pull 到
`resources/xieyin_images`，不再随插件仓库提交、也不走外部 URL 兜底。

**题面排版按原版**（不再自己合成图）：

```
[text]  🎯 挑战谐音梗
[image] 本地图包 w{id}-1.png（base64:// 段）
[text]  这是 **盐**
[image] 本地图包 w{id}-2.png（base64:// 段）
[text]  这是 _ _ _ _
[text]  > 提示：题面类型为 **成语**
        > 答题限时：**100 秒**
[buttons] 查看答案 / 排行榜 / 我的战绩 / 结束挑战
```

图片走**本地图包**（`resources/xieyin_images`，由 CNB 资源库浅克隆补齐），以消息段
形式发出；桥接端（ws-plugin → QQBotfork 的 md 模式）会把它上传并内嵌进同一条
Markdown，所以观感和原版一致。本地没图就只发文字（664 道无图题就是这样）。

### 8.2 今日小猪 ← Felis2026/nonebot-plugin-rollpig-plus（NoneBot）

| 原版 | 这里 | 说明 |
| --- | --- | --- |
| Cloud / 本地 JSON 双后端 | 只保留 SQLModel | 单 Bot 场景下 Cloud 用不上（多实例才需要），见「已知限制」 |
| 官方资源清单增量同步 | `utils/pig_resource.py` | 同一个 `manifest.json` 协议，落 `data/FunUID/pig_resources/`，带 sha256 校验 |
| `expert_level_from_copies` | `pig.ex_level` | 同一条公式：`copies-1+bonus`，钳制 0～5 |
| 连续重复提权 | 同 | 每次 +0.5、上限 +4.0，权重只给「未拥有」的猪 |
| **EX 差分（立绘 + 文案）** | 同 | `pig_ex_variants.json`：到 Lv.2 / Lv.5 换立绘、换描述与分析 |
| 烤群友 60/30/10 | 同 | `_roll_outcome` |
| 配额 2 次 / 8 小时恢复 | `FunPigCharge` 惰性结算 | 读取时按时间补算，不需要定时任务 |
| 加急生火每日 1 次 | 同 | 必中，不占普通配额 |
| 烤猪每日一次加餐 | 同 | 只加 `growth_bonus`，不动 `copies` |
| 立绘卡 / 结果卡 / 昨日卡 / 图鉴长图 | `utils/card.py`（约 400 行） | 自己写一套排版内核：渐变横幅 + 圆角卡 + 阴影 + 按字换行 + EX 徽章；不进图 emoji |
| 猪圈日报卡（2649 行） | 没搬 | 依赖原版定时任务与多实例投递，单 Bot 用不到 |

**没移植**（依赖原版 Cloud 后端 / AI / 定时任务）：
预约烤猪、聚众烤猪、烤箱续火、强行点火、猪圈日报卡、PigHub 找猪、Cloud 多实例同步。
理由写进「已知限制」，避免出现「看着像有、其实是半成品」的功能。

### 8.5 找守岸人（按截图复刻）

参考图是群里的「找爱弥斯」小游戏，这里换成守岸人，机制逐条对齐：

| 截图里的东西 | 这里 |
| --- | --- |
| 0-7 秒内随机出现 9 名角色 | `shore_delay_max`（默认 7）内随机延迟，后台任务到点发 3×3 按钮 |
| 本轮回合要求：1610ms 之内 | `shore_min_ms` ~ `shore_high_ms`（默认 1500～2000）随机 |
| 快速找出爱弥斯！ | 「快速找出守岸人！」+ 9 个角色按钮 |
| 成功 +5 积分 | `shore_reward`（默认 5），写入 `FunShoreScore.score` |
| 失败 -1 积分、冷却 60 秒 | `shore_penalty` / `shore_cooldown`，积分扣到 0 为止 |
| 预回合要求：1912ms / 1610ms | 失败卡里给「实测 / 要求」两个数 |
| 爱弥斯已经跑掉了，反应太慢啦~ | 超时判负同一句文案 |
| 再来一次 | 按钮 = 再发一次 `找守岸人` |

实现要点：

- 点击靠回调按钮 data `sk|sid|nonce|角色名` 回到正则触发器（跟舒尔特同一套思路）；
  `nonce` 每局随机、一次性，手打 payload 冒充点击会被静默忽略
- 两个后台任务：`_reveal`（延迟出现）与 `_timeout`（要求时间 + 0.2s 判负）
- 「出现时刻」在真正发按钮那一刻记 `time.monotonic()`，避免把网络延迟算进成绩
- 抢跑（角色还没出现就点）也判负，防止乱点蒙中
- 冷却记在 `last_at`，重启不丢
- **结算后撤回**公告与方格两条消息（`bot.send(..., wait_recall=True)` 拿 id，
  `bot.unsend(ids)` 撤回），跟参考截图里「对方撤回了一条消息」一致
- **`_drop()` 不能取消当前任务**：超时任务自己也会调 `_drop`，早期版本把自己
  `cancel()` 掉，导致 `_settle` 的 `await` 立刻抛 `CancelledError`——表现就是
  「超时了但什么都没发」。现在 `_drop` 会跳过 `asyncio.current_task()`。

### 8.4 舒尔特方格 ← elaina-plugins-schulte

| 原版（Elaina） | 这里 | 说明 |
| --- | --- | --- |
| 5×5 随机数字，按 1→25 点 | 同 | 洗牌用 `secrets.SystemRandom`，不污染 `random` 全局态 |
| 点错立刻结束并告知应点 | 同 | 文案「应点击 X，你点了 Y」 |
| 完成写 `data/ShuErTe.db` | `FunSchulteRecord` | 一行一次完成，排行取每人最快 |
| `开始训练` / `结束训练` / `舒尔特排行` | 同 | 排行全服 TOP10 + 你的最佳 |
| `INTERACTION_CREATE` 回调 | 回调按钮 + 正则 | `action=1`，data 形如 `st\|sid\|nonce\|num`；适配器把 button_data 当文本上报后进正则 |
| 成绩 / 排行出图（带头像、渐变、字体） | `utils/card.py` 的 `result_card` | 只出成绩卡；排行用 Markdown 表格 |
| 每人一局（同一人再开覆盖） | 同 | 对局按 sid 索引，`USER_INDEX` 负责「你已有一局」 |

两个必须注意的限制：

1. **QQ 官方按钮最多 5 行**，5×5 方格正好占满，所以「结束训练 / 排行」只能放在结果消息里。
2. 中间点击**不回复**（否则 25 次点击会刷屏），进度靠按钮本身推进；只有在点错和完成时说话。

### 8.3 卡片排版（`utils/card.py`）

原版四套渲染器（1607～2649 行）是像素级硬编码，坐标和它自己的视觉稿绑死。
这里自己写一套小内核，约 400 行覆盖全部卡片：

| 能力 | 实现 |
| --- | --- |
| 渐变横幅 | 画 2px 再拉伸，比逐像素快两个数量级 |
| 圆角卡 + 阴影 | `rounded_rectangle` + 高斯模糊阴影层 |
| 中文换行 | 按字符累加测宽，支持限行 + 省略号 |
| EX 徽章 | 圆角 pill，宽度随文字自适应 |
| 文字清洗 | 剥掉 emoji 与 `**`：`core_font` 是 MiSans，没有彩色 emoji 字形，
直接画会出豆腐块 |

四张卡：**今日小猪**（立绘 + 名字 + EX + 描述 + 性格分析 + 成长提示）、
**烤猪 / 烤群友**（结论 + 明细，可带立绘）、**昨日回顾**（补签标记 + 当日统计）、
**猪圈图鉴**（进度条 + 5 列网格，最多 30 只）。谐音梗题面也用同一套内核出图。

排版细节都是肉眼验收的：图鉴进度数字放在条上方（压在浅色底槽上看不清）、
立绘在格子内垂直居中、横幅按画布实际宽度铺满。

---

## 9. 今日超能力（严格对齐原版）

本节是**契约**：命令词、文案、审核链、数据语义都对着
`today-superpower-plugin` 逐条核对过，改代码时别凭感觉动。

### 9.1 逐函数对照

| 原版 | 本插件 | 说明 |
| --- | --- | --- |
| `randomSuperPower()` | `sp.random_super_power()` | 抽牌式题库，unused→used，抽空洗回 |
| `getMsg(sp, select)` | `sp.build_question_text()` | **逐字一致**，测试里有等值断言 |
| `refreshToday/Tomorrow(force)` | `sp.refresh_day()` | 强制换题 |
| `getTodayMsg/…` | `sp.today_text/yesterday_text/tomorrow_text` | 昨日无题回「昨日没有超能力哦~」 |
| `setAction()` | `sp.set_action()` | 返回「按下 / 不按」，改主意覆盖 |
| `addReview()` | `sp.add_review()` | 编号 = 当天最大 seq + 1 |
| `setStatus()` | `FunSuperpowerComment.review_comment()` | 已审且状态不同 → **原样返回** |
| `addLike()` | `FunSuperpowerComment.toggle_like()` | 同一人重复点 → **False，不取消** |
| `passAll()` | `FunSuperpowerComment.pass_all()` | 返回处理条数 |
| `moderate()` | `sp.moderate()` | 返回 `{allowed, reason, reply}` |
| `getReviewImg()` | `sp.get_review_img()` | PIL 出图 |

### 9.2 数据语义

原版每天一条记录、**全局共享**（不按群隔离）。本插件保持同样维度：

```
FunSuperpower          day, will, but          ← 一天一题
FunSuperpowerVote      day, user_id, choice    ← 每人每天一条（等价 user{} 字典）
FunSuperpowerComment   day, seq, user_id, avatar, message,
                       status, likes, dislikes, created_at
```

两处「等价改写」，都是为了更稳：

1. `press` / `notPress` 计数**由投票表推导**，不用原版的手工 +1/-1 ——
   改主意时原版会出现「旧选项已经是 0 还减」的边界，推导则不可能漂移。
2. `seq` 是当天显示编号（原版 `review.length + 1`），每次取当天最大值 + 1，
   删过评论也不会撞号。

### 9.3 审核链（顺序与原版一致）

```
评论 <内容>
  ├─ 内容为空            → 静默返回（原版 return false）
  ├─ 黑名单              → 「你已被管理员禁止评论。」
  ├─ 超长                → 「评论内容过长,请重新输入~」
  ├─ 违禁词（内置+自定义）→ 配置的 hitReply
  ├─ 链接（http/TLD/短链）→ 配置的 hitReply
  └─ 落库 pending → 私聊主人 → 管理员审核 → approved 才可见
```

**违禁词优先于链接**，原版就是这么排的（有测试锁）。

### 9.4 权限

| SV | pm | 谁能用 |
| --- | --- | --- |
| `FunUID 超能力` | 6 | 所有人 |
| `FunUID 超能力审核` | 0 | **仅主人** |

框架对越权是**静默拒绝**（不回「暂无权限」），和原版 `if (!isMaster) return true` 一致。

「刷新」同样只有主人生效：非主人带「刷新」只是不换题，仍然正常显示今天的题
（对齐原版 `if (刷新 && isMaster) refresh` 后照常 `getTodayMsg`）。

### 9.5 三处有意偏离

| 项 | 原版 | 这里 | 理由 |
| --- | --- | --- | --- |
| 评论图 | puppeteer + HTML | **PIL** | skill §9 首选 PIL，无浏览器依赖、跨平台稳 |
| `urlExtraPatterns` | 正则 | **子串关键词** | 红线禁止 try/except；校验用户正则需要 `re.error` |
| 评论图里的赞踩 | 内联 SVG 图标 | 文字「赞 N 踩 N」 | `core_font`（MiSans）无彩色 emoji 字形，画 emoji 是豆腐块 |

第一条与第三条都在测试里验过：出图返回 `bytes` 且体积合理；排版肉眼验收过。

---

## 10. 昵称兼容（Event 没有 nickname）

**这是必须记住的一条：GsCore 的 `Event` 上没有昵称字段。**

昵称只存在于 `ev.sender`（`Dict[str, Any]`），且各适配器给的键不一样：

- 群聊：常见 `card`（群名片）+ `nickname`
- 私聊：可能只有 `nickname`
- 个别平台 / 特殊场景：两者都没有，甚至是空 dict 或 `None`

所以直接写 `ev.user_nickname` 会抛 `AttributeError`，直接读 `ev.sender["nickname"]` 会抛
`KeyError` —— 这两种写法都会让命令整条崩掉。

### 10.1 统一入口

`utils/event_fields.py` 是唯一的昵称来源，覆盖五种异常输入
（不是 dict / 键缺失 / 值是 None / 值不是 str / 值是空白）：

```python
sender_name(ev)      # -> str，取不到返回 ""（不抛异常）
sender_avatar(ev)    # -> str，只接受 http(s)，否则 ""
group_name(ev)       # -> str，读 sender["group_name"]，取不到返回 ""
short_uid(uid, "施主")  # -> "施主1234"，用于展示层回落
```

### 10.1b 群名

`sender["group_name"]` 只有部分适配器会带（QQBot 通过 `/v2/groups/{openid}/info` 补齐，
缓存在 Yunzai 侧的 SQLite）。本插件一律走 `group_name(ev)`，用在
功德榜 / 小猪群排行标题：有群名就 `## 🏆 <群名>功德榜`，没有就退回「功德榜 / 本群」。

core 侧不会把它写进 `CoreGroup.group_name`，所以 WebConsole 群列表、AI 群名上下文里仍是空的。

### 10.2 两条使用约定

1. **展示层**自己决定回落前缀：充值榜用「施主」、抢答用「选手」、报告用「群友」。
2. **写库只写真名**。`FunMerit.nickname` 之类的快照字段：
   - 拿到名字 → 刷新快照
   - 拿到空串 → **不覆盖**已有快照（避免一次取不到就把好名字抹掉）

这条约定有过实际 bug：抢答曾经把回落值「选手0001」当成真名写进功德账本，
导致功德榜显示成「选手0001」而不是「施主0001」。现在 `grab()` 只把真名给 `add_merit`，
显示用的回落名只在消息里出现。

### 10.3 出图同理

`get_qq_avatar(avatar_url=...)` 对空串 / 坏 URL 自己回落，
所以评论头像缺失时画灰色圆占位，不会中断整张图。

---

## 11. 测试

| 文件 | 项数 | 覆盖 |
| --- | --- | --- |
| `test_logic.py` | 32 | 数据完整性、事件轮换、概率分布、收益计算、Markdown 渲染 |
| `test_db.py` | 38 | 11 张表的增删改查 + 业务链路（合成钥匙、改主意投票、审核） |
| `test_superpower.py` | 38 | **原版两个测试文件的逐条移植** + 文案逐字比对 |
| `test_panels.py` | 49 | 每个面板真能产出消息、审核链拦截、评论出图、串联主页 |
| `test_nickname.py` | 28 | 五种 sender 异常形态、业务链路不崩、写库不污染 |
| `test_games.py` | 88 | 谐音梗（题库/URL 兜底/100 秒限时/答错不结束/被抢答结算/覆盖出题/查看答案/结束挑战/全局排行/战绩）+ 小猪（EX 公式/今日固定/立绘/拼图/烤猪每日一次/配额/加急/补签/排行）+ 舒尔特（1..25 排列/点错结束/别人格子/完成出成绩卡/落库/结束训练/排行）+ 守岸人（9 角色/要求区间/抢跑判负/冷却/命中 +5/超时扣分/点错/别人不能点/战绩）+ 资源同步与差分解析 |
| **合计** | **273** | |

另有四个自检脚本：

| 脚本 | 作用 |
| --- | --- |
| `check_modules.py` | 30 个子模块能否按框架方式导入 |
| `check_trigger_conflicts.py` | 命令是否互相吃掉（区分 on_command 前缀语义） |
| `check_button_targets.py` | 113 个按钮是否都有落点（含 on_regex 匹配） |
| `check_help_eg.py` | 帮助图 eg 是否重复带前缀、是否真能命中命令 |

---

## 12. 已知限制

1. **群报告只统计装了插件之后的消息**——没有历史数据可倒推。
2. **世界事件全局同步**——所有群同一时刻同一事件。想每群不同需要给 `slot` 加群号盐。
3. **钓鱼图鉴按「群 + 人」隔离**——同一个人在 A/B 群的图鉴分开。
4. **超能力是全局共享**——与原版一致，一天一题、投票和评论不分群。
5. **抛竿券自动消耗**——不想被自动吃掉就把 `fish_ticket_auto` 关掉，改用 `用券`。
6. **抢答的毫秒是进程内相对时间**——`time.monotonic()`，不能跨机器人比较。
7. **QQ 官方 md 的表格渲染未真机验证**——代码层面是标准 GFM，但没连真 QQ 试过。
   如果客户端不渲染，需要在 `msg.py` 加开关回退到列表。
8. **谐音梗的题目状态不落库**——进程重启会丢掉进行中的那一题（原版靠 Redis 保留），
   积分不受影响；要保留的话把 `ROUNDS` 换成表即可。
9. **谐音梗图片外置 CNB 资源库**——`resources/xieyin_images/` 被 `.gitignore` 排除，
   启动/`#同步谐音梗图` 时从 `weila.icu/xieyingeng-image` 浅克隆（`--depth 1`）或增量
   pull，**只在缺失时拉**、无解压；图为 200×114 高清重切（原始 588×400 cover+裁切+锐化）。
   只剩 664 道无图题永远只有文字题面（两个题库都没有它们的图）。
10. **小猪玩法只移植了单机版**——预约烤猪、聚众烤猪、烤箱续火、强行点火、
    猪圈日报卡、PigHub 找猪、Cloud 多实例同步都没搬；它们依赖原版的 Cloud 后端、
    AI 文案与定时任务，半搬过来只会得到「看着有、其实跑不起来」的功能。
    单 Bot 场景下这些也确实用不到（Cloud 只为跨实例共享状态）。
11. **小猪资源要靠网络同步一次**——图鉴 231 只、立绘与 EX 差分来自官方清单
    （`pig.felislab.cc`，266 个文件约 15 MB）。首次使用会自动后台同步，
    之后可用主人命令 `同步小猪资源` 增量更新；离线环境只能拿到插件内置的
    165 条图鉴文本（无立绘），命令不会因此失败。
13. **找守岸人的「延迟出现」靠后台任务**——一局十几秒，Bot 中途重启这一局就没了
    （不会误判成功，只是要重开）；出现时机与超时判定都在进程内存。
14. **守岸人的干扰项是写死的角色池**——鸣潮角色为主，掺了几个其他作品的角色
    （跟参考截图一样混着放）。要换成别的池子改 `utils/shore.py` 的 `DECOYS` 即可。
12. **猪圈日报没有图**——原版那张 2649 行的日报卡依赖定时任务与多实例投递，没搬；
    昨日回顾、今日小猪、烤猪、图鉴都已经是自己排版的卡片（见 §8.3）。
