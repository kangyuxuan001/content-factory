"""前端冒烟测试：用 Streamlit 官方 AppTest 真跑一遍界面脚本。

为什么值得测：界面代码最容易在「改了流水线接口」之后悄悄坏掉，
而 ``streamlit run`` 只有在浏览器打开时才会暴露异常。
``AppTest`` 能在一个进程里把脚本跑完并断言控件、指标与异常。

用「离线演示」后端跑，所以**不需要 API Key**。

运行：

    pytest tests/test_app.py -v
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

pytest.importorskip('streamlit', reason='未安装 streamlit 时跳过前端测试')

from streamlit.testing.v1 import AppTest  # noqa: E402

APP_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'app.py'
)


def _fresh_app() -> AppTest:
    """构造一个已加载但尚未提交任务的界面实例。"""
    at = AppTest.from_file(APP_PATH, default_timeout=60)
    at.run()
    assert not at.exception, f'页面首次渲染就报错：{at.exception}'
    return at


def _switch_to_mock(at: AppTest) -> None:
    """把后端切到离线演示，避免测试真的去调模型。"""
    backend = at.selectbox[0]
    backend.set_value('mock')


def test_page_renders_without_key():
    """没有 Key 也要能打开：侧边栏给提示，不影响页面结构。"""
    at = _fresh_app()
    assert at.title[0].value.startswith('✍️')
    assert len(at.tabs) == 0  # 未提交时没有结果区


def test_default_platform_selection_covers_all_three():
    at = _fresh_app()
    assert at.multiselect[0].value == ['wechat', 'xiaohongshu', 'douyin']


def test_submit_generates_versions_and_reports():
    """完整交互：切离线后端 → 填选题 → 提交 → 三个平台版本与报告都出现。"""
    at = _fresh_app()
    _switch_to_mock(at)
    at.text_input[0].set_value('小团队如何用 AI 工具提升内容产能')
    at.button[0].click()
    at.run()

    assert not at.exception, f'提交后报错：{at.exception}'

    # 概要指标：总耗时、阶段数、平台版本数、整体状态
    labels = [m.label for m in at.metric]
    assert '阶段数' in labels and '平台版本' in labels
    assert at.metric[1].value == '6'
    assert at.metric[2].value == '3'
    assert at.metric[3].value.startswith('✅')

    # 结果区四个 Tab（AppTest 会把内层的平台 Tab 也平铺出来，所以只按标签判断）
    tab_labels = [t.label for t in at.tabs]
    for expected in ('三平台版本', '自查报告', '大纲与标题', '阶段记录'):
        assert any(expected in label for label in tab_labels), f'缺少 Tab：{expected}'


def test_demo_mode_is_fast_and_token_free():
    """离线演示是答辩兜底路径，必须秒级完成。"""
    at = _fresh_app()
    _switch_to_mock(at)
    at.text_input[0].set_value('离线演示能否跑完整流程')
    at.button[0].click()
    at.run()

    assert not at.exception
    total = at.metric[0].value  # 形如 "0.0s"
    assert float(total.rstrip('s')) < 5


def test_single_platform_selection_is_respected():
    at = _fresh_app()
    _switch_to_mock(at)
    at.multiselect[0].set_value(['douyin'])
    at.text_input[0].set_value('只生成抖音口播稿')
    at.button[0].click()
    at.run()

    assert not at.exception
    assert at.metric[2].value == '1'


def test_empty_topic_shows_error_not_crash():
    at = _fresh_app()
    _switch_to_mock(at)
    at.text_input[0].set_value('   ')
    at.button[0].click()
    at.run()

    assert not at.exception
    assert any('选题不能为空' in e.value for e in at.error)


def test_platform_versions_show_real_check_numbers():
    """平台子页签里的指标必须读到 adapt 的检查结果。

    回归：adapt 曾把 checks 键写成显示名（「抖音口播」），前端按平台代号查
    （「douyin」）查不到，界面显示「中文字数 0 / 平台区间 - / 是否达标 否」，
    功能其实正常，只是数字没接上。
    """
    at = _fresh_app()
    _switch_to_mock(at)
    at.text_input[0].set_value('检查平台版本指标是否接上')
    at.button[0].click()
    at.run()

    assert not at.exception
    ranges = [m.value for m in at.metric if m.label == '平台区间']
    assert len(ranges) == 3, f'三个平台版本都应有区间指标，实际 {ranges}'
    for value in ranges:
        assert value != '-', f'平台区间没读到：{ranges}'
        low, _, high = value.partition('-')
        assert low.isdigit() and high.isdigit(), f'区间格式异常：{value}'

    chars = [m.value for m in at.metric if m.label == '中文字数']
    assert all(str(c).isdigit() and int(c) > 0 for c in chars), f'字数没读到：{chars}'


# ---------------------------------------------------------------------------
# 后端可用性前置检查
#
# 起因：用没装 ms_agent 的 Python 启动前端，切到 ModelScope-Agent 后生成，
# 六个阶段全空（0 字 / 区间 - / 否），耗时 0.1 秒，界面上不说明原因。
# 现在点生成前就检查，直接把「缺什么依赖、用哪个解释器启动」写在界面上。
# ---------------------------------------------------------------------------


def _app_module():
    import app as module  # 直接导入会打印 ScriptRunContext 警告，属正常

    return module


def test_backend_preflight_always_allows_mock():
    assert _app_module()._backend_problem('mock') == ''


def test_backend_preflight_reports_missing_module(monkeypatch):
    module = _app_module()
    monkeypatch.setattr(module, '_module_available', lambda name: False)
    monkeypatch.setenv('DASHSCOPE_API_KEY', 'sk-' + 'x' * 30)

    problem = module._backend_problem('ms_agent')
    assert 'ms_agent' in problem
    assert '没有安装' in problem
    # 报错要带上当前解释器路径，否则用户不知道自己在用哪个 Python
    assert sys.executable in problem


def test_backend_preflight_reports_missing_key(monkeypatch):
    module = _app_module()
    monkeypatch.setattr(module, '_module_available', lambda name: True)
    monkeypatch.delenv('DASHSCOPE_API_KEY', raising=False)

    assert 'DASHSCOPE_API_KEY' in module._backend_problem('openai_compat')


def test_backend_preflight_passes_when_ready(monkeypatch):
    module = _app_module()
    monkeypatch.setattr(module, '_module_available', lambda name: True)
    monkeypatch.setenv('DASHSCOPE_API_KEY', 'sk-' + 'x' * 30)

    assert module._backend_problem('ms_agent') == ''
