"""FunUID 默认配置项。"""

from typing import Dict

from gsuid_core.utils.plugins_config.models import (
    GSC,
    GsDivider,
    GsIntConfig,
    GsStrConfig,
    GsBoolConfig,
    GsFloatConfig,
    GsListStrConfig,
)

from ..utils.namefilter import DEFAULT_NAME_BAN_WORDS

CONFIG_DEFAULT: Dict[str, GSC] = {
    "no_global_button": GsBoolConfig(
        title="发送时不带适配器全局按钮",
        desc="开启后所有消息末尾会带 [[NO_BTN]] 标记，QQBotfork（>= dd69927c80）"
        "会剥掉标记并跳过全局按钮；旧版适配器不支持，会把标记原样发出去",
        data=False,
    ),
    "small_button": GsBoolConfig(
        title="小按钮",
        desc="给按钮 JSON 加 small 标记（字号变小）。QQBotfork 侧另有全局 "
        "config.smallButton 开关，两者任一开启都能生效",
        data=False,
    ),
    "name_filter_builtin": GsBoolConfig(
        title="启用昵称默认屏蔽词",
        desc="内置辱骂/引流/违规交易词表；关掉后只用下面的自定义词",
        data=True,
    ),
    "name_banwords": GsListStrConfig(
        title="昵称屏蔽词",
        desc="昵称命中就显示成 ***；已带辱骂/引流/违规交易默认词，"
        "超能力的内置违禁词同样生效",
        data=DEFAULT_NAME_BAN_WORDS,
    ),
    "command_cooldowns": GsStrConfig(
        title="命令冷却（秒/人）",
        desc="每行「命令=秒」，例如 敲=10；没列出的命令默认 0（无冷却）。"
        "只作用于列出的命令，各玩法自带冷却不受影响",
        data="",
    ),
    "feedback_divider": GsDivider(title="使用反馈", desc="默认关闭，按需开启"),
    "feedback_enable": GsBoolConfig(
        title="启用使用反馈入口",
        desc="开启后在面板 / 提示末尾附一行使用反馈超链接；默认关闭",
        data=False,
    ),
    "feedback_text": GsStrConfig(
        title="反馈文案",
        desc="超链接上显示的文字",
        data="使用反馈",
    ),
    "feedback_url": GsStrConfig(
        title="反馈链接",
        desc="点开跳转的地址；留空则不显示",
        data="https://pd.qq.com/s/ebsqfd5e5?b=9",
    ),
    "hub_divider": GsDivider(title="系统主页", desc=""),
    "hub_show_event": GsBoolConfig(
        title="主页显示世界事件",
        desc="在卡片底部显示当前世界事件与剩余时间",
        data=True,
    ),
    "fish_divider": GsDivider(title="钓鱼", desc=""),
    "fish_enable": GsBoolConfig(title="启用钓鱼", desc="关闭后钓鱼相关命令全部不响应", data=True),
    "fish_cooldown": GsIntConfig(
        title="抛竿冷却（秒）",
        desc="同一用户两次抛竿的最小间隔",
        data=2,
        max_value=60,
    ),
    "fish_bite_delay_min": GsIntConfig(
        title="咬钩延迟下限（秒）",
        desc="抛竿后至少等这么久才出六个按钮；与上限一起决定随机区间",
        data=3,
        max_value=30,
    ),
    "fish_bite_delay_max": GsIntConfig(
        title="咬钩延迟上限（秒）",
        desc="抛竿后最多等这么久出六个按钮；小于下限就按下限算",
        data=5,
        max_value=60,
    ),
    "fish_bite_window": GsIntConfig(
        title="咬钩后限时（秒）",
        desc="六个按钮出现后这么多秒内点中 🎣 才算钓上来；点错 / 超时都算空军（鱼饵照扣）",
        data=30,
        max_value=300,
    ),
    "fish_bag_lines": GsIntConfig(
        title="背包最多列几条",
        desc="背包里的可交互文本最多列多少种物品（单价高的排前面），多了刷屏",
        data=30,
        max_value=200,
    ),
    "fish_miss_chance": GsFloatConfig(
        title="空军概率",
        desc="一竿压根没咬钩的概率（0~0.9，默认 0.08）：不出按钮，到点直接空军。"
        "空军只消耗鱼饵，不消耗稀有券和渔汛符，也不给功德",
        data=0.08,
        max_value=0.9,
    ),
    "fish_daily_cap": GsIntConfig(
        title="每日竿数上限",
        desc="0 表示不限（默认由鱼饵数量自然限制）",
        data=0,
        max_value=9999,
    ),
    "fish_bait_daily": GsIntConfig(
        title="每天免费鱼饵",
        desc="每天送多少个鱼饵，等于每天能免费钓几竿",
        data=5,
        max_value=99,
    ),
    "fish_ticket_auto": GsBoolConfig(
        title="稀有券自动使用",
        desc="开：每竿自动消耗 1 张稀有抛竿券（稀有率 ×2~×12，取最高级那张）；"
        "关：留着手动发「用券」",
        data=True,
    ),
    "fish_charm_auto": GsBoolConfig(
        title="渔汛符自动使用",
        desc="开（默认）：每竿自动烧 1 张渔汛符（稀有率再 ×3），卡片上会写明「渔汛符生效」；"
        "关：符留着，玩家发「用符」才用",
        data=True,
    ),
    "fish_plus_bait_auto": GsBoolConfig(
        title="高级饵自动使用",
        desc="开（默认）：背包里有高级饵时优先用它（稀有率 ×1.3），用完才吃每天的普通饵；"
        "关：高级饵留着，永远只吃普通饵",
        data=True,
    ),
    "fish_bait_price": GsIntConfig(
        title="鱼饵价格",
        desc="积分与功德同价：买一个鱼饵要多少。默认 18——"
        "一竿期望卖价约 15~18 积分（普通 10 / 稀有 30 / 史诗 90 / 传说 300 / 珍品 800），"
        "买饵钓鱼大致回本，不是印钞机",
        data=18,
        max_value=100000,
    ),
    "fish_merit": GsIntConfig(
        title="每条鱼基础功德",
        desc="实际值按稀有度倍率（普通1 / 稀有3 / 史诗8 / 传说25）放大",
        data=2,
        max_value=100,
    ),
    "fish_merit_daily_cap": GsIntConfig(
        title="钓鱼功德每日上限",
        desc="钓鱼所得功德每天最多多少，0 表示不限；与木鱼上限分开计",
        data=200,
        max_value=100000,
    ),
    "keybox_divider": GsDivider(title="钥匙宝箱", desc=""),
    "keybox_enable": GsBoolConfig(title="启用钥匙宝箱", desc="关闭后不掉碎片也不能开箱", data=True),
    "keybox_fragments": GsIntConfig(
        title="合一把钥匙需要几片",
        desc="每天最多掉一片",
        data=3,
        max_value=10,
    ),
    "key_price_point": GsIntConfig(
        title="钥匙价格（积分基准价）",
        desc="积分价 = 宝箱等级基准价（木头 200，之后按等级表 3 倍递增）。"
        "开箱返还的功德按基准价的 30%～80% 给，所以「买钥匙开箱」不会变成刷功德",
        data=200,
        max_value=100000,
    ),
    "key_price_merit": GsIntConfig(
        title="钥匙价格（功德）",
        desc="功德价 = 基准价 × (功德价 / 积分基准价)。和积分基准价一样就是同价（默认 200/200）；"
        "调高（例如 800）会让功德买钥匙明显更亏，逼玩家用积分买",
        data=200,
        max_value=1000000,
    ),
    "woodfish_divider": GsDivider(title="电子木鱼", desc=""),
    "woodfish_enable": GsBoolConfig(title="启用木鱼", desc="", data=True),
    "woodfish_cooldown": GsIntConfig(title="敲击冷却（秒）", desc="同按钮连点会被拦", data=10, max_value=600),
    "woodfish_combo_cooldown": GsIntConfig(
        title="连敲冷却（秒）",
        desc="连敲十下之后要等多久才能再敲",
        data=100,
        max_value=3600,
    ),
    "woodfish_daily_cap": GsIntConfig(
        title="每日敲木鱼功德上限",
        desc="0 表示不限。**只限制「敲/连敲」这一种来源**：钓鱼、开箱、上香里程碑的功德都不受影响",
        data=200,
        max_value=100000,
    ),
    "woodfish_combo": GsIntConfig(title="连敲次数", desc="「连敲十下」一次加多少", data=10, max_value=100),
    "woodfish_incense_cooldown": GsIntConfig(
        title="上香冷却（秒）",
        desc="上香比敲木鱼慢一点，避免连点刷祝福",
        data=30,
        max_value=600,
    ),
    "incense_free_daily": GsIntConfig(
        title="每天免费香烛（支线香）",
        desc="每天第一次发上香时自动补到背包，保证谁都烧得起第一炷；0 = 不送，全靠商店买",
        data=1,
        max_value=20,
    ),
    "shop_divider": GsDivider(title="商店", desc="积分 / 功德都能花，卖材料、钥匙、稀有券、香和道具"),
    "shop_enable": GsBoolConfig(
        title="启用商店",
        desc="关闭后 商店 / 购买 都不响应（鱼饵、钥匙的旧命令仍可用）",
        data=True,
    ),
    "shop_ticket_markup": GsFloatConfig(
        title="稀有券加价倍数",
        desc="稀有券单价 = 对应钥匙基准价 × 这个倍数（默认 2.5）。"
        "开箱能白拿 1~3 张，买券是「等不及」的代价，所以定得贵",
        data=2.5,
        max_value=20.0,
    ),
    "superpower_divider": GsDivider(title="今日超能力", desc="对齐 today-superpower-plugin"),
    "superpower_enable": GsBoolConfig(title="启用今日超能力", desc="", data=True),
    "superpower_length": GsIntConfig(
        title="评论长度上限",
        desc="超过则拒绝（原版 reviewLengthLimit）",
        data=200,
        max_value=2000,
    ),
    "superpower_blacklist": GsListStrConfig(
        title="评论黑名单",
        desc="这些用户 ID 不能评论（原版 blacklist.id）",
        data=[],
    ),
    "superpower_builtin": GsBoolConfig(
        title="启用内置违禁词",
        desc="关闭后只用下面的自定义词（原版 banWords.enableBuiltin）",
        data=True,
    ),
    "superpower_banwords": GsListStrConfig(
        title="自定义违禁词",
        desc="命中即拒绝（原版 banWords.userBanWords）",
        data=[],
    ),
    "superpower_ban_reply": GsStrConfig(
        title="违禁词命中提示",
        desc="原版 banWords.hitReply",
        data="评论包含违规内容,请修改后重试~",
    ),
    "superpower_url_enable": GsBoolConfig(
        title="启用链接检测",
        desc="原版 urlDetect.enable",
        data=True,
    ),
    "superpower_url_reply": GsStrConfig(
        title="链接命中提示",
        desc="原版 urlDetect.hitReply",
        data="评论不能包含链接,请修改后重试~",
    ),
    "superpower_shorts": GsListStrConfig(
        title="短链域名",
        desc="原版 urlDetect.shortLinkDomains",
        data=["b23.tv", "t.cn", "url.cn", "sina.lt", "bit.ly", "goo.gl", "tinyurl.com", "ow.ly"],
    ),
    "superpower_url_patterns": GsListStrConfig(
        title="额外拦截关键词",
        desc="原版 urlDetect.urlExtraPatterns；本插件按子串匹配（不使用正则）",
        data=[],
    ),
    "superpower_default_status": GsStrConfig(
        title="评论默认状态",
        desc="pending=需审核；approved=直接展示（原版 review.defaultStatus）",
        data="pending",
        options=["pending", "approved"],
    ),
    "superpower_pm_enable": GsBoolConfig(
        title="评论待审时私聊主人",
        desc="原版推送主人开关",
        data=True,
    ),
    "superpower_pm_template": GsStrConfig(
        title="待审私聊模板",
        desc="支持 {id} {msg}（原版 review.pmTemplate）",
        data="[今日超能力][新评论待审核]\nID: {id}\n内容: {msg}\n审核: #通过审核 {id} / #拒绝审核 {id}",
    ),
    "superpower_review_in_group": GsBoolConfig(
        title="没有主人订阅时在群里发待审",
        desc="私聊推送依赖「主人用户」订阅；没有订阅时改为在当前会话发待审通知，"
        "按钮只允许主人点击。关掉则直接回「评论失败：未配置主人 QQ。」",
        data=True,
    ),
    "superpower_allow_no_master": GsBoolConfig(
        title="没有主人时仍然收下评论",
        desc="关闭则未配置主人时直接拒绝（原版 allowPendingWhenNoMaster）",
        data=True,
    ),
    "xieyin_divider": GsDivider(title="谐音梗猜谜", desc="移植自 xieyin-plugin"),
    "xieyin_enable": GsBoolConfig(
        title="启用谐音梗",
        desc="关闭后谐音梗相关命令全部不响应",
        data=True,
    ),
    "xieyin_expire": GsIntConfig(
        title="每题时限（秒）",
        desc="到点自动公布答案（xyg-plugin 是 100 秒）",
        data=100,
        max_value=3600,
    ),
    "xieyin_image_width": GsIntConfig(
        title="题面图片宽度（像素）",
        desc="显示的尺寸跟着这个走（默认 200，和原版一致，不要随意改大）。"
        "清晰度不靠放大：题面优先取 588×400 高清原图，再用 Lanczos 缩到这个宽度 + 轻锐化，"
        "所以同样是 200 宽，比图包里自带的缩略图更实。0 = 不处理",
        data=200,
        max_value=1200,
    ),
    "xieyin_cooldown": GsIntConfig(
        title="出题冷却（秒）",
        desc="同一群两次出题的最小间隔；xyg 没有冷却，默认 0",
        data=0,
        max_value=600,
    ),
    "xieyin_image_dir": GsStrConfig(
        title="谐音梗图片目录",
        desc="自定义题图目录；留空则用 data/FunUID/xieyin_images（CNB 浅克隆），"
        "没有图片时退化成纯文字题面",
        data="",
    ),
    "xieyin_pack_repo": GsStrConfig(
        title="谐音梗外置资源库 git 地址",
        desc="CNB 公开资源库（仅题图分桶）。启动/同步时浅克隆或增量 pull "
        "到 data/FunUID/xieyin_images（数据目录，不进插件包），不带 git 历史、无需解压。留空则关闭外置拉取",
        data="https://cnb.cool/weila.icu/xieyingeng-image.git",
    ),
    "xieyin_auto_download": GsBoolConfig(
        title="启动时补齐缺失资源",
        desc="开（默认）：启动后台检查本地缺哪些分桶图/题库，只下载缺失的；"
        "关：不自动下载，靠 #同步谐音梗图 手动拉",
        data=True,
    ),
    "xieyin_check_update": GsBoolConfig(
        title="启动时检测远端更新",
        desc="开（默认）：本地齐全时再用 git ls-remote 比对远端 HEAD（只传一个 sha、"
        "不下载图），CNB 图包/题库有更新就自动增量拉取；关：纯本地检查、不联网",
        data=True,
    ),
    "pig_divider": GsDivider(title="今日小猪", desc="移植自 nonebot-plugin-rollpig-plus"),
    "pig_enable": GsBoolConfig(
        title="启用今日小猪",
        desc="关闭后小猪相关命令全部不响应",
        data=True,
    ),
    "pig_roast_charges": GsIntConfig(
        title="烤群友配额",
        desc="可储存的普通烤群友次数（原版 2 次）",
        data=2,
        max_value=20,
    ),
    "pig_roast_recover_hours": GsIntConfig(
        title="配额恢复间隔（小时）",
        desc="每过这么多小时恢复 1 次（原版 8 小时）",
        data=8,
        max_value=72,
    ),
    "pig_resource_url": GsStrConfig(
        title="小猪资源清单地址",
        desc="官方 manifest.json；留空用内置默认值。资源会同步到 data/FunUID/pig_resources",
        data="",
    ),
    "pig_resource_auto_sync": GsBoolConfig(
        title="缺资源时自动同步",
        desc="关闭后只在主人发「同步小猪资源」时下载",
        data=True,
    ),
    "schulte_divider": GsDivider(title="舒尔特方格", desc="移植自 elaina-plugins-schulte"),
    "schulte_enable": GsBoolConfig(
        title="启用舒尔特方格",
        desc="关闭后开始训练 / 排行都不响应",
        data=True,
    ),
    "schulte_cooldown": GsIntConfig(
        title="开局冷却（秒）",
        desc="同一人两次开局的最小间隔，防止连点刷面板",
        data=10,
        max_value=600,
    ),
    "schulte_timeout": GsIntConfig(
        title="单局时限（秒）",
        desc="超过这个时间没点完，本局作废且不计入排行",
        data=100,
        max_value=600,
    ),
    "shore_divider": GsDivider(title="找守岸人", desc="按参考截图做的反应力小游戏"),
    "shore_enable": GsBoolConfig(title="启用找守岸人", desc="", data=True),
    "shore_cooldown": GsIntConfig(
        title="每局冷却（秒）",
        desc="一局结束后要等多久才能再开（截图是 60 秒）",
        data=60,
        max_value=600,
    ),
    "shore_reward": GsIntConfig(title="成功加分", desc="点到守岸人且不超时", data=5, max_value=100),
    "shore_penalty": GsIntConfig(title="失败扣分", desc="点错 / 超时 / 抢跑，扣到 0 为止", data=1, max_value=100),
    "shore_delay_max": GsIntConfig(
        title="出现延迟上限（秒）",
        desc="0～这个值之间随机决定角色什么时候出现（截图是 7 秒）",
        data=7,
        max_value=10,
    ),
    "shore_min_ms": GsIntConfig(
        title="回合要求下限（毫秒）",
        desc="每局随机取区间；成绩已扣回调固有开销 CALLBACK_COMP_MS",
        data=1500, max_value=5000,
    ),
    "shore_high_ms": GsIntConfig(
        title="回合要求上限（毫秒）",
        desc="每局随机取区间；拼用户反应，成绩为扣开销后的净用时",
        data=2000, max_value=5000,
    ),
    "shore_idle_s": GsIntConfig(
        title="静默超时（秒）",
        desc="方格出现后这么久完全没人点才判超时并发超时文案；"
        "点了但太慢走「太慢」结算，不会叠发超时文案",
        data=10,
        max_value=60,
    ),
    "grid_callback_button": GsBoolConfig(
        title="格子按钮用回调按钮",
        desc="开=action=1 回调按钮（点击不在群里留消息，需要适配器实现回调上报）；"
        "关=action=2 命令按钮（每次点击发一条 data 文本）。格子类玩法共用",
        data=True,
    ),
    "point_divider": GsDivider(title="积分系统", desc="移植玩法的独立积分，与功德互不兑换"),
    "point_xieyin": GsIntConfig(
        title="谐音梗答对积分",
        desc="抢答成功一次给多少积分",
        data=10,
        max_value=100,
    ),
    "point_schulte": GsIntConfig(
        title="舒尔特完成积分",
        desc="点完 1～25 给多少积分，超时会递减（最低 3）",
        data=8,
        max_value=100,
    ),
    "point_shore": GsIntConfig(
        title="找守岸人成功积分",
        desc="找到守岸人给多少积分",
        data=6,
        max_value=100,
    ),
    "point_pig_new": GsIntConfig(
        title="抽到新猪积分",
        desc="图鉴 +1 时给多少积分",
        data=4,
        max_value=100,
    ),
    "point_pig_dup": GsIntConfig(
        title="重复猪积分",
        desc="抽到已拥有的猪时给多少积分",
        data=1,
        max_value=100,
    ),
    "sign_divider": GsDivider(title="每日签到", desc="一天一次，连签有额外奖励"),
    "point_sign": GsIntConfig(
        title="签到基础积分",
        desc="每天签到给多少积分",
        data=5,
        max_value=100,
    ),
    "sign_bonus_10": GsIntConfig(
        title="连签 10 天奖励",
        desc="连续第 10 天额外给多少积分",
        data=10,
        max_value=1000,
    ),
    "sign_bonus_20": GsIntConfig(
        title="连签 20 天奖励",
        desc="连续第 20 天额外给多少积分",
        data=30,
        max_value=1000,
    ),
    "sign_bonus_30": GsIntConfig(
        title="连签 30 天奖励",
        desc="连续第 30 天额外给多少积分（之后每 30 天一次）",
        data=50,
        max_value=1000,
    ),
    "dailyquiz_divider": GsDivider(title="每日一题", desc="代码输出选择题，移植自 Yunzai daily-question"),
    "dailyquiz_enable": GsBoolConfig(title="启用每日一题", desc="关闭后命令不响应", data=True),
    "dailyquiz_timeout": GsIntConfig(title="答题限时（秒）", desc="超时作废需重新出题", data=120, max_value=600),
    "chiral_divider": GsDivider(
        title="手性碳猜谜", desc="玩法移植自 koishi-plugin-chiral-carbon-verifier（MIT），只抄答题"
    ),
    "chiral_enable": GsBoolConfig(title="启用手性碳", desc="关闭后手性碳命令不响应", data=True),
    "chiral_api_url": GsStrConfig(
        title="手性碳题库 API", desc="留空用默认 https://carbon.crystelf.top；第三方接口，挂了会提示稍后再试", data="",
    ),
    "chiral_timeout": GsIntConfig(title="作答限时（秒）", desc="超时本局作废并公布答案", data=120, max_value=600),
    "chiral_attempts": GsIntConfig(title="最大作答次数", desc="次数用完公布答案结算失败", data=3, max_value=10),
    "chiral_hard": GsBoolConfig(title="困难模式", desc="开启后需答出全部手性碳区域（默认答对任一即过）", data=False),
    "chiral_hint": GsBoolConfig(
        title="手性碳作弊辅助", desc="开启后 API 图上标 *；默认关。区域数量提示恒显示不受此开关影响", data=False
    ),
    "chiral_reward": GsIntConfig(title="答对积分", desc="答对一局给的积分", data=5, max_value=100),
    "board_divider": GsDivider(title="棋类小游戏", desc="井字棋 / 五子棋 / 猜拳"),
    "tictactoe_cooldown": GsIntConfig(
        title="井字棋每局冷却（秒）",
        desc="一局结束（胜 / 负 / 平 / 超时取消）后要等多久才能开新局；0 = 不冷却",
        data=30,
        max_value=3600,
    ),
    "gomoku_cooldown": GsIntConfig(
        title="五子棋每局冷却（秒）",
        desc="一局结束（胜 / 负 / 平 / 超时取消）后要等多久才能开新局；0 = 不冷却",
        data=60,
        max_value=3600,
    ),
    "rps_cooldown": GsIntConfig(
        title="猜拳每局冷却（秒）",
        desc="出完一局要等多久才能再出；0 = 不冷却",
        data=10,
        max_value=3600,
    ),
    "g2048_divider": GsDivider(title="2048", desc="4×4 出图 + 上下左右按钮，每人一局"),
    "g2048_enable": GsBoolConfig(title="启用 2048", desc="关闭后 2048 命令不响应", data=True),
    "g2048_cooldown": GsIntConfig(
        title="每局冷却（秒）",
        desc="一局结束（无路可走/达成 2048）后要等多久才能开新局；0 = 不冷却",
        data=30, max_value=3600,
    ),
    "g2048_timeout": GsIntConfig(title="闲置取消（秒）", desc="这么久没移动自动取消本局", data=300, max_value=1800),
    "point_g2048": GsIntConfig(
        title="2048 积分基准",
        desc="按本局最高方块折算积分（最高方块/256 × 基准，最低 1）",
        data=6, max_value=100,
    ),
    "mine_divider": GsDivider(title="扫雷", desc="出图棋盘 + 坐标翻开/标旗，每人一局"),
    "mine_enable": GsBoolConfig(title="启用扫雷", desc="关闭后扫雷命令不响应", data=True),
    "mine_size": GsIntConfig(title="棋盘边长", desc="N×N 格（默认 9）", data=9, max_value=16),
    "mine_count": GsIntConfig(title="雷数", desc="默认 10；自动限制在 1 ~ 格数-9 之间", data=10, max_value=200),
    "mine_cooldown": GsIntConfig(
        title="每局冷却（秒）",
        desc="一局结束（踩雷/通关/超时）后要等多久才能开新局；0 = 不冷却",
        data=30, max_value=3600,
    ),
    "mine_timeout": GsIntConfig(title="闲置取消（秒）", desc="这么久没操作自动取消本局", data=300, max_value=1800),
    "point_mine": GsIntConfig(
        title="扫雷通关积分", desc="通关给多少积分（越快额外越多，最低这个值）", data=8, max_value=100,
    ),
    "point24_divider": GsDivider(title="24点", desc="群聊限时抢答：4 个数算 24"),
    "point24_enable": GsBoolConfig(title="启用 24点", desc="关闭后 24点命令不响应", data=True),
    "point24_expire": GsIntConfig(title="每题时限（秒）", desc="到点自动公布答案", data=100, max_value=3600),
    "point24_cooldown": GsIntConfig(
        title="出题冷却（秒）", desc="同一群两次出题的最小间隔；0 = 不冷却", data=0, max_value=600,
    ),
    "point_point24": GsIntConfig(title="24点答对积分", desc="抢答成功一次给多少积分", data=10, max_value=100),
    "idiom_divider": GsDivider(title="成语接龙", desc="群聊多人接龙，内置近 5 万条词库"),
    "idiom_enable": GsBoolConfig(title="启用成语接龙", desc="关闭后成语接龙命令不响应", data=True),
    "idiom_homophone": GsBoolConfig(
        title="允许同音接龙",
        desc="开（默认）：末字与下一个成语首字同音（忽略声调）即可接；关：必须同字",
        data=True,
    ),
    "idiom_timeout": GsIntConfig(title="断链超时（秒）", desc="这么久没人接上，本轮结束并结算", data=60, max_value=600),
    "idiom_cooldown": GsIntConfig(
        title="开局冷却（秒）", desc="同一群两次开局的最小间隔；0 = 不冷却", data=0, max_value=600,
    ),
    "point_idiom": GsIntConfig(title="接龙成功积分", desc="每接上一个成语给多少积分", data=2, max_value=100),
    "misc_divider": GsDivider(title="其它", desc=""),
    "feature_scope": GsStrConfig(
        title="功能会话范围",
        desc="每行「功能=群聊」或「功能=私聊」，限制单个功能只能在群聊/私聊用；"
        "没列出的功能两边都能用。功能名：钓鱼/木鱼/小猪/抢答/舒尔特/守岸人/"
        "超能力/菜谱/每日密码/商店/签到/主页/菜单/井字棋/五子棋/猜拳/手性碳/每日一题/"
        "2048/扫雷/24点/成语接龙。例如 抢答=群聊",
        data="",
    ),
    "prefix_hint": GsStrConfig(
        title="徽记",
        desc="卡片标题前缀装饰",
        data="🎏",
    ),
}
