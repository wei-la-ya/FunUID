"""FunUID 静态数据：98 条基础鱼、7 个水域、稀有度、宝箱等级、世界事件。

全部是常量，零内容风险，也不依赖任何外部接口。
从原 Yunzai 版 ``model/fishData.js`` / ``world.js`` 迁移而来，表结构保持一致。

命名约定：**杂物是允许的**（旧拖鞋、烂木头、水、雾团这类"钓上来个东西"是乐趣），
但"有身份的守卫 / 只在文字里存在的东西"不算鱼 —— 深渊守门者、沼泽之眼、雾中低语
这种已经删掉了，换成真正的巨物。
"""

import zlib
from typing import Dict, List, Tuple, Optional
from dataclasses import field, dataclass


@dataclass(frozen=True)
class Rarity:
    """稀有度定义。``weight`` 越大越常见。"""

    key: str
    label: str
    weight: int
    stars: str


RARITY: Dict[str, Rarity] = {
    "common": Rarity("common", "普通", 1000, "⭐"),
    "rare": Rarity("rare", "稀有", 260, "⭐⭐"),
    "epic": Rarity("epic", "史诗", 55, "⭐⭐⭐"),
    "legend": Rarity("legend", "传说", 12, "⭐⭐⭐⭐"),
    "treasure": Rarity("treasure", "珍品", 30, "⭐⭐⭐⭐⭐"),
}

# 稀有度阶梯（用于派生变体的升档）
RARITY_LADDER: Tuple[str, ...] = ("common", "rare", "epic", "legend", "treasure")


@dataclass(frozen=True)
class Water:
    """水域（钓点）。``unlock_merit`` 是**解锁价**：功德或积分同价，一次买断。"""

    key: str
    name: str
    desc: str
    unlock_merit: int = 0


WATERS: Dict[str, Water] = {
    "pond": Water("pond", "🏞️ 村口池塘", "水浅鱼小，但胜在稳", 0),
    "river": Water("river", "🌊 下游河湾", "水流急，据说有怪东西", 200),
    "lake": Water("lake", "🌌 月牙湖", "夜里才热闹", 800),
    "sea": Water("sea", "🌊 断崖外海", "风浪大，鱼也大", 2000),
    "spring": Water("spring", "♨️ 硫磺温泉", "水是热的，鱼也是热的", 3500),
    "mist": Water("mist", "🌫️ 雾隐沼泽", "看不清脚下，也看不清钩上", 6000),
    "abyss": Water("abyss", "🕳️ 无光深渊", "钓上来的东西不一定有眼睛", 10000),
}


@dataclass(frozen=True)
class Fish:
    """鱼种。``id`` 是图鉴主键，改名会丢收集进度。"""

    id: str
    name: str
    emoji: str
    water: str
    rarity: str
    desc: str


BASE_FISH: List[Fish] = [
    # ── 村口池塘 ──
    Fish("p01", "小鲫鱼", "🐟", "pond", "common", "巴掌大，但眼神很倔。"),
    Fish("p02", "泥鳅", "🪱", "pond", "common", "滑得抓不住，专门气人。"),
    Fish("p03", "草鱼", "🐟", "pond", "common", "吃素的，和它一样的人很多。"),
    Fish("p04", "鲫鱼", "🐟", "pond", "common", "炖汤的标准答案。"),
    Fish("p05", "田螺", "🐚", "pond", "common", "不算鱼，但钩上了就算。"),
    Fish("p06", "小龙虾", "🦞", "pond", "common", "举着钳子，很不服气。"),
    Fish("p07", "青蛙", "🐸", "pond", "common", "它不是鱼，但它在水里。"),
    Fish("p08", "旧拖鞋", "🩴", "pond", "common", "谁的？没人知道。"),
    Fish("p09", "锦鲤", "🎏", "pond", "rare", "据说转发它会转运，但它现在在你手里。"),
    Fish("p10", "金鱼", "🐠", "pond", "rare", "记忆只有七秒，所以不记得被你钓过。"),
    Fish("p11", "青铜鲤鱼", "🐡", "pond", "epic", "池塘里的老资格，据说活了三十年。"),
    Fish("p12", "池塘之主", "🐉", "pond", "legend", "它看你的眼神，像在看一个打扰它午睡的人。"),
    Fish("p15", "白鲢", "🐟", "pond", "common", "池塘里游得最佛的那一批。"),
    Fish("p16", "罗非鱼", "🐟", "pond", "common", "什么都吃，也因此什么都咬钩。"),
    Fish("p17", "红鲫", "🐟", "pond", "rare", "养在缸里好看，钓上来更好看。"),
    Fish("p18", "鳑鲏", "🐟", "pond", "common", "小得能一口吞，彩色的时候很好看。"),
    Fish("p19", "军鱼", "🐟", "pond", "rare", "池塘里横着走的那位。"),
    Fish("p20", "塘鲺", "🐟", "pond", "epic", "胡子比鲫鱼长，脾气也比鲫鱼大。"),
    # ── 下游河湾 ──
    Fish("r01", "鲫鱼", "🐟", "river", "common", "和池塘那只长得一样，但更凶。"),
    Fish("r02", "白条", "🐟", "river", "common", "快得像一道闪光，然后咬钩了。"),
    Fish("r03", "黄颡鱼", "🐟", "river", "common", "背上有刺，别用手抓。"),
    Fish("r04", "河蚌", "🦪", "river", "common", "里面可能有珍珠，也可能只有泥。"),
    Fish("r05", "水草一捆", "🌿", "river", "common", "你钓上来一捆水草，它很绿。"),
    Fish("r06", "螃蟹", "🦀", "river", "common", "横着走了一路，最后还是被吃了。"),
    Fish("r07", "鲶鱼", "🐟", "river", "rare", "胡须很长，像在沉思。"),
    Fish("r08", "鳜鱼", "🐟", "river", "rare", "「桃花流水鳜鱼肥」，现在是你的了。"),
    Fish("r09", "鳗鲡", "🐍", "river", "rare", "像蛇，但它坚持自己是鱼。"),
    Fish("r10", "旧船锚", "⚓", "river", "epic", "你钓上来一个船锚，这钩子质量真好。"),
    Fish("r11", "河神之子", "🐋", "river", "legend", "河水在它身边自动分开。"),
    Fish("r15", "翘嘴鲌", "🐟", "river", "rare", "追着小鱼一路冲，结果冲进了你的桶。"),
    Fish("r16", "河鲟", "🐟", "river", "epic", "皮比鳞硬，钩子差点被它掰直。"),
    Fish("r17", "花鳗", "🐍", "river", "epic", "身上有花纹，力气比看起来大得多。"),
    Fish("r18", "逆流鲤", "🐟", "river", "epic", "它一直在往上游游，你只是拦了它一下。"),
    Fish("r19", "银飘鱼", "🐟", "river", "common", "水面上一层银光，就是它们。"),
    Fish("r20", "赤眼鳟", "🐟", "river", "rare", "眼睛上有一圈红，游得很快。"),
    Fish("r21", "白甲鱼", "🐟", "river", "epic", "鳞片硬得能刮手。"),
    # ── 月牙湖 ──
    Fish("l01", "银鱼", "🐟", "lake", "common", "月光下像一根会动的针。"),
    Fish("l02", "螺蛳", "🐚", "lake", "common", "小而多，捡起来很解压。"),
    Fish("l03", "鲫鱼", "🐟", "lake", "common", "湖里的鲫鱼，显得比池塘的高级。"),
    Fish("l04", "水母", "🪼", "lake", "common", "半透明的，像一团会呼吸的水。"),
    Fish("l06", "玻璃鲤", "🐠", "lake", "rare", "内脏都看得见，有点冒犯。"),
    Fish("l07", "鳟鱼", "🐟", "lake", "rare", "冷水里的贵族，脾气也大。"),
    Fish("l08", "银月鲢", "🐟", "lake", "epic", "鳞片会反光，晚上能当灯用。"),
    Fish("l09", "湖心灯火", "🏮", "lake", "epic", "一盏漂在水上的灯，提上来还在烧。"),
    Fish("l10", "星屑", "✨", "lake", "epic", "不知道是鱼还是星光的碎片。"),
    Fish("l11", "月牙湖主", "🐲", "lake", "legend", "只有月圆之夜它才浮上来，今天它心情不错。"),
    Fish("l13", "夜光鲱", "🐟", "lake", "common", "入夜后鳞片会泛出一点蓝。"),
    Fish("l14", "冰湖白鲑", "🐟", "lake", "rare", "湖底最深处上来的，肉是冷的。"),
    Fish("l15", "银鳞鲑", "🐟", "lake", "epic", "逆着月光游，鳞片像碎镜子。"),
    Fish("l16", "月光鳟", "🐟", "lake", "rare", "只在月亮升起来的时候咬钩。"),
    Fish("l17", "湖鲚", "🐟", "lake", "common", "细细一条，抓在手里能蹦很远。"),
    Fish("l18", "月光鲤", "🐟", "lake", "rare", "鳞片在夜里像撒了一层粉。"),
    Fish("l19", "冰湖鲟", "🐟", "lake", "epic", "湖底最冷那层才有的老鱼。"),
    # ── 断崖外海 ──
    Fish("s01", "小鱼干", "🐟", "sea", "common", "还没来得及长大就被钓上来了。"),
    Fish("s02", "海带", "🌿", "sea", "common", "很长，缠在钩上解了半天。"),
    Fish("s03", "沙丁鱼", "🐟", "sea", "common", "本来是跟着队伍来的，现在掉队了。"),
    Fish("s04", "海星", "⭐", "sea", "common", "五个角，摸着有点软。"),
    Fish("s05", "青花鱼", "🐟", "sea", "common", "背上有花纹，像穿了件花衬衫。"),
    Fish("s06", "贝壳", "🐚", "sea", "common", "空的，但很好看。"),
    Fish("s07", "海鲈", "🐟", "sea", "rare", "很能打，拉了半天才上来。"),
    Fish("s08", "鲷鱼", "🐟", "sea", "rare", "红得很喜庆，适合过年。"),
    Fish("s09", "章鱼", "🐙", "sea", "rare", "八只手，其中一只在解你的鱼线。"),
    Fish("s10", "小鲨鱼", "🦈", "sea", "epic", "还小，但牙已经齐了。"),
    Fish("s11", "剑鱼", "🐟", "sea", "epic", "它撞破了两个水桶才被制服。"),
    Fish("s12", "深海灯鱼", "🐡", "sea", "epic", "头上一盏灯，照亮了它自己的厄运。"),
    Fish("s13", "海龙遗骸", "🦴", "sea", "epic", "不知道在海里躺了多少年。"),
    Fish("s14", "归墟之鱼", "🐋", "sea", "legend", "传说它托着整个海面，今天它咬钩了。"),
    Fish("s15", "鳕鱼", "🐟", "sea", "common", "老老实实的一条鱼。"),
    Fish("s16", "蓝鳍金枪", "🐟", "sea", "epic", "它一加速，卷线器就开始尖叫。"),
    Fish("s17", "秋刀鱼", "🐟", "sea", "common", "细长，出水时还在扭。"),
    Fish("s18", "鳐鱼", "🐟", "sea", "rare", "平得像块木板，提上来才发现是活的。"),
    Fish("s19", "带鱼", "🐟", "sea", "common", "银亮的一条，像一把会动的刀。"),
    Fish("s20", "石斑", "🐟", "sea", "rare", "躲在礁石缝里，力气大得吓人。"),
    Fish("s21", "旗鱼", "🐟", "sea", "epic", "背鳍立起来像一面旗，冲得比船快。"),
    Fish("s22", "巨型章鱼", "🐙", "sea", "epic", "它缠住鱼线的时候，你还以为钩住了礁石。"),
    # ── 硫磺温泉 ──
    Fish("h01", "温泉虾", "🦐", "spring", "common", "泡得通红，还以为是煮熟的。"),
    Fish("h02", "热泉螺", "🐚", "spring", "common", "壳是温的，握着很舒服。"),
    Fish("h03", "硫磺小鲵", "🦎", "spring", "common", "滑溜溜，闻起来像火柴。"),
    Fish("h04", "雾气", "🌫️", "spring", "common", "你钓上来一团雾，它散得很快。"),
    Fish("h05", "温泉馒头", "🥟", "spring", "common", "上游店里掉的，居然还热着。"),
    Fish("h06", "赤鳞鱼", "🐟", "spring", "rare", "鳞片被热水泡成了橘红色。"),
    Fish("h07", "蒸汽鳗", "🐍", "spring", "rare", "一出水就开始冒白烟。"),
    Fish("h08", "汤婆婆的汤勺", "🥄", "spring", "epic", "她说钓上来就归你了，别客气。"),
    Fish("h09", "沸泉鲤", "🐠", "spring", "epic", "在 60 度的水里游得很自在。"),
    Fish("h10", "温泉之主", "🐉", "spring", "legend", "它一翻身，整池水都涨了三度。"),
    Fish("h11", "熔岩鳅", "🐟", "spring", "common", "贴在滚烫的石头上，一点都不慌。"),
    Fish("h12", "雾凇鳟", "🐟", "spring", "rare", "出水之后表面立刻结了一层白霜。"),
    Fish("h13", "硫华鳟", "🐟", "spring", "epic", "鳞片上沉着淡黄色的硫华。"),
    Fish("h14", "硫泉鲶", "🐟", "spring", "common", "在热水里待久了，皮都是红的。"),
    Fish("h15", "汤烟鲤", "🐟", "spring", "rare", "出水时带着一团白汽。"),
    Fish("h16", "温泉鲟", "🐟", "spring", "epic", "壳状硬鳞，摸起来像铠甲。"),
    # ── 雾隐沼泽 ──
    Fish("m01", "泥鳅王", "🪱", "mist", "common", "比普通泥鳅粗一圈，也更滑。"),
    Fish("m02", "沼泽蟹", "🦀", "mist", "common", "钳子上挂着水草，像戴了手套。"),
    Fish("m03", "烂木头", "🪵", "mist", "common", "你以为是大鱼，其实是一块木头。"),
    Fish("m04", "萤火虫幼虫", "🐛", "mist", "common", "在水面下发着微弱的光。"),
    Fish("m05", "雾蛙", "🐸", "mist", "common", "叫一声，周围的雾就厚一层。"),
    Fish("m06", "盲眼鲶", "🐟", "mist", "rare", "眼睛退化了，靠胡须找路。"),
    Fish("m07", "沼泽灯芯", "🕯️", "mist", "rare", "会自己燃着的草茎，烧不完。"),
    Fish("m08", "青苔龟", "🐢", "mist", "epic", "背上长满苔藓，年纪比这片沼泽还大。"),
    Fish("m11", "白鲑", "🐟", "mist", "common", "雾里看不清，只能靠手感。"),
    Fish("m12", "雾凇鳗", "🐍", "mist", "rare", "出水时身上挂满细小的水珠。"),
    Fish("m13", "苔背鲶", "🐟", "mist", "epic", "背上的苔藓能养小虾。"),
    Fish("m14", "雾泽巨鲵", "🦎", "mist", "legend", "它一动，整片沼泽的水位都要变。"),
    Fish("m15", "雾泽鲶", "🐟", "mist", "common", "胡子比身体还长，专在浑水里找路。"),
    Fish("m16", "沼虾", "🦐", "mist", "rare", "透明到能看见内脏，抓起来有点瘆人。"),
    Fish("m17", "泥沼鳝", "🐍", "mist", "epic", "泥里钻了一天，出来还是滑的。"),
    # ── 无光深渊 ──
    Fish("a01", "苍白虾", "🦐", "abyss", "common", "没有色素，白得像纸。"),
    Fish("a02", "碎骨", "🦴", "abyss", "common", "不知道是谁的，最好别问。"),
    Fish("a03", "盲鱼", "🐟", "abyss", "common", "眼睛只是两个凹坑。"),
    Fish("a04", "沉船木板", "🪵", "abyss", "common", "上面还钉着一枚锈掉的钉子。"),
    Fish("a05", "深水冷水", "💧", "abyss", "common", "你钓上来一桶水，冷得不正常。"),
    Fish("a06", "提灯鮟鱇", "🐡", "abyss", "rare", "它用灯光骗你，你用鱼饵骗它。"),
    Fish("a07", "深渊水母", "🪼", "abyss", "rare", "触手能亮起一串蓝点。"),
    Fish("a08", "无声之鳞", "🐠", "abyss", "epic", "捏碎时会听见极轻的一声叹息。"),
    Fish("a11", "幽光鳐", "🐟", "abyss", "rare", "滑过时像一块会动的暗影。"),
    Fish("a12", "骨甲鱼", "🦴", "abyss", "common", "鳞片退成了硬骨板。"),
    Fish("a13", "深渊巨口鱼", "🐟", "abyss", "legend", "嘴巴张开时，能吞下整条鱼线。"),
    Fish("a14", "幽光鳗", "🐍", "abyss", "common", "身上有一串自己会亮的小点。"),
    Fish("a15", "深渊鳐", "🐟", "abyss", "rare", "从底下滑过去，像一块会动的石头。"),
    Fish("a16", "无光鲟", "🐟", "abyss", "epic", "没有眼睛，但能感觉到你在哪。"),
]

# 变体前缀：给每条基础鱼派生 9 个同族变体（图鉴总量 ×10）
VARIANT_PREFIXES: Tuple[str, ...] = ("斑", "银", "赤", "暗", "雾", "星", "古", "王", "巨")

# 每个前缀一套说法（``{name}`` = 本体名，每句都带上，渲染出来条条不同）。
# 以前所有变种共用一句模板（「X」的同族变种，Y字辈，个头比本体更倔），
# 钓十条有九条是同一句；现在按前缀分池，再按鱼 id 稳定挑一句，同一条鱼每次都是同一句。
# 措辞刻意不写「条 / 鳞片 / 嘴里」这类只有鱼才成立的词：本体里还有旧拖鞋、水草一捆、
# 温泉馒头这种杂物，用同一套说法也不会穿帮。
VARIANT_NOTES: Dict[str, Tuple[str, ...]] = {
    "斑": (
        "身上一块一块的斑，{name}里就数它最花。",
        "斑得很有想法，{name}见了都得愣一下。",
        "斑点密密麻麻，{name}的远房花斑款。",
        "{name}的花斑款，斑的位置谁跟谁都不一样。",
        "远看像撒了一把芝麻，{name}里最花的。",
    ),
    "银": (
        "通体银亮，像刚从月光里捞出来的{name}。",
        "银得发亮，{name}里最体面的。",
        "一身银光，{name}站在它旁边都显得灰。",
        "银光在手里晃了一下，{name}的阔亲戚。",
        "像镀了一层月光，{name}里最亮的。",
    ),
    "赤": (
        "红得像被煮过，{name}里脾气最冲的。",
        "一身赤色，别的{name}见了要让路。",
        "赤得发亮，像刚从火里捞出来的{name}。",
        "{name}的赤色款，颜色比它的脾气还硬。",
        "红得发烫，{name}里最不好惹的。",
    ),
    "暗": (
        "颜色沉得像墨，{name}里最不爱见光的。",
        "暗到看不清细节，只看得清是{name}。",
        "藏在阴影里，{name}的影子都比它亮。",
        "一身暗色，钓上来才看清是{name}。",
        "黑得像从水底捞上来的{name}。",
    ),
    "雾": (
        "身上带着一层水汽，{name}像刚从雾里走出来。",
        "雾蒙蒙的{name}，擦干了还是看不清。",
        "出水时带出一团白雾，{name}的雾里亲戚。",
        "像被雾泡过，{name}的轮廓都是软的。",
        "裹着一层白汽，{name}像没睡醒。",
    ),
    "星": (
        "身上落着细碎的星光，{name}里最亮的。",
        "身上有点点微光，像把星星和{name}一起钓上来了。",
        "星光在它身上一闪一闪，{name}的星字辈。",
        "像把一小片夜空带在身上，{name}的远房。",
        "夜里会发光的{name}，身上一串小亮点。",
    ),
    "古": (
        "老得不成样子，{name}里最有故事的。",
        "一身旧痕，{name}见了得叫一声前辈。",
        "不知道存在了多少年的{name}，钩子都磨钝了。",
        "一副老骨头，{name}的祖辈。",
        "边角都磨圆了，{name}里最老的。",
    ),
    "王": (
        "这片水域的{name}之王，别的鱼见了绕道。",
        "{name}里称王的那位，气场比个头大。",
        "它一出现，周围一圈的{name}都不动了。",
        "{name}的王，钩子差点被它带跑。",
        "所有{name}都得让它三分。",
    ),
    "巨": (
        "比同类大一圈，{name}里的巨物。",
        "大得离谱，{name}里最占地方的。",
        "出水时像提上来一袋沙，{name}的放大版。",
        "个头压过所有{name}，桶都快装不下。",
        "顶得上三条{name}，拉上来手都酸。",
    ),
}

# 通用物品池：每个水域都会掉，rarity 决定它有多难出（也决定卖价）。
# 20 件按档分布：普通 6 / 稀有 6 / 史诗 5 / 传说 2 / 珍品 1。
# 索引顺序 = sprite id（item-00 … item-19），**只能追加、不能重排**，否则图和名字会错位。
ITEMS: List[Tuple[str, str, str, str]] = [
    # ── 稀有（1~5）──
    ("锈铁钥匙", "🗝️", "rare", "开不了任何锁，但很沉。"),
    # ── 普通（2~7）──
    ("漂流瓶", "🍾", "common", "里面的纸条被泡烂了。"),
    ("古钱币", "🪙", "rare", "不知道哪个朝代的，反正很旧。"),
    ("玻璃珠", "🔮", "common", "小时候谁没玩过。"),
    ("破渔网", "🕸️", "common", "网眼比你手还大。"),
    ("沉船木箱", "📦", "epic", "锁早锈死了，摇一摇有声音。"),
    ("海神护符", "🧿", "legend", "戴上它，鱼会主动看你一眼。"),
    ("星尘碎片", "✨", "treasure", "碰一下会掉下一点光。"),
    ("鲸落之骨", "🦴", "epic", "大到能当长凳。"),
    ("金鳞", "🐟", "epic", "据说整片水域只有一片。"),
    # ── 第二批（item-10 … item-19）──
    ("空贝壳", "🐚", "common", "螺已经搬走了，壳还留着。"),
    ("水草团", "🌿", "common", "缠在钩上一整团，绿得发亮。"),
    ("旧木塞", "🍶", "common", "泡得发白，还带着酒味。"),
    ("铜镜残片", "🪞", "rare", "照出来的人比你老一点。"),
    ("珍珠", "🫧", "rare", "从河蚌里摸出来的，圆得不像真的。"),
    ("渔夫酒壶", "🍺", "rare", "空的，但还温着。"),
    ("锈船钉", "🔩", "rare", "沉船上拆下来的，弯了。"),
    ("琥珀", "🟡", "epic", "里面封着一只很久以前的小虫。"),
    ("海图残页", "🗺️", "epic", "只剩一角，画的好像是这片海。"),
    ("海妖之泪", "💧", "legend", "据说是唱歌的时候掉下来的。"),
]


def _upgrade(rarity: str, steps: int) -> str:
    """沿稀有度阶梯升档，到顶就停在最高档。"""
    if rarity not in RARITY_LADDER:
        return rarity
    index = RARITY_LADDER.index(rarity)
    return RARITY_LADDER[min(len(RARITY_LADDER) - 1, index + steps)]


def _variant_desc(fish: Fish, prefix: str, index: int) -> str:
    """变种说明：按前缀分池挑一句，同一条鱼固定（按 id 取模，不随重启变）。"""
    pool = VARIANT_NOTES[prefix]
    pick = (zlib.crc32(fish.id.encode()) + index) % len(pool)
    return pool[pick].format(name=fish.name)


def _build_catalog(base: List[Fish]) -> List[Fish]:
    """基础鱼 × 10（本体 + 9 个变体）+ 每个水域 10 件物品。"""
    catalog: List[Fish] = list(base)
    used_names = {fish.name for fish in base}

    for fish in base:
        for index, prefix in enumerate(VARIANT_PREFIXES, start=1):
            name = f"{prefix}{fish.name}"
            if name in used_names:
                name = f"{prefix}{fish.name}·{fish.id[-2:]}"
            used_names.add(name)
            catalog.append(
                Fish(
                    id=f"{fish.id}v{index}",
                    name=name,
                    emoji=fish.emoji,
                    water=fish.water,
                    rarity=_upgrade(fish.rarity, 1 if index >= 8 else 0),
                    desc=_variant_desc(fish, prefix, index),
                )
            )

    for water in WATERS:
        for index, (name, emoji, rarity, desc) in enumerate(ITEMS):
            catalog.append(
                Fish(
                    id=f"{water}-i{index:02d}",
                    name=name,
                    emoji=emoji,
                    water=water,
                    rarity=rarity,
                    desc=desc,
                )
            )

    return catalog


FISH: List[Fish] = _build_catalog(BASE_FISH)

FISH_BY_ID: Dict[str, Fish] = {fish.id: fish for fish in FISH}
TOTAL_FISH: int = len(FISH)

def pool_of(water: str) -> List[Fish]:
    """某个水域的鱼种池。"""
    return [fish for fish in FISH if fish.water == water]


def rarity_of(key: str) -> Rarity:
    """稀有度定义；未知 key 回落到普通。"""
    return RARITY[key] if key in RARITY else RARITY["common"]


@dataclass(frozen=True)
class ChestTier:
    """宝箱 / 钥匙 / 稀有券的等级。"""

    key: str
    name: str
    emoji: str
    level: int
    ticket_boost: float
    merit_mult: float
    price: int


# 宝箱 / 钥匙 / 抛竿券的等级：**名字与图鉴稀有度完全一致**
# （普通 → 稀有 → 史诗 → 传说 → 珍品），玩家不用记两套词。
# key 保持不变（数据库里的 key_wood / ticket_gold 已经在用，改 id 会丢库存）。
CHEST_TIERS: List[ChestTier] = [
    ChestTier("wood", "普通", "🪵", 1, 2.0, 1.0, 200),
    ChestTier("iron", "稀有", "⛓️", 2, 3.0, 1.6, 600),
    ChestTier("silver", "史诗", "🥈", 3, 5.0, 2.4, 1800),
    ChestTier("gold", "传说", "🥇", 4, 8.0, 3.4, 5400),
    ChestTier("mythic", "珍品", "💠", 5, 12.0, 4.8, 16000),
]

# 出售回收价（**卖鱼给积分**）。刻意与「钓到给的功德」脱钩：
# 功德是解锁/商店的稀缺货币，积分才是钓鱼的现金流。
# 数值锚在「一竿期望 ≈ 一个鱼饵的钱」上：池塘 15.0 / 外海 18.1 / 深渊 16.7，
# 饵 15 → 回收率 1.00~1.21×（微赚，靠稀有鱼把利润拉开）。
SELL_PRICE: Dict[str, int] = {
    "common": 10,
    "rare": 30,
    "epic": 90,
    "legend": 300,
    "treasure": 800,
}

CHEST_BY_KEY: Dict[str, ChestTier] = {tier.key: tier for tier in CHEST_TIERS}


# 图鉴/掉落用的稀有度别名（中文档名与英文 key 都认）
RARITY_ALIAS: Dict[str, str] = {
    "普通": "common", "常见": "common", "common": "common",
    "稀有": "rare", "rare": "rare",
    "史诗": "epic", "epic": "epic",
    "传说": "legend", "legend": "legend",
    "珍品": "treasure", "treasure": "treasure",
    "全部": "all", "all": "all",
}


def water_item(key: str) -> str:
    """解锁凭证的背包 id：``water_river`` = 已买断下游河湾。"""
    return f"water_{key}"


@dataclass(frozen=True)
class RodTier:
    """鱼竿：稀有率加成（乘算）+ 耐久（可抛竿次数）。

    耐久直接存在 ``FunItem.count`` 里：买一把 = count 设成耐久值，每抛一竿 -1，
    归零就把这根竿从背包删掉（不用额外建表，也不用"装备"命令）。
    """

    key: str
    name: str
    emoji: str
    item: str
    boost: float
    durability: int
    price: int
    desc: str


ROD_TIERS: List[RodTier] = [
    RodTier(
        "common", "普通", "🎣", "rod_common", 1.00, 60, 150,
        "一根结实的竹竿，钓什么都行，也钓不到什么。",
    ),
    RodTier(
        "rare", "稀有", "🎣", "rod_rare", 1.15, 120, 400,
        "碳素竿，轻，抛得远，稀有鱼更容易咬。",
    ),
    RodTier(
        "epic", "史诗", "🎣", "rod_epic", 1.30, 200, 1000,
        "高碳竿，竿梢一顿就知道水下是什么。",
    ),
    RodTier(
        "legend", "传说", "🎣", "rod_legend", 1.50, 300, 2500,
        "骨制握把，据说是用某种大鱼做的。",
    ),
    RodTier(
        "mythic", "珍品", "🎣", "rod_mythic", 1.80, 480, 6000,
        "竿身泛着暗光，拿在手里水自己会让路。",
    ),
]

ROD_BY_KEY: Dict[str, RodTier] = {tier.key: tier for tier in ROD_TIERS}
ROD_BY_ITEM: Dict[str, RodTier] = {tier.item: tier for tier in ROD_TIERS}


@dataclass(frozen=True)
class BaitTier:
    """鱼饵：普通饵是每日免费配额（``FunFishStat.bait``），高级饵进背包、按次消耗。"""

    key: str
    name: str
    emoji: str
    item: str
    boost: float
    price: int
    desc: str


BAIT_TIERS: List[BaitTier] = [
    BaitTier(
        "plain", "普通", "🪱", "bait", 1.00, 15,
        "每天免费送，钓什么都靠它。",
    ),
    BaitTier(
        "plus", "高级", "🦐", "bait_plus", 1.30, 60,
        "鲜虾做的，腥味重；稀有以上的鱼更买账。",
    ),
]

BAIT_BY_ITEM: Dict[str, BaitTier] = {tier.item: tier for tier in BAIT_TIERS}


@dataclass(frozen=True)
class IncenseTier:
    """香的档位：上香消耗 1 支，档位越高香火值越高、祝福文案越"贵"。

    ``price`` 是商店单价（积分与功德同价），``value`` 是香火值。
    """

    key: str
    name: str
    emoji: str
    item: str
    price: int
    value: int
    desc: str


INCENSE_TIERS: List[IncenseTier] = [
    IncenseTier(
        "line", "线香", "🕯️", "incense_line", 60, 1,
        "最普通的一炷，细得像根线，烧完也就一会儿。",
    ),
    IncenseTier(
        "aloe", "沉香", "🪵", "incense_aloe", 280, 4,
        "烟细而直，烧得很慢，香灰不散。",
    ),
    IncenseTier(
        "dragon", "龙涎香", "🐉", "incense_dragon", 1200, 15,
        "一小块就能烧很久，本来不该出现在这种地方。",
    ),
]

INCENSE_BY_KEY: Dict[str, IncenseTier] = {tier.key: tier for tier in INCENSE_TIERS}

# 中文别名 → 档位 key（「上香 沉香」这种写法）
INCENSE_ALIAS: Dict[str, str] = {
    "线香": "line", "普通香": "line", "香": "line", "line": "line",
    "沉香": "aloe", "aloe": "aloe",
    "龙涎": "dragon", "龙涎香": "dragon", "dragon": "dragon",
}

# 香火值里程碑：(累计香火值, 物品 id, 数量)；merit 表示直接给功德
INCENSE_MILESTONES: List[Tuple[int, str, int]] = [
    (30, "ticket_wood", 1),
    (150, "merit", 300),
    (500, "key_silver", 1),
    (1200, "ticket_gold", 1),
]


def incense_of(text: str) -> Optional[IncenseTier]:
    """按 key / 别名取香档；未知返回 None。"""
    key = INCENSE_ALIAS.get(text.strip(), text.strip())
    return INCENSE_BY_KEY.get(key)

# 中文别名 → 等级 key。
# 新名（普通/稀有/史诗/传说/珍品）与图鉴稀有度一致；旧名（木头/铁/银/金/秘银）
# 继续认，老玩家的 `#开宝箱 木头` 不会失效。
TIER_ALIAS: Dict[str, str] = {
    "普通": "wood", "木头": "wood", "木": "wood", "wood": "wood",
    "稀有": "iron", "铁": "iron", "iron": "iron",
    "史诗": "silver", "银": "silver", "silver": "silver",
    "传说": "gold", "金": "gold", "黄金": "gold", "gold": "gold",
    "珍品": "mythic", "秘银": "mythic", "神话": "mythic", "mythic": "mythic",
}

# 解析命令参数用：按长度降序，避免「银」抢在「秘银」前面被匹配掉
TIER_WORDS: Tuple[str, ...] = tuple(sorted(TIER_ALIAS, key=len, reverse=True))


def tier_from_text(text: str) -> ChestTier:
    """从一段命令文本里认出宝箱等级（认不出就是普通箱）。

    ``#开宝箱 传说`` / ``#开宝箱 金`` / ``#开宝箱 gold`` 都指向同一档。
    """
    raw = str(text or "").strip()
    for word in TIER_WORDS:
        if word in raw:
            return tier_of(word)
    return CHEST_TIERS[0]


def tier_of(key: str) -> ChestTier:
    """按 key 或中文别名取等级；未知回落到普通箱。"""
    return CHEST_BY_KEY.get(TIER_ALIAS.get(key.strip(), key), CHEST_TIERS[0])


def next_tier(tier: ChestTier) -> Optional[ChestTier]:
    """下一级；已经是最高级返回 None。"""
    index = CHEST_TIERS.index(tier)
    return CHEST_TIERS[index + 1] if index + 1 < len(CHEST_TIERS) else None


def key_item(tier: ChestTier) -> str:
    return f"key_{tier.key}"


def ticket_item(tier: ChestTier) -> str:
    return f"ticket_{tier.key}"


@dataclass(frozen=True)
class WorldEvent:
    """世界事件。``multiplier`` 是给代码用的数值，``effect`` 是给人看的文案。"""

    id: str
    name: str
    effect: str
    multiplier: Dict[str, float] = field(default_factory=dict)


WORLD_EVENTS: List[WorldEvent] = [
    WorldEvent("fishrun", "🐟 渔汛", "钓鱼稀有率 ×2", {"rare": 2.0}),
    WorldEvent("moon", "🌙 月圆", "夜间（20:00–03:00）功德收益 +50%", {"night": 1.5}),
    WorldEvent("craze", "🔥 热潮", "所有功德收益 ×1.5", {"merit": 1.5}),
    WorldEvent("cold", "❄️ 寒潮", "钓鱼更容易空军（稀有率 ×0.7）", {"rare": 0.7}),
    WorldEvent("calm", "🌤️ 风平浪静", "无事发生，安心钓鱼", {}),
]

QUIET_EVENT = WorldEvent("quiet", "☁️ 平静", "无事发生", {})


@dataclass(frozen=True)
class SuperpowerStats:
    """超能力文案池：问答型，纯常量。"""

    will: str
    but: str


# 超能力题库：题库全文放在 resources/data.json，首次启动写入 data/FunUID/ 下。
SUPERPOWER_SEED: List[Tuple[str, str]] = [
    ("你可以随时随地把你想象中的任何东西带入现实世界", "你孤身一人，力量在房间外无效，且不能离开它"),
    ("你能读懂任何人的心思", "你只能听到消极的那些"),
    ("你可以传送到地球任何地方", "地点随机，且只有在打喷嚏时才会发生"),
    ("你想多有钱就有多有钱", "你有 10% 的概率当场死亡"),
    ("你能看穿物体和墙壁", "你失去了一只眼睛"),
    ("你永远不会觉得热、生病或死亡", "你总是感到刺骨的寒冷，虽然不会伤到你"),
    ("你发现了一种治愈癌症的方法", "你自己也得了癌症，且不能用它治自己"),
    ("你的余生都轻松无压力", "你得在一天内度过一生所有的压力与艰辛"),
    ("你能变成任何你想要的动物", "你再也变不回来，也无法回到原来的家庭"),
    ("你可以飞", "你没有手"),
    ("你每次睡觉都能在梦里穿越时间", "如果你改变了太多过去，就会永远困在那里"),
    ("你能复活任何一位音乐人为期 5 年", "你的寿命缩短 10 年"),
    ("你和最亲密的人能永远在一起", "其他所有家人都会早逝"),
    ("你可以和死人说话", "他们纠缠着你，别人看不见"),
    ("你的收入翻倍", "你要多交 50% 的税"),
]
