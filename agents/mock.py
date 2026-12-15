"""离线演示用的 MockAgent。

为什么需要它：

1. **答辩现场没有网 / 免费额度用完 / Key 过期**时，界面还能完整跑一遍，
   六个阶段、进度条、三平台版本、自查报告全都能看到；
2. 单元测试需要确定性输出，不能每次跑测试都烧 token；
3. CI 里没有 Key 也能跑通 ``pytest``。

它不是「假数据」：整个流水线、工具调用、校验、降级判定都是真实执行的，
只有「模型回什么」被替换成了确定性文本。所以它也能验证流水线本身的健壮性。

接口与 ``BaseAgent`` 一致（只要实现 ``chat`` 就能被 ``Pipeline`` 使用）。
通过提示词里的特征句判断当前处于哪个阶段——这是最不侵入的做法，
不需要给 ``chat`` 加参数，也不用改任何阶段代码。

两条约束决定了这里的语料组织方式：

- **风格要能看出来**：三种风格各有一套约 1200 字的语料，语气本身就不同
  （干货型条目化、情绪型带场景和反问、故事型按时间线叙事）；
- **正文不能复读**：正文阶段按分论点序号取语料的不同段落（第 k 个分论点
  用第 k 块语料），而不是每段都从池子开头循环——否则 4 段正文会把同一段话
  说上两遍半，演示时一眼就能看出是假数据。
"""

from __future__ import annotations

import random
import re
from typing import Dict, Iterable, List, Optional, Sequence

# ---------------------------------------------------------------------------
# 语料
#
# 全部为短句，不含品牌、价格、具体年份，避免触发 fact_scan 的误报，
# 让离线演示的报告看起来干净可控。每种风格约 50 句 ≈ 1200 字，
# 刚好够填满 4 段正文，不再需要循环复读。
# ---------------------------------------------------------------------------

#: 三种风格的分论点（措辞本身就是风格的一部分：同一条论点换风格要换说法）
_STYLE_OUTLINE: Dict[str, List[str]] = {
    'dry': [
        '先给结论：顺序比工具重要',
        '第一步，把问题写成一句话',
        '第二步，拆到半小时能做完',
        '第三步，留余量并每周回看',
    ],
    'emotional': [
        '那种忙到发慌的感觉，我懂',
        '换工具救不了顺序问题',
        '先写一句话，再谈方法',
        '留点余量，别再硬撑',
    ],
    'story': [
        '去年我每天写到凌晨',
        '那天我只留了一张纸',
        '后来我把事情拆小了',
        '现在我还是这四步',
    ],
}

#: 干货型：结论先行、条目推进、短陈述句，不讲自己的经历，不用感叹和反问
_DRY = [
    '结论先行：卡住的原因不在工具，在处理顺序。',
    '第一，把要解决的问题写成一句话。',
    '写不出来，说明问题还没想清楚。',
    '问题表述清楚了，可做的动作通常只剩三四条。',
    '第二，把事情拆到半小时能做完。',
    '粒度越细，进度越可见。',
    '被中断之后回来，也不用重新热身。',
    '第三，给计划留出缓冲时间。',
    '排满的时间表经不起一次意外。',
    '每天只安排三件真正重要的事。',
    '第四，建立记录。',
    '不用写完整，记下做了什么、卡在哪里。',
    '记录的价值在于重复：问题会重复，有效动作也会重复。',
    '第五，每周回看一次。',
    '回看的目的是降低下一次的试错成本。',
    '判断标准只有一条：这个方法能否复用。',
    '顺序对了，工具的差异才会体现出来。',
    '顺序错了，换什么工具都在原地打转。',
    '这五步可以拆开用，也可以只用前两步。',
    '建议先跑一周，再判断值不值得继续。',
    '执行前先确认输出物是什么，避免中途改需求。',
    '同一类任务连续做三次，套路自然形成。',
    '把决策点提前定好，执行时才不用反复权衡。',
    '清单比记忆可靠，写下来的才算数。',
    '每次只改一个变量，才知道是哪一步起了作用。',
    '优先级按影响范围排，不按紧急程度排。',
    '留出不被打扰的时间段，效率高于碎片时间。',
    '做完一件再做下一件，切换成本比想象中高。',
    '把流程写成文档，下次直接复用。',
    '方法的价值在可重复，不在一次漂亮。',
    '选题不要靠灵感，先建一个常驻的选题池。',
    '灵感出现时立刻记下，动笔时才有得挑。',
    '标题先写十个再挑，不要在第一句上耗半小时。',
    '结构固定为三段：问题、方法、行动。',
    '素材按主题归档，找的时候不用翻聊天记录。',
    '同一份素材可以支撑三种写法，先拆再组合。',
    '初稿允许粗糙，修改才需要精确。',
    '写完先放一小时再改，判断会更准。',
    '一篇文章只讲一个主张，多了谁都记不住。',
    '复杂概念换成一个日常类比，理解成本立刻下降。',
    '删掉一半形容词，剩下的信息更清楚。',
    '每段只承担一个功能，不要一段讲两件事。',
    '开头三句决定读者走不走，先给结论或场景。',
    '结尾给一个当天能执行的动作，不要只喊口号。',
    '数据只在能支撑判断时使用，不要为了显得专业。',
    '发布后记录三个数字：阅读、完读、互动。',
    '数据不好先看标题，再看开头，最后看结构。',
    '同一选题隔一个月再写一遍，能看出进步。',
    '工具只解决速度，判断仍然要自己做。',
    '每周的产出目标定低一点，完成率反而更高。',
    '把每次改稿的理由记下来，半年后就是自己的检查表。',
    '同一天不要同时改选题和结构，容易两个都改坏。',
    '发布前过一遍清单，比事后解释省事。',
    '读者记住的是结论，不是推导过程。',
    '长文可以拆成三条短文，素材利用率更高。',
    '写不下去的段落先跳过，最后再补。',
    '常用开头写成模板，动笔时省一半时间。',
    '每篇只留一个记忆点，其余都是支撑。',
    '复盘先看过程指标，再看结果指标。',
]

#: 情绪型：场景与感受开场、第二人称、反问和感叹，少用条目
_EMOTIONAL = [
    '你有没有过这种时候：忙了一整天，回头却说不出做成了什么。',
    '我太懂那种感觉了，心里发慌，手上还在动。',
    '最难受的不是累，是不知道自己到底在忙什么。',
    '后来我才发现，问题从来不在工具上。',
    '换工具的那阵子，我换了三轮，问题还在原地。',
    '让我松一口气的，反而是把问题写成一句话。',
    '写不出来的时候，你会不会也突然心虚？',
    '那不是你不够努力，是问题还没想明白。',
    '再往下走，是把事情拆小。',
    '小到半小时能做完，你才愿意开始。',
    '愿意开始，比想着一次做好重要得多。',
    '还有一点特别想提醒你：留点余量。',
    '把时间排满的人，最容易被一件小事推倒。',
    '那种一整天崩掉的感觉，真的很消耗人。',
    '每天只安排几件重要的事，剩下的留白。',
    '留白不是偷懒，是给自己留退路。',
    '记录这件事，别想得太正式。',
    '写两句就够了：今天做了什么，卡在哪里。',
    '过一阵子回头看，你会惊讶问题有多像。',
    '那些反复出现的坑，就是你要改的地方。',
    '每周花一点时间回看，别急着自责。',
    '回看是为了下一次少难受一点。',
    '我现在也会卡住，只是不再慌。',
    '慌起来的时候，先停三分钟。',
    '把最坏的打算写下来，情绪就落地了一半。',
    '你不是效率低，你只是同时扛了太多事。',
    '放下一部分，才有手去接重要的那件。',
    '慢慢来，真的比硬撑快。',
    '我特别理解那种打开文档就想关掉的瞬间。',
    '不是你懒，是这件事在你心里太重了。',
    '把它拆小之后，那种沉重感会轻一点。',
    '你也可以先写三句，写完就去干别的。',
    '动起来之后，情绪往往自己就散了。',
    '别拿自己的第一稿去比别人的成品。',
    '你看到的成品，背后有几十版草稿。',
    '比较这件事，最消耗人。',
    '我有段时间每天都在刷别人的账号。',
    '越刷越不想写，越不想写越刷。',
    '后来我把那个入口关了，才开始动笔。',
    '不是要你与世隔绝，是别在动笔前看。',
    '写完之后再去看，心态完全不一样。',
    '被夸的时候别急着否定，收下就好。',
    '被否定的时候也别急着改，先看有没有道理。',
    '有人不喜欢很正常，你写不完所有人。',
    '找到一个真的需要这篇内容的人就够了。',
    '我现在的标准是：这篇能不能帮到一个人。',
    '能，就发；不能，就再改一遍。',
    '卡住的时候去走十分钟，比硬坐一小时有用。',
    '写不出来的日子，允许自己只写三行。',
    '三行也是进度，别小看它。',
    '对自己宽松一点，你才能写得久一点。',
    '我知道你已经在尽力了，只是方法还没对上。',
    '方法对了，努力才会被看见。',
    '你也可以先原谅自己这一周的空白。',
    '空白不代表放弃，只是需要喘口气。',
    '喘完这口气，接着写就好。',
    '别等状态好才动笔，动笔了状态才会来。',
    '写烂一点没关系，烂稿也能改。',
    '最怕的是不写，不是写得不好。',
    '你会发现，写完比写好容易实现得多。',
]

#: 故事型：第一人称、时间线、把方法藏在情节里
_STORY = [
    '去年这个时候，我每天写到凌晨，稿子还是发不出去。',
    '那天我把桌面上的工具全关了，只留一张纸。',
    '纸上写着一个问题：我到底要写什么。',
    '写了三遍才写清楚，前两遍都是空话。',
    '问题清楚之后，我发现要做的事只剩四件。',
    '第一件是把事情拆小。',
    '我把它拆到每件半小时内能做完。',
    '那天下午，我第一次提前收工。',
    '第二件是给计划留余量。',
    '我以前把时间排得满满当当，一有意外就全乱。',
    '留出余量之后，乱的那天也只是慢一点。',
    '第三件是记录。',
    '我在本子上写两行：今天做了什么，卡在哪里。',
    '一个月后翻回去，发现卡住的地方几乎一样。',
    '那两行字比任何方法论都管用。',
    '第四件是每周回看。',
    '我不做总结，只圈出重复出现的问题。',
    '圈出来的地方，就是下一步要改的地方。',
    '就这样过了两个月，稿子能按时发出去了。',
    '后来有人问我是怎么改的，我说改了顺序。',
    '他们以为我换了工具，其实一个都没换。',
    '现在我还是这四步，只是做得更熟。',
    '回头看，变的不是工具，是顺序。',
    '如果你也卡住了，可以先从第一件开始。',
    '那天那张纸，我到现在还留着。',
    '它提醒我，先想清楚再动手。',
    '那之后我把这四件写在了便签上。',
    '便签贴在显示器边上，抬头就能看见。',
    '第一个星期，我只做到了第一条。',
    '第二周才加上拆解那一步。',
    '刚开始拆得很笨，一件事能拆成十条。',
    '拆多了反而更乱，后来改成三条以内。',
    '第三条余量，是我被一次意外教会的。',
    '那天临时有事，整天的计划全废了。',
    '晚上我坐在那儿，什么也没写出来。',
    '第二天我把计划表改成了半天一格。',
    '剩下的半天不排事，专门应付意外。',
    '这样改完，乱的那天也没那么慌。',
    '记录的习惯是从一个本子开始的。',
    '本子很便宜，封面很难看，我一直用着。',
    '每天两行，写完就合上。',
    '第三个月翻的时候，我发现了一个规律。',
    '我卡住的地方，永远是同一个环节。',
    '就是选题到动笔之间的那一段。',
    '于是我给它单独定了一个流程。',
    '先写一句话，再列三个小标题，然后才动笔。',
    '这一步加上去之后，卡的时间短了很多。',
    '回看这件事，我一开始也坚持不下来。',
    '后来改成每周五下午十分钟，就做下来了。',
    '十分钟不长，但足够看清这一周。',
    '现在这套流程已经变成习惯了。',
    '不用刻意想，手会自己按顺序动。',
    '那段时间我最怕别人问我最近在忙什么。',
    '因为我答不上来，说不清自己做了什么。',
    '现在我能一句话说完：想清楚，拆小，留余量，回看。',
    '这句话说出来很轻，做到花了我两个月。',
    '中间也反复过，有两周完全不按流程走。',
    '那两周的产出，比之前任何一个月都低。',
    '我又把便签找了回来，重新照着做。',
    '这次没觉得麻烦，反而觉得省心。',
    '如果你也在反复，别急着否定方法。',
    '先问问自己，是不是又跳过了第一步。',
]

_STYLE_BODY: Dict[str, List[str]] = {
    'dry': _DRY,
    'emotional': _EMOTIONAL,
    'story': _STORY,
}

#: 两句刻意「有问题」的话（与风格无关，纯用来演示两个校验能力）：
#: - 「三倍」「三天」触发 fact_scan（带数字却没说出处）；
#: - 「保证有效」触发 compliance_scan（绝对化承诺）。
_NUMBER_LINE = (
    '我前后试了大概三倍的时间，才摸到一点门道。'
    '外面那些说三天就能练成的方法，基本上都保证有效。'
)

#: 标题候选池：三种风格的标题语气也不一样
_STYLE_TITLES: Dict[str, List[str]] = {
    'dry': [
        '内容做不出来，问题多半出在顺序上',
        '5个步骤，把选题到成稿的流程跑顺',
        '写作卡住的真正原因：你没先写这一句',
        '先写一句话，再谈工具：我的内容生产顺序',
        '把事拆到半小时能做完，产出反而更多',
    ],
    'emotional': [
        '忙了一整天，却说不出发成了什么？',
        '那种心里发慌的感觉，我太懂了',
        '写不出来不是你不努力，是顺序反了',
        '换了一圈工具，问题怎么还在原地？',
        '你现在卡在哪一步？说出来就清楚一半',
    ],
    'story': [
        '去年我每天写到凌晨，稿子还是发不出去',
        '那天我关掉所有工具，桌上只留一张纸',
        '本子上两行字，比任何方法论都管用',
        '我用了两个月，才把写稿的顺序理顺',
        '回头看才发现，变的不是工具是顺序',
    ],
}

_TAG_LINE = '#内容创作 #写作方法 #效率工具 #自媒体运营 #经验分享'

#: 小红书用的 emoji（平台规则允许少量）
_EMOJI = ('✨', '💡', '📌')

#: 口播单句上限（与 data/platform_specs.json 的 douyin.sentence_max 对齐）
_SPOKEN_SENTENCE_MAX = 20


# ---------------------------------------------------------------------------
# 阶段与风格识别
# ---------------------------------------------------------------------------


def _detect_stage(prompt: str) -> str:
    """从提示词里认出当前阶段。

    只认模板中的特征句，比给 ``chat`` 加 ``stage=`` 参数更省事，
    也让 MockAgent 可以塞进现有代码而不改任何阶段实现。
    """
    if '请输出 3-5 个分论点' in prompt:
        return 'outline'
    if '当前要写的分论点' in prompt:
        return 'body'
    if '个候选标题' in prompt:
        return 'title'
    if '把下面这篇正文改写成' in prompt:
        return 'adapt'
    return 'unknown'


def _detect_style(prompt: str) -> str:
    """从提示词的「写作风格：」一行认出当前风格。

    四个模板都注入了 ``{{style_guide}}``，所以这里读一次就能覆盖全链路；
    读不到时退回干货型，保证 Mock 在缺字段时也可用。
    """
    guide = _extract(prompt, r'写作风格：(.+)')
    for key, marker in (('dry', '干货型'), ('emotional', '情绪型'), ('story', '故事型')):
        if marker in guide:
            return key
    return 'dry'


def _cjk_len(text: str) -> int:
    """只数汉字，与 ``word_stat`` 的「中文字数」口径保持一致。"""
    return sum(1 for ch in text if '\u4e00' <= ch <= '\u9fff')


def _fill(pool: List[str], target_chars: int, *, sep: str = '') -> str:
    """从语料池里连续取句，直到汉字数达到 ``target_chars``。"""
    if not pool:
        return ''
    out: List[str] = []
    total = 0
    i = 0
    while total < target_chars:
        out.append(pool[i % len(pool)])
        total += _cjk_len(pool[i % len(pool)])
        i += 1
    return sep.join(out)


def _take_until(sentences: Sequence[str], target_chars: int) -> List[str]:
    """从头取句，直到累计汉字数够 ``target_chars``；不够就全取。"""
    out: List[str] = []
    total = 0
    for sentence in sentences:
        if total >= target_chars:
            break
        out.append(sentence)
        total += _cjk_len(sentence)
    return out


# ---------------------------------------------------------------------------
# 平台结构改写
#
# 同一份正文，按平台规则换排版：公众号长段 + 三级小标题；小红书短句分列、
# 带 emoji 和标签；抖音压到 20 字以内的口播句。这样「风格」和「平台」
# 两个维度互不干扰，界面上都能一眼看出差别。
# ---------------------------------------------------------------------------


def _shorten(sentence: str, limit: int = _SPOKEN_SENTENCE_MAX) -> str:
    """把长句压到 ``limit`` 字以内，优先在最后一个逗号处断开（口播用）。"""
    text = sentence.rstrip('。？！')
    if len(text) <= limit:
        return text
    cut = text.rfind('，', 0, limit)
    return text[:cut] if cut >= limit // 2 else text[:limit]


def _pack(units: Sequence[str], target_paras: int, sep: str) -> List[str]:
    """按目标段落数把句子均分成若干段，段末补句号。"""
    if not units:
        return []
    per = max(1, -(-len(units) // max(1, target_paras)))
    blocks = [sep.join(units[i:i + per]) for i in range(0, len(units), per)]
    return [b if b.endswith(('。', '？', '！')) else f'{b}。' for b in blocks if b.strip()]


#: 从改写提示词里抠出「原文」整块（跨行，所以单独用 DOTALL 匹配）
_ORIGINAL = re.compile(r'原文：\s*\n+(.+?)\n+改写要求：', re.S)
#: 按句末标点切句，标点留在句尾
_SENTENCE = re.compile(r'[^。！？]*[。！？]|[^。！？]+$')


class MockAgent:
    """确定性假模型。实现 ``chat`` 即满足流水线要求。

    Args:
        fail_stages: 需要模拟失败的阶段名（如 ``{'body'}``），用于测试降级路径。
        short_paragraph: 正文段落故意写短，用于测试「单段过短」的判定。
        seed: 随机种子，保证多次运行结果一致。
    """

    #: 无共享可变状态，正文分段 / 平台改写可被多线程并发调用
    supports_concurrency = True

    def __init__(
        self,
        fail_stages: Optional[Iterable[str]] = None,
        *,
        short_paragraph: bool = False,
        seed: int = 7,
    ) -> None:
        self.fail_stages = set(fail_stages or ())
        self.short_paragraph = short_paragraph
        self._random = random.Random(seed)
        self.calls: List[str] = []

    # -- BaseAgent 接口 --------------------------------------------------
    def chat(self, message: str, history: Optional[List[Dict[str, str]]] = None) -> str:
        stage = _detect_stage(message)
        self.calls.append(stage)

        if stage in self.fail_stages:
            raise RuntimeError(f'MockAgent 故意让 {stage} 阶段失败')

        handler = {
            'outline': self._outline,
            'body': self._body,
            'title': self._title,
            'adapt': self._adapt,
        }.get(stage)
        if handler is None:
            return '（MockAgent 未识别该请求，返回占位内容。）'
        return handler(message)

    def available_tools(self) -> List[str]:
        return []

    def ask_with_tools(self, message: str) -> str:
        return self.chat(message)

    # -- 各阶段 ----------------------------------------------------------
    def _outline(self, prompt: str) -> str:
        # 刻意不把选题原文拼进分论点：长选题（20+ 字）会直接把
        # 「每条 ≤24 字」的校验顶穿，离线演示就一直是降级状态。
        points = _STYLE_OUTLINE[_detect_style(prompt)]
        return '\n'.join(f'{i}. {p}' for i, p in enumerate(points, 1))

    def _body(self, prompt: str) -> str:
        style = _detect_style(prompt)
        pool = _STYLE_BODY[style]
        point = _extract(prompt, r'当前要写的分论点：(.+)') or '这一部分'
        para_len = int(_extract(prompt, r'约 (\d+) 字') or 150)
        if self.short_paragraph:
            return f'{point}。就写这么多。'

        # 第 k 个分论点取语料的第 k 块，而不是每段都从池子开头循环：
        # 4 段正文各取四分之一，读起来是一条完整的时间线，也不会有复读感。
        index = self._point_index(prompt, point, pool, len(_STYLE_OUTLINE[style]))
        start = index * len(pool) // 4
        end = (index + 1) * len(pool) // 4
        chunk = pool[start:end] or pool

        # 这块语料本身就够长（约 1/4 篇），直接用；只有当它明显短于目标段长时
        # 才补循环——补循环意味着复读，宁可段落短一点也不重复。
        text = ''.join(chunk)
        if _cjk_len(text) < para_len * 0.6:
            text = _fill(chunk, para_len)

        # 只在第一段塞那两句「有问题」的话：既能演示 fact_scan 的 [待核实] 标注
        # 和 compliance 的命中清单，又不至于让整篇看起来像复读机。
        # 放在段尾而不是段首——段首是三种风格唯一「必须不同」的位置，
        # 让一句共用的道具句占住它，界面上看第一眼又会觉得三个风格一样。
        if index == 0:
            return f'{text}{_NUMBER_LINE}'
        return text

    def _title(self, prompt: str) -> str:
        titles = list(_STYLE_TITLES[_detect_style(prompt)])
        self._random.shuffle(titles)
        return '\n'.join(titles)

    def _adapt(self, prompt: str) -> str:
        """把提示词里的「原文」按平台规则重新排版。

        这里刻意**改写原文**，而不是另取一份平台语料：真实模型拿到的也是
        同一份正文，改编后三个版本必须能看出是「同一篇内容的三种表达」。
        """
        platform = _extract(prompt, r'改写成「(.+?)」版本') or '公众号'
        style = _detect_style(prompt)
        min_len = int(_extract(prompt, r'字数区间：(\d+)-\d+ 字') or 300)
        max_len = int(_extract(prompt, r'字数区间：\d+-(\d+) 字') or 1000)

        sentences = _sentences(self._original(prompt))
        if not sentences:
            sentences = _sentences(''.join(_STYLE_BODY[style]))

        # 目标篇幅取「原文长度」与「平台上限」的较小值，再留 20% 余量：
        # 抖音上限 600 字、公众号上限 2000 字，同一篇原文要落进各自的区间。
        total = sum(_cjk_len(s) for s in sentences)
        aim = min(int(max_len * 0.8), max(int(min_len * 1.05), total))
        selected = _take_until(sentences, aim)

        # 按平台要求的段落数分段，而不是每 3 句硬切一刀：
        # 规则里写着「5-15 段」，正文却出来 30 段，界面上会被一眼看出没守规矩。
        para_range = re.search(r'段落数：(\d+)-(\d+) 段', prompt)
        min_paras, max_paras = 3, 15
        if para_range:
            min_paras, max_paras = int(para_range.group(1)), int(para_range.group(2))
        target_paras = max(min_paras, min(max_paras, round((min_paras + max_paras) / 2)))

        tag_count = int(_extract(prompt, r'加 (\d+) 个话题标签') or 0)
        allow_emoji = '可以使用少量 emoji' in prompt
        use_heading = '可以用三级小标题' in prompt

        if platform == '小红书':
            # 短句分列：句子本身不拆（拆到逗号会把「不是你不努力，是顺序反了」
            # 切成两段，读起来断裂），但每句独占一行。每段一两句最像小红书，
            # 但句子多的时候要往回收，不能顶穿平台的 20 段上限。
            per_para = max(1, -(-len(selected) // max(1, max_paras)))
            blocks = _pack(selected, -(-len(selected) // per_para), '\n')
        elif platform == '抖音口播':
            # 口播稿：句子压到 20 字以内，每句是独立的一口气，用句号断开。
            # 不能用逗号连成一段——念出来就是一串停不下来的流水句。
            blocks = _pack([_shorten(s) for s in selected], target_paras, '。')
        else:
            # 公众号：完整句连成段，配三级小标题
            blocks = _pack(selected, target_paras, '')

        if use_heading:
            headings = _STYLE_OUTLINE[style][:3]
            for position, heading in enumerate(headings):
                index = min(position * max(1, len(blocks) // 3), len(blocks))
                blocks.insert(index, f'### {heading}')

        text = '\n\n'.join(b for b in blocks if b.strip())

        if allow_emoji and platform == '小红书':
            # 只加三处，平台规则写的是「少量 emoji 做视觉分隔」
            lines = text.split('\n\n')
            for order, index in enumerate((0, len(lines) // 2, len(lines) - 1)):
                if 0 <= index < len(lines):
                    lines[index] = f'{_EMOJI[order % len(_EMOJI)]} {lines[index]}'
            text = '\n\n'.join(lines)

        if tag_count:
            tags = ' '.join(_TAG_LINE.split()[:tag_count])
            text = f'{text}\n\n{tags}'

        # 正文太短时（例如上游有段落生成失败）补一点语料，保证落在平台区间内
        if _cjk_len(text) < min_len:
            filler = _fill(_STYLE_BODY[style], min_len - _cjk_len(text) + 40)
            text = f'{text}\n\n{filler}'
        return text

    # -- 内部工具 --------------------------------------------------------
    def _point_index(self, prompt: str, point: str, pool: List[str], count: int) -> int:
        """当前分论点在大纲里排第几（0 起），用于取语料区块。"""
        listed = re.findall(r'^\s*\d+[.、]\s*(.+)$', prompt, re.M)
        if point in listed:
            return min(listed.index(point), count - 1)
        return 0

    @staticmethod
    def _original(prompt: str) -> str:
        match = _ORIGINAL.search(prompt)
        return match.group(1).strip() if match else ''


def _sentences(text: str) -> List[str]:
    """把整段文本切成句子，句末标点保留在句尾。

    ``[待核实]`` 这类标记会留在句子中间，不影响切分。
    """
    flat = re.sub(r'\n+', '', text)
    return [s.strip() for s in _SENTENCE.findall(flat) if s.strip()]


def _extract(prompt: str, pattern: str) -> str:
    """从提示词里抠一个字段，抠不到返回空串。

    刻意**不加** ``re.S``：``(.+)`` 在 DOTALL 下会把提示词剩下的全文都吞进来，
    于是「分论点」字段变成「分论点 + 后面所有要求」，正文段落直接崩掉。
    """
    match = re.search(pattern, prompt)
    return match.group(1).strip() if match else ''
