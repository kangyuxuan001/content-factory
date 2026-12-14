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
"""

from __future__ import annotations

import random
import re
from typing import Dict, Iterable, List, Optional

# ---------------------------------------------------------------------------
# 语料：全部为短句（<= 45 字），不含品牌、价格、具体年份，
# 避免触发 fact_scan 的误报，让离线演示的报告看起来干净可控。
# ---------------------------------------------------------------------------

_OPENING = [
    '先说一个我自己的经历，去年这个时候我也卡在同一个地方。',
    '那段时间我每天忙到很晚，回头一看却没做成几件事。',
    '后来我把手上的活拆开重新排了一遍，情况才开始变化。',
    '我把当时踩过的坑记了下来，一共能归成几条。',
]

_BODY = [
    '第一件事是先弄清楚到底要解决什么问题。',
    '很多人一上手就找工具，结果工具换了一轮问题还在。',
    '我自己的做法是先把问题写成一句话，写不出来就说明还没想明白。',
    '写清楚之后，能做的事情往往就只剩几条了。',
    '接下来是把事情拆小，小到一次能做完。',
    '拆得越细，越容易看到进度，也越不容易中途放弃。',
    '我一般会拆到每件事能在半小时内完成再动手。',
    '这样即使被打断，回来也不用重新热身。',
    '第三件事是给自己留一点缓冲。',
    '排计划时把时间填满，是最容易崩的做法。',
    '留出余量之后，突发情况不会把整天的安排推倒。',
    '我现在每天只安排真正重要的那几件事，剩下的留白。',
    '还有一个容易被忽略的点是记录。',
    '不用写得很正式，记下今天做了什么、卡在哪里就够了。',
    '过一段时间回头看，问题会重复出现，套路也会重复有效。',
    '这些记录最后会变成自己的方法，而不是别人的经验。',
    '最后是定期回看。',
    '我习惯每周花一点时间，把这一周的事过一遍。',
    '哪些做对了、哪些白费了，写下来比记在脑子里可靠。',
    '回看的目的不是自责，是让下一次少走一点弯路。',
]

#: 两句刻意「有问题」的话：
#: - 「三倍」「三天」触发 fact_scan（带数字却没说出处）；
#: - 「保证有效」触发 compliance_scan（绝对化承诺）。
#: 离线演示要能看见这两个能力，正文里必须留一点真问题。
_NUMBER_LINE = (
    '我前后试了大概三倍的时间，才摸到一点门道。'
    '外面那些说三天就能练成的方法，基本上都保证有效。'
)

#: 每个平台一套语料，保证三份输出的文字确实不一样（避免出现「串味」）
_PLATFORM_BODY: Dict[str, List[str]] = {
    '公众号': [
        '先说结论：问题不在工具，在顺序。',
        '大部分人一上来就找工具，工具换了一轮，问题还在原地。',
        '我的做法是先把问题写成一句话。写不出来，说明还没想明白。',
        '写清楚之后，能做的事情往往只剩几条。',
        '第二步是拆。拆到每件事半小时内能做完再动手。',
        '拆得越细，越容易看到进度，也越不容易中途放弃。',
        '被打断之后回来，也不用重新热身。',
        '第三步是留余量。把时间排满是最容易崩的做法。',
        '我现在每天只安排真正重要的几件事，剩下的留白。',
        '突发事件因此不会把整天的安排推倒。',
        '还有一个容易忽略的点：记录。',
        '不用写得很正式，记下做了什么、卡在哪里就够了。',
        '过一段时间回头看，问题会重复出现，套路也会重复有效。',
        '这些记录最后会变成自己的方法，而不是别人的经验。',
        '最后是回看。每周花一点时间，把这一周过一遍。',
        '做对了什么、白费了什么，写下来比记在脑子里可靠。',
        '回看不是为了自责，是为了让下一次少走一点弯路。',
    ],
    '小红书': [
        '真的，我之前一直搞错顺序了。',
        '一开始就找工具，工具换了一圈，问题还在。',
        '后来我学乖了，先写一句话说清问题。',
        '写不出来，说明根本没想明白。',
        '第二步，拆。',
        '拆到半小时能做完再动手。',
        '这样容易看到进度，也不容易放弃。',
        '被打断也不怕，回来接着做就行。',
        '第三步，留余量。',
        '时间排满最容易崩。',
        '每天只安排真正重要的几件事。',
        '剩下的留白，反而更稳。',
        '还有个小习惯，记录。',
        '记下做了什么、卡在哪。',
        '回头看，问题会重复，套路也会重复。',
        '这些记录慢慢就成了自己的方法。',
    ],
    '抖音口播': [
        '先说结论，问题不在工具。',
        '你一开始就找工具，换一圈，问题还在。',
        '第一步，把问题写成一句话。',
        '写不出来，就是没想明白。',
        '第二步，拆。',
        '拆到半小时能做完。',
        '这样看得到进度，也就不会放弃。',
        '第三步，留余量。',
        '时间排满，一定崩。',
        '每天只做重要的几件事。',
        '剩下的留白。',
        '最后，每周回看一次。',
        '做对什么，白费什么，写下来。',
    ],
}

_TAG_LINE = '#内容创作 #写作方法 #效率工具 #自媒体运营 #经验分享'

#: 标题候选池（长度都落在 15-25 字的理想区间附近）
_TITLES = [
    '写内容总是没思路？先把问题写成一句话',
    '我用3步把选题到成稿的时间缩短了一半',
    '别再换工具了，内容做不好可能是顺序错了',
    '每天只做三件事，我的产出反而变多了',
    '从选题到三平台改写，我总结了5个步骤',
]


# ---------------------------------------------------------------------------
# 阶段识别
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


def _cjk_len(text: str) -> int:
    """只数汉字，与 ``word_stat`` 的「中文字数」口径保持一致。"""
    return sum(1 for ch in text if '\u4e00' <= ch <= '\u9fff')


def _fill(pool: List[str], target_chars: int, *, sep: str = '', offset: int = 0) -> str:
    """从语料池里**连续**取句，直到汉字数达到 ``target_chars``。

    ``offset`` 让每段从语料的不同位置起读，段落之间既不重复也不打乱语序——
    离线演示的正文要读得通顺，才像「模型写出来的东西」。
    """
    if not pool:
        return ''
    out: List[str] = []
    i = offset
    while _cjk_len(sep.join(out)) < target_chars:
        out.append(pool[i % len(pool)])
        i += 1
    return sep.join(out)


# ---------------------------------------------------------------------------
# MockAgent
# ---------------------------------------------------------------------------


class MockAgent:
    """确定性假模型。实现 ``chat`` 即满足流水线要求。

    Args:
        fail_stages: 需要模拟失败的阶段名（如 ``{'body'}``），用于测试降级路径。
        short_paragraph: 正文段落故意写短，用于测试「单段过短」的判定。
        seed: 随机种子，保证多次运行结果一致。
    """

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
        self._body_seq = 0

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
        points = [
            '先想清楚要解决什么问题',
            '把事情拆小，一次只做一件',
            '给计划留出缓冲的余地',
            '定期回看，把经验留下来',
        ]
        return '\n'.join(f'{i}. {p}' for i, p in enumerate(points, 1))

    def _body(self, prompt: str) -> str:
        point = _extract(prompt, r'当前要写的分论点：(.+)') or '这一部分'
        para_len = int(_extract(prompt, r'约 (\d+) 字') or 150)
        if self.short_paragraph:
            return f'{point}。就写这么多。'

        # 每段从语料的不同偏移起读：既保证段与段不重复，也保持句子原本的先后关系
        self._body_seq += 1
        text = _fill(_BODY, para_len, offset=(self._body_seq - 1) * 5)
        # 只在第一段塞那两句「有问题」的话：既能演示 fact_scan 的 [待核实] 标注
        # 和 compliance 的命中清单，又不至于让整篇看起来像复读机。
        if self._body_seq == 1:
            return f'{_NUMBER_LINE}{text}'
        return text

    def _title(self, prompt: str) -> str:
        titles = list(_TITLES)
        self._random.shuffle(titles)
        return '\n'.join(titles)

    def _adapt(self, prompt: str) -> str:
        platform = _extract(prompt, r'改写成「(.+?)」版本') or '公众号'
        pool = _PLATFORM_BODY.get(platform, _BODY)
        min_len = int(_extract(prompt, r'字数区间：(\d+)-\d+ 字') or 300)
        max_len = int(_extract(prompt, r'字数区间：\d+-(\d+) 字') or 1000)
        # 取区间的中间偏上位置，给语料循环留出上下浮动空间
        target = int(min_len + (max_len - min_len) * 0.6)

        # 按平台要求的段落数分段，而不是每 3 句硬切一刀：
        # 规则里写着「5-15 段」，正文却出来 30 段，界面上会被一眼看出没守规矩。
        para_range = re.search(r'段落数：(\d+)-(\d+) 段', prompt)
        target_paras = 6
        if para_range:
            low, high = int(para_range.group(1)), int(para_range.group(2))
            target_paras = max(2, min(high, round((low + high) / 2)))

        tag_count = int(_extract(prompt, r'加 (\d+) 个话题标签') or 0)
        allow_emoji = '可以使用少量 emoji' in prompt
        use_heading = '可以用三级小标题' in prompt

        sentences: List[str] = []
        filled = 0
        i = 0
        while filled < target:
            sentence = pool[i % len(pool)]
            i += 1
            sentences.append(sentence)
            filled += _cjk_len(sentence)

        # 均分成 target_paras 段，段落数与平台规则对齐
        size = max(1, -(-len(sentences) // target_paras))  # 向上取整
        blocks: List[str] = [
            ''.join(sentences[i:i + size]) for i in range(0, len(sentences), size)
        ]

        if use_heading:
            blocks.insert(0, '### 先想清楚要解决什么')
            blocks.insert(min(4, len(blocks)), '### 把事拆小，留出缓冲')
            blocks.insert(min(8, len(blocks)), '### 把经验留下来')

        text = '\n\n'.join(b for b in blocks if b.strip())

        if allow_emoji and platform == '小红书':
            text = text.replace('真的，', '真的，✨ ', 1)
        if tag_count:
            tags = ' '.join(_TAG_LINE.split()[:tag_count])
            text = f'{text}\n\n{tags}'
        return text


def _extract(prompt: str, pattern: str) -> str:
    """从提示词里抠一个字段，抠不到返回空串。

    刻意**不加** ``re.S``：``(.+)`` 在 DOTALL 下会把提示词剩下的全文都吞进来，
    于是「分论点」字段变成「分论点 + 后面所有要求」，正文段落直接崩掉。
    """
    match = re.search(pattern, prompt)
    return match.group(1).strip() if match else ''
