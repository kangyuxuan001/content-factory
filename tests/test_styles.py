"""写作风格测试：三种风格必须产出**看得出差别**的内容。

这组用例的由来：界面上有「干货型 / 情绪型 / 故事型」三个选项，
但早期版本只有大纲阶段把风格注入提示词，正文和平台改写都没带风格，
三种风格跑出来几乎是同一篇文章——选项形同虚设。

所以这里锁两件事：

1. 四个提示词模板都带上了风格规范（真实模型路径）；
2. 三种风格的大纲、正文、标题确实不同（离线 Mock 路径）。

运行：

    pytest -v tests/test_styles.py
"""

from __future__ import annotations

import json
import os
import sys
from typing import Dict, List

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

from agents import prompts  # noqa: E402
from agents.mock import MockAgent, _cjk_len  # noqa: E402
from agents.pipeline import Pipeline, run_job  # noqa: E402
from agents.types import PLATFORM_NAMES, STYLE_GUIDES, Job  # noqa: E402
from tools import build_default_registry  # noqa: E402

STYLES = ('dry', 'emotional', 'story')

#: 每种风格独有的标志句：用来判断「这段文字是不是这个风格」。
#: 挑的都是在平台改写时会被保留的短句（小红书不拆句、抖音截断也留得住）。
STYLE_MARKERS = {
    'dry': '结论先行',
    'emotional': '我太懂那种感觉',
    'story': '去年这个时候',
}


def _job(style: str = 'dry', **kwargs) -> Job:
    defaults = dict(
        topic='自媒体内容创作的效率提升',
        platforms=['wechat', 'xiaohongshu', 'douyin'],
        style=style,
        target_length=1200,
    )
    defaults.update(kwargs)
    return Job(**defaults)


# ---------------------------------------------------------------------------
# 提示词层：四个模板都要带风格
# ---------------------------------------------------------------------------


@pytest.mark.parametrize('template', ['outline', 'body', 'adapt', 'title'])
def test_every_template_carries_style(template: str):
    """任何一步丢风格，整篇的语气就会往回掉——所以四个模板都要覆盖。"""
    text = prompts.load_prompt(template)
    assert '{{style_guide}}' in text, f'{template}.md 没有注入写作风格'


def test_style_guides_are_distinguishable():
    """三种风格的规范不能是同一句话，否则模型无从区分。"""
    guides = {style: STYLE_GUIDES[style] for style in STYLES}
    assert len(set(guides.values())) == 3
    # 每条规范都要说清「怎么写」，而不是只有「干货一点」这种形容词
    for style, guide in guides.items():
        assert len(guide) >= 30, f'{style} 的风格规范太笼统：{guide}'


def test_pipeline_prompts_all_carry_style():
    """整条流水线跑一遍，把每次请求的提示词收起来，逐条确认带上了风格。"""

    class Recorder:
        def __init__(self) -> None:
            self.prompts: List[str] = []

        def chat(self, message: str, history=None) -> str:
            self.prompts.append(message)
            return MockAgent().chat(message)

        def available_tools(self) -> List[str]:
            return []

    agent = Recorder()
    job = _job('story')
    Pipeline(agent, build_default_registry()).run(job)

    assert agent.prompts, '流水线没有发出任何请求'
    for prompt in agent.prompts:
        assert job.style_guide in prompt, '有请求没带写作风格，风格会在这一步丢失'


# ---------------------------------------------------------------------------
# 产出层：三种风格的结果必须不同
# ---------------------------------------------------------------------------


@pytest.fixture(scope='module')
def results() -> Dict[str, object]:
    return {style: run_job(_job(style), MockAgent()) for style in STYLES}


def test_outlines_differ_by_style(results):
    outlines = {style: tuple(results[style].outline) for style in STYLES}
    assert len(set(outlines.values())) == 3, '三种风格的大纲完全一致'


def test_bodies_differ_by_style(results):
    bodies = {style: results[style].body for style in STYLES}
    assert len(set(bodies.values())) == 3, '三种风格的正文完全一致'
    # 风格要出现在开头附近，而不是只埋在中间某一句里。
    # 三种正文的第一句是同一句「有问题的事实句」（那是给 fact_scan 用的道具），
    # 所以这里按风格的标志句判断，而不是比首字。
    for style, body in bodies.items():
        assert STYLE_MARKERS[style] in body[:200], f'{style} 的标志句没出现在正文开头'


def test_titles_differ_by_style(results):
    titles = {style: frozenset(t['title'] for t in results[style].titles) for style in STYLES}
    assert len(set(titles.values())) == 3, '三种风格的候选标题完全一致'


def test_style_survives_platform_rewrite(results):
    """平台改写只应该换排版，不应该把风格洗掉。

    做法：三个平台的每个版本里，都要能找到该风格的标志句。
    旧版本这里会挂——改写阶段另取语料，跟正文风格无关。
    """
    for platform in ('wechat', 'xiaohongshu', 'douyin'):
        texts = {style: results[style].versions[platform] for style in STYLES}
        assert len(set(texts.values())) == 3, f'{platform} 三个风格改写后内容一样'
        for style, text in texts.items():
            assert STYLE_MARKERS[style] in text, f'{platform} 版把 {style} 的风格洗掉了'


# ---------------------------------------------------------------------------
# 平台合规：Mock 也不能输出违反平台规则的结构
# ---------------------------------------------------------------------------


@pytest.fixture(scope='module')
def specs() -> Dict[str, dict]:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, 'data', 'platform_specs.json'), encoding='utf-8') as handle:
        data = json.load(handle)
    return {k: v for k, v in data.items() if isinstance(v, dict)}


@pytest.mark.parametrize('style', STYLES)
def test_versions_fit_platform_limits(results, specs, style):
    """字数与段数都要落在平台区间内。离线演示被问「这符合规则吗」时能当场对。"""
    for code, text in results[style].versions.items():
        spec = specs[code]
        chars = _cjk_len(text)
        paragraphs = len([p for p in text.split('\n\n') if p.strip()])
        assert spec['min_len'] <= chars <= spec['max_len'], (
            f'{style} 的 {PLATFORM_NAMES[code]} 版 {chars} 字，超出 '
            f'{spec["min_len"]}-{spec["max_len"]}'
        )
        assert spec['min_paragraphs'] <= paragraphs <= spec['max_paragraphs'], (
            f'{style} 的 {PLATFORM_NAMES[code]} 版 {paragraphs} 段，超出 '
            f'{spec["min_paragraphs"]}-{spec["max_paragraphs"]}'
        )


@pytest.mark.parametrize('style', STYLES)
def test_body_is_not_repeated(results, style):
    """正文四段不能把同一句话说两遍。

    每条语料句子都是唯一的，所以「句子去重后数量变少」就说明发生了复读。
    """
    sentences = [s for s in results[style].body.replace('\n', '').split('。') if s.strip()]
    assert len(sentences) == len(set(sentences)), f'{style} 的正文出现重复句子'
