"""流水线测试：状态机、重试预算、降级与回调安全。

全部用 ``MockAgent`` 驱动，**不需要 API Key、不消耗 token、秒级完成**。
这既是单元测试，也是「答辩现场断网」时的兜底路径验证。

运行：

    pytest -v
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

from agents.mock import MockAgent  # noqa: E402
from agents.pipeline import Pipeline, run_job  # noqa: E402
from agents.stages import STAGES  # noqa: E402
from agents.types import Job, StageStatus  # noqa: E402


def _job(**kwargs) -> Job:
    defaults = dict(
        topic='自媒体内容创作的效率提升',
        platforms=['wechat', 'xiaohongshu', 'douyin'],
        style='dry',
        target_length=1200,
    )
    defaults.update(kwargs)
    return Job(**defaults)


# ---------------------------------------------------------------------------
# 主干路径
# ---------------------------------------------------------------------------


def test_full_pipeline_passes_with_mock_agent():
    """六阶段全绿——这是离线演示模式必须保证的状态。"""
    result = run_job(_job(), MockAgent())

    assert list(result.stages) == [name for name, _, _ in STAGES]
    assert not result.failed, [n for n, o in result.stages.items() if o.status is StageStatus.FAILED]
    assert not result.degraded, [n for n, o in result.stages.items() if o.status is StageStatus.DEGRADED]


def test_pipeline_produces_all_deliverables():
    result = run_job(_job(), MockAgent())

    assert len(result.outline) >= 3
    assert len(result.body) > 600
    assert len(result.titles) >= 3
    assert set(result.versions) == {'wechat', 'xiaohongshu', 'douyin'}
    assert result.compliance  # 合规报告按版本分键
    assert result.titles[0]['score'] > 0


def test_stage_events_cover_every_stage():
    """前端进度条依赖事件流：每个阶段至少一对 RUNNING + 结束事件。"""
    events = []
    run_job(_job(), MockAgent(), on_event=events.append)

    started = {e.stage for e in events if e.status is StageStatus.RUNNING}
    finished = {
        e.stage for e in events
        if e.status in (StageStatus.PASSED, StageStatus.DEGRADED, StageStatus.FAILED)
    }
    assert started == {name for name, _, _ in STAGES}
    assert finished == {name for name, _, _ in STAGES}


def test_broken_callback_does_not_break_generation():
    """前端渲染出错不该把生成搞挂——回调异常必须被吞掉。"""

    def boom(event):
        raise RuntimeError('前端炸了')

    result = run_job(_job(), MockAgent(), on_event=boom)
    assert result.stages['compliance'].status is StageStatus.PASSED


# ---------------------------------------------------------------------------
# 失败与降级
# ---------------------------------------------------------------------------


def test_failed_stage_is_reported_not_raised():
    """阶段抛异常记为 FAILED 并继续，最终由结果对象汇总。

    标题阶段没有逐条容错，模型接口挂了就是整阶段失败——
    界面据此提示「哪一步没完成」，而不是整页报错。
    """
    result = run_job(_job(), MockAgent(fail_stages={'title'}))

    title = result.stages['title']
    assert title.status is StageStatus.FAILED
    assert '失败' in title.warnings[0]
    assert result.failed is True
    # 主链路没有断：后面的阶段仍然跑完，平台版本照常产出
    assert result.stages['adapt'].content


def test_body_failure_degrades_and_uses_placeholder():
    """正文阶段逐段容错：单段失败用占位段落补位，整阶段只降级不失败。"""
    result = run_job(_job(), MockAgent(fail_stages={'body'}))

    body = result.stages['body']
    assert body.status is StageStatus.DEGRADED
    assert '生成未完成' in body.content
    # 失败段落数被真实统计出来，界面能说清「4 段里挂了几段」
    assert body.checks['失败段数'] == body.checks['分段数']
    assert result.degraded is True


def test_outline_failure_falls_back_to_topic():
    """大纲挂了也要能写正文，不能因为第一步失败就整篇空白。"""
    result = run_job(_job(), MockAgent(fail_stages={'outline'}))

    assert result.stages['outline'].status is StageStatus.FAILED
    assert '大纲为空' in ' '.join(result.stages['body'].warnings)
    assert result.stages['body'].content


def test_retry_budget_is_used_then_gives_up():
    """降级会按预算重试，但不会无限重试——预算是防止烧 token 的闸门。

    大纲阶段预算 2，最多 3 次尝试。
    """

    class AlwaysBadOutline(MockAgent):
        def _outline(self, prompt: str) -> str:
            return '太长了' * 10  # 每次都超标

    result = run_job(_job(), AlwaysBadOutline())
    outline = result.stages['outline']
    assert outline.status is StageStatus.DEGRADED
    assert outline.attempts == 3  # 1 次原始 + 2 次重试


def test_retry_recovers_after_transient_bad_output():
    """第一次输出不合格、第二次合格时，应当以 PASSED 结束。"""

    class FlakyOutline(MockAgent):
        def __init__(self):
            super().__init__()
            self.n = 0

        def _outline(self, prompt: str) -> str:
            self.n += 1
            if self.n == 1:
                return '1. ' + '废话' * 30  # 首轮超长，触发重试
            return super()._outline(prompt)

    result = run_job(_job(), FlakyOutline())
    outline = result.stages['outline']
    assert outline.status is StageStatus.PASSED
    assert outline.attempts == 2


def test_nothing_fails_when_platform_list_shrinks():
    """只选一个平台时，进度与改写都不该出错（演示常用单平台讲）。"""
    result = run_job(_job(platforms=['xiaohongshu']), MockAgent())
    assert list(result.versions) == ['xiaohongshu']
    assert not result.failed


# ---------------------------------------------------------------------------
# 输入校验与成本估算
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    'kwargs',
    [
        {'topic': '  '},
        {'platforms': []},
        {'platforms': ['weibo']},
        {'style': 'unknown'},
        {'target_length': 100},
    ],
)
def test_job_rejects_invalid_input(kwargs):
    """非法输入在构造时就报错，不要拖到流水线里才发现。"""
    with pytest.raises(ValueError):
        _job(**kwargs)


def test_estimate_calls_scales_with_platforms():
    one = Pipeline.estimate_calls(_job(platforms=['wechat']))
    three = Pipeline.estimate_calls(_job())
    assert three - one == 2


def test_job_ids_are_unique():
    """任务号用于对日志，重复就没法对账了。"""
    assert len({_job().job_id for _ in range(20)}) == 20
