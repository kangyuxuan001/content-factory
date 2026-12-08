"""工具层测试：六个业务工具 + calculator。

这里测的是**业务判定**，不是「函数能被调用」。
每个用例都对应一条真实踩过的坑或一条设计决策，注释里写清楚了为什么这么断言。

运行：

    pytest -v

不需要 API Key —— 工具层零网络依赖。
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

from tools import build_default_registry  # noqa: E402
from tools.compliance import AhoCorasick, compliance_scan_impl  # noqa: E402
from tools.topic import topic_hint_impl  # noqa: E402
from tools.writing import fact_scan_impl, title_score_impl, word_stat_impl  # noqa: E402

EXPECTED_TOOLS = {
    'topic_hint',
    'word_stat',
    'title_score',
    'platform_spec',
    'fact_scan',
    'compliance_scan',
    'calculator',
}


def _call(name: str, **args):
    """调用工具并解析 JSON 返回，省掉每个用例手写 json.loads。"""
    raw = build_default_registry().call(name, args)
    return json.loads(raw)


# ---------------------------------------------------------------------------
# 注册表与 calculator
# ---------------------------------------------------------------------------


def test_registry_contains_all_business_tools():
    """七个工具一个都不能少：少一个，对应阶段就会静默降级。"""
    assert set(build_default_registry().names()) == EXPECTED_TOOLS


def test_calculator_basic():
    assert _call('calculator', expression='2*3+1')['result'] == 7


def test_calculator_rejects_unsafe_expression():
    """安全边界：不给它执行任意代码的机会。"""
    assert 'error' in _call('calculator', expression="__import__('os').system('ls')")


def test_calculator_rejects_division_by_zero():
    assert 'error' in _call('calculator', expression='1/0')


def test_unknown_tool_returns_error_not_crash():
    out = _call('no_such_tool')
    assert 'error' in out and 'available' in out


# ---------------------------------------------------------------------------
# word_stat：字数口径必须与「中文字数」一致
# ---------------------------------------------------------------------------


def test_word_stat_counts_chinese_only():
    """标点和英文不计入中文字数——否则平台字数校验会整体偏松。"""
    stat = word_stat_impl('你好，世界！hello')
    assert stat['中文字数'] == 4
    assert stat['字符数（含空格）'] == len('你好，世界！hello')


def test_word_stat_detects_long_sentence():
    """超过 50 字的句子被单独计数：移动端阅读的常见问题。"""
    long_sentence = '这是一个非常长的句子' * 8 + '。'
    stat = word_stat_impl(long_sentence)
    assert stat['超长句数（>50字）'] == 1
    assert stat['最长句长'] > 50


def test_word_stat_counts_paragraphs_by_blank_line():
    stat = word_stat_impl('第一段。\n\n第二段。\n\n第三段。')
    assert stat['段落数'] == 3


# ---------------------------------------------------------------------------
# title_score：评分口径来自 JSON，不在代码里
# ---------------------------------------------------------------------------


def test_title_score_prefers_ideal_length_with_number_and_benefit():
    titles = [
        '小团队如何用AI工具提升内容产能的完整实践指南',  # 21 字，含具体词
        '工具',
    ]
    ranking = title_score_impl(titles, 'wechat')
    assert ranking[0]['title'].startswith('小团队')
    assert ranking[0]['score'] > ranking[1]['score']
    assert ranking[0]['rank'] == 1


def test_title_score_penalizes_clickbait():
    """「震惊」这类词必须扣分，否则标题建议形同虚设。"""
    ranking = title_score_impl(['震惊！这样的写作方法居然能提升效率'], 'wechat')
    assert '标题党扣分' in ranking[0]['breakdown']
    assert ranking[0]['problems']


def test_title_score_respects_platform_limit():
    """抖音标题上限更严，同一标题在不同平台得分不同。"""
    title = '小团队如何用AI工具把内容产能提升一倍的完整复盘记录'
    douyin = title_score_impl([title], 'douyin')[0]
    assert '超出平台上限' in douyin['breakdown']


# ---------------------------------------------------------------------------
# fact_scan：宁可多标，但不能破坏正文结构
# ---------------------------------------------------------------------------


def test_fact_scan_flags_number_without_source():
    out = fact_scan_impl('这个方法让我的效率提升了 30% 。')
    assert out['可疑句数'] == 1
    assert '百分比' in out['命中'][0]['types']


def test_fact_scan_skips_sentence_with_source():
    """句子里交代了来源就不报——否则报告会被「据……」的句子淹没。"""
    out = fact_scan_impl('据官方统计，这个方法让效率提升了 30%。')
    assert out['可疑句数'] == 0


def test_fact_scan_ignores_chinese_rhetoric_numbers():
    """「三个参数」是修辞不是数据，纳入会造成大量误报（踩过的坑）。"""
    out = fact_scan_impl('这个函数需要三个参数，第一台机器就能跑。')
    assert out['可疑句数'] == 0


def test_fact_scan_mark_preserves_paragraph_structure():
    """关键回归：标注时必须保原文换行。

    早期实现是「拆句→加标记→重新拼接」，结果 ``\\n\\n`` 被吃掉，
    正文被压成一整段，后面的平台改写直接失去分段信息。
    """
    text = '第一段提到 30% 的提升。\n\n第二段提到 5 万元的预算。'
    out = fact_scan_impl(text, mark=True)
    marked = out['marked_text']
    assert marked.count('\n\n') == text.count('\n\n') == 1
    assert marked.count('[待核实]') == 2


# ---------------------------------------------------------------------------
# compliance_scan：AC 自动机 + 区间去重
# ---------------------------------------------------------------------------


def test_compliance_scan_hits_all_categories():
    out = compliance_scan_impl('这款产品效果最好，保证有效，稳赚不赔，加微信领取资料。')
    words = {h['word'] for h in out['命中']}
    assert {'最好', '保证有效', '稳赚不赔', '加微信'} <= words
    assert out['命中数'] == 4


def test_compliance_scan_dedups_contained_spans():
    """「稳赚不赔」里包含「稳赚」，只能报一次长词。

    早期版本会同时报两条，前端看起来像重复告警。
    """
    out = compliance_scan_impl('这个项目稳赚不赔。')
    assert out['命中数'] == 1
    assert out['命中'][0]['word'] == '稳赚不赔'


def test_compliance_scan_clean_text_no_hits():
    out = compliance_scan_impl('这篇文章讲的是如何安排每天的工作顺序。')
    assert out['命中数'] == 0
    assert out['命中'] == []


def test_aho_corasick_matches_naive_scan():
    """自动机的正确性用朴素匹配交叉验证——AC 的 fail 指针最容易写错。"""
    words = ['最好', '保证有效', '稳赚不赔', '加微信', '稳赚', '最好别']
    text = '最好别保证有效，稳赚不赔的项目才怪，加微信聊。'
    matcher = AhoCorasick(words)

    found = matcher.find(text)  # [(start, end, word), ...]
    naive = {
        (i, i + len(w), w)
        for w in words
        for i in range(len(text))
        if text.startswith(w, i)
    }

    # 每条命中都必须真实存在于原文，且是朴素匹配集合里的元素
    for start, end, word in found:
        assert text[start:end] == word
        assert (start, end, word) in naive

    # 同一结束位置只保留最长匹配（避免「稳赚」与「稳赚不赔」重复报警）
    by_end = {}
    for start, end, word in naive:
        by_end.setdefault(end, set()).add(word)
    expected = {
        (start, end, word)
        for start, end, word in naive
        if len(word) == max(len(w) for w in by_end[end])
    }
    assert set(found) == expected
    # 自动机本身不做区间去重，「稳赚」与「稳赚不赔」都会出现——
    # 去重发生在 compliance_scan_impl 的「包含区间」过滤里，见下一条用例。
    assert {'保证有效', '加微信', '稳赚不赔'} <= {w for _, _, w in found}


# ---------------------------------------------------------------------------
# topic_hint / platform_spec：规则来自数据
# ---------------------------------------------------------------------------


def test_topic_hint_matches_bucket():
    out = topic_hint_impl('新手如何挑选咖啡机')
    assert out['匹配分类'] != '通用'
    assert out['角度建议']


def test_topic_hint_falls_back_to_default_angles():
    """任何选题都必须有角度建议，不能返回空列表让大纲阶段裸奔。"""
    out = topic_hint_impl('一个完全不在词库里的选题：宇宙尘埃收集指南')
    assert out['来源'] == '通用角度（未命中分类库）'
    assert len(out['角度建议']) >= 1


def test_platform_spec_returns_rules():
    out = _call('platform_spec', platform='xiaohongshu')
    assert out['min_len'] == 300 and out['tag_count'] == 5
    assert out['allow_emoji'] is True


def test_platform_spec_unknown_platform_returns_error():
    out = _call('platform_spec', platform='weibo')
    assert 'error' in out
    assert 'wechat' in out['可用平台']


@pytest.mark.parametrize('platform, top', [('wechat', 2000), ('douyin', 600)])
def test_platform_spec_matches_json(platform, top):
    out = _call('platform_spec', platform=platform)
    assert out['max_len'] == top
