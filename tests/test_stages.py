"""阶段层测试：每个阶段的解析、校验与降级判定。

这些都是「模型输出不可控」时必须由代码兜住的地方，
每一条用例背后都对应一次真实的坏输出或一次踩过的坑。

运行：

    pytest -v
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agents.core import AgentError  # noqa: E402
from agents.mock import MockAgent  # noqa: E402
from agents.pipeline import Pipeline  # noqa: E402
from agents.stages.outline import MAX_POINT_CHARS, parse_points  # noqa: E402
from agents.stages.title import _extract_titles  # noqa: E402
from agents.types import Job, StageStatus  # noqa: E402
from tools import build_default_registry  # noqa: E402


def _job(**kwargs) -> Job:
    defaults = dict(
        topic='自媒体内容创作的效率提升',
        platforms=['wechat', 'xiaohongshu', 'douyin'],
        style='dry',
        target_length=1200,
    )
    defaults.update(kwargs)
    return Job(**defaults)


def _run(agent, job=None, registry=None):
    return Pipeline(agent, registry or build_default_registry()).run(job or _job())


# ---------------------------------------------------------------------------
# 大纲解析：三层兜底
# ---------------------------------------------------------------------------


def test_parse_points_standard_numbered_list():
    text = '1. 先想清楚要解决什么\n2. 把事情拆小\n3. 定期回看复盘'
    assert parse_points(text) == ['先想清楚要解决什么', '把事情拆小', '定期回看复盘']


def test_parse_points_accepts_other_bullet_styles():
    """模型常换编号风格（「2、」「- 」），解析不能只认「1. 」。"""
    text = '1) 先说结论\n2、拆解问题\n- 留出缓冲'
    assert len(parse_points(text)) == 3


def test_parse_points_falls_back_to_short_lines():
    """模型完全没编号时，退化成「取长度合适的行」，而不是返回空列表。"""
    text = '先想清楚问题\n再把事情拆小\n最后留出缓冲'
    points = parse_points(text)
    assert len(points) == 3
    assert points[0] == '先想清楚问题'


def test_parse_points_strips_bold_and_trailing_period():
    text = '1. **先说结论**。\n2. 拆解问题。\n3. 留出缓冲。'
    assert parse_points(text)[0] == '先说结论'


def test_outline_stage_degrades_when_points_too_long():
    """超过字数上限要判降级——过长的分论点会让正文段落跑偏。"""

    class LongPointAgent(MockAgent):
        def _outline(self, prompt: str) -> str:
            long_point = '这个分论点写得非常长' * 4
            return f'1. {long_point}\n2. 短一点的分论点\n3. 另一个分论点'

    result = _run(LongPointAgent())
    outline = result.stages['outline']
    # 每次重试都是同样的坏输出，预算用尽后应为 DEGRADED，而不是 FAILED
    assert outline.status is StageStatus.DEGRADED
    assert outline.checks['最长分论点字数'] > MAX_POINT_CHARS
    assert '超过' in ' '.join(outline.warnings)
    # 降级不阻断主链路：后续阶段仍然产出了结果
    assert result.stages['adapt'].content


# ---------------------------------------------------------------------------
# 标题解析：不能把开头的数字一起吃掉
# ---------------------------------------------------------------------------


def test_extract_titles_keeps_leading_numbers():
    """回归：早期用 lstrip('0123456789.') 把「500元…」截成了「元…」。"""
    raw = '1. 500元、1000元、2000元三档怎么选\n2. 预算有限该买哪一档'
    titles = _extract_titles(raw)
    assert titles[0].startswith('500元')


def test_extract_titles_drops_quotes_and_bullets():
    raw = '「先说结论：顺序比工具重要」\n- 三个步骤把内容产能翻一倍'
    titles = _extract_titles(raw)
    assert titles[0] == '先说结论：顺序比工具重要'
    assert titles[1] == '三个步骤把内容产能翻一倍'


# ---------------------------------------------------------------------------
# 质检与改写
# ---------------------------------------------------------------------------


def test_quality_stage_degrades_on_short_body():
    """段落写短了必须判降级，而不是悄悄放过——这是篇幅承诺的底线。"""
    result = _run(MockAgent(short_paragraph=True))
    assert result.stages['body'].status is StageStatus.DEGRADED
    warnings = ' '.join(result.stages['quality'].warnings)
    assert '低于目标的' in warnings


def test_quality_stage_marks_facts_into_body():
    """标注后的文本要成为下游的正文源，[待核实] 才可能带到最终产物里。"""
    result = _run(MockAgent())
    assert '[待核实]' in result.body
    assert result.stages['quality'].checks['可疑句数'] > 0


def test_adapt_prompt_does_not_mention_other_platforms():
    """回归：改写提示词里不能出现其它平台的名字。

    早期把「小红书和抖音不要用标题符号」写死在模板里，
    导致三条改写提示词互相串味，三个版本长度完全一致。
    """

    class CapturingAgent(MockAgent):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self.prompts = []

        def chat(self, message, history=None):
            if '把下面这篇正文改写成' in message:
                self.prompts.append(message)
            return super().chat(message, history)

    agent = CapturingAgent()
    _run(agent)
    assert len(agent.prompts) == 3
    for prompt in agent.prompts:
        head = prompt.split('原文：')[0]
        mentioned = [p for p in ('公众号', '小红书', '抖音') if p in head]
        assert len(mentioned) == 1, f'改写提示词里出现了多个平台名：{mentioned}'


def test_adapt_versions_differ_per_platform():
    """三个版本必须真的不一样（字数、结构），否则说明模型没按平台改写。"""
    result = _run(MockAgent())
    versions = result.versions
    assert set(versions) == {'wechat', 'xiaohongshu', 'douyin'}
    lengths = [len(v) for v in versions.values()]
    assert len(set(lengths)) == 3
    assert '###' in versions['wechat']
    assert '###' not in versions['douyin']


def test_adapt_with_single_platform_still_works():
    result = _run(MockAgent(), _job(platforms=['douyin']))
    assert list(result.versions) == ['douyin']
    assert result.stages['adapt'].checks['douyin']['达标'] is True


# ---------------------------------------------------------------------------
# 合规阶段汇总
# ---------------------------------------------------------------------------


def test_compliance_merged_hits_dedup_found_in():
    """同一个词在一个版本里命中多次，found_in 只记一次版本名。"""

    class DirtyAdaptAgent(MockAgent):
        def _adapt(self, prompt: str) -> str:
            return '保证有效，真的保证有效，而且保证有效。'

    result = _run(DirtyAdaptAgent(), _job(platforms=['wechat', 'xiaohongshu']))
    merged = result.stages['compliance'].extra['merged_hits']
    hit = next(h for h in merged if h['word'] == '保证有效')
    assert len(hit['found_in']) == len(set(hit['found_in']))
    # 正文里也命中过（MockAgent 正文里就有一句「保证有效」）
    assert set(hit['found_in']) == {'body', 'wechat', 'xiaohongshu'}


def test_compliance_scans_body_and_every_version():
    result = _run(MockAgent())
    checks = result.stages['compliance'].checks
    assert checks['涉及版本数'] == 4  # 正文 + 三个平台版本


# ---------------------------------------------------------------------------
# 环境类错误不该被阶段容错吞掉
# ---------------------------------------------------------------------------


def test_agent_error_is_not_swallowed_by_body_stage():
    """依赖缺失 / Key 无效要「快速失败」，不能变成「这几段写得不好」。

    实测踩过的坑：用没装 ms_agent 的 Python 启动前端，切到 ModelScope-Agent 后
    六个阶段全空、耗时 0.1 秒，界面上只看到「有阶段失败」和一堆 0，
    看不出真正原因是依赖缺失——因为 body / adapt 把 AgentError 当普通异常吞了。
    """

    class BrokenAgent(MockAgent):
        def chat(self, message, history=None):
            raise AgentError('未安装 ms_agent。')

    result = _run(BrokenAgent(), _job(platforms=['wechat']))

    assert result.stages['outline'].status is StageStatus.FAILED
    # 关键：不是 degraded，也不是「3 个空版本」
    assert result.stages['body'].status is StageStatus.FAILED
    assert '未安装 ms_agent' in result.stages['body'].warnings[0]


def test_agent_error_is_not_swallowed_by_adapt_stage():
    """adapt 单平台失败可以降级，但环境错误必须抛出。"""

    class FailAtAdapt(MockAgent):
        def chat(self, message, history=None):
            if '把下面这篇正文改写成' in message:
                raise AgentError('DASHSCOPE_API_KEY 无效')
            return super().chat(message, history)

    result = _run(FailAtAdapt(), _job(platforms=['wechat', 'xiaohongshu']))

    assert result.stages['adapt'].status is StageStatus.FAILED
    assert 'DASHSCOPE_API_KEY 无效' in result.stages['adapt'].warnings[0]
