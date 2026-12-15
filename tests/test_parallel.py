"""并发执行测试：阶段内部并行不改变结果，且确实并发。

覆盖：
- ``map_ordered`` 保持输入顺序、异常原样抛出；
- 不支持并发的智能体（如 ms_agent）退化为串行；
- 正文 4 段 / 三平台改写并行后，输出与串行逐字一致；
- 正文阶段确实发生了并发（用最大并发计数断言，不靠计时，避免抖动）。

运行：

    pytest tests/test_parallel.py -v
"""

from __future__ import annotations

import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

from agents import parallel  # noqa: E402
from agents.core import MsAgentAgent, OpenAICompatAgent  # noqa: E402
from agents.mock import MockAgent  # noqa: E402
from agents.pipeline import run_job  # noqa: E402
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
# 能力声明
# ---------------------------------------------------------------------------


def test_agents_declare_concurrency_capability():
    """OpenAI 兼容端点与 Mock 可并发；LLMAgent 有实例级状态，不声明并发。"""
    assert OpenAICompatAgent.supports_concurrency is True
    assert MockAgent.supports_concurrency is True
    assert MsAgentAgent.supports_concurrency is False


# ---------------------------------------------------------------------------
# map_ordered 基础行为
# ---------------------------------------------------------------------------


def test_map_ordered_keeps_input_order():
    """先完成的元素不能插队：结果必须按输入顺序返回。"""

    def slow_double(value: int) -> int:
        time.sleep(0.05 * (5 - value))  # 序号越小越慢
        return value * 2

    assert parallel.map_ordered(MockAgent(), [1, 2, 3], slow_double) == [2, 4, 6]


def test_map_ordered_propagates_exception():
    class Boom(Exception):
        pass

    def explode(value: int) -> int:
        if value == 2:
            raise Boom('boom')
        return value

    with pytest.raises(Boom):
        parallel.map_ordered(MockAgent(), [1, 2, 3], explode)


def test_map_ordered_falls_back_to_serial_without_capability():
    class SerialOnly(MockAgent):
        supports_concurrency = False

    assert not parallel.can_parallelize(SerialOnly(), 4)
    assert parallel.can_parallelize(MockAgent(), 4)
    assert not parallel.can_parallelize(MockAgent(), 1)


def test_map_ordered_respects_worker_switch(monkeypatch):
    """PARALLEL_WORKERS=1 时关闭并发（答辩现场或排障可用）。"""
    monkeypatch.setenv('PARALLEL_WORKERS', '1')
    assert not parallel.can_parallelize(MockAgent(), 4)
    monkeypatch.setenv('PARALLEL_WORKERS', '4')
    assert parallel.can_parallelize(MockAgent(), 4)


# ---------------------------------------------------------------------------
# 阶段输出与串行一致
# ---------------------------------------------------------------------------


def test_parallel_output_equals_serial(monkeypatch):
    """正文 + 三平台改写在并发与串行下产出逐字一致。"""
    monkeypatch.setenv('PARALLEL_WORKERS', '1')
    serial = run_job(_job(), MockAgent())
    monkeypatch.setenv('PARALLEL_WORKERS', '4')
    par = run_job(_job(), MockAgent())

    assert serial.stages['body'].content == par.stages['body'].content
    assert serial.stages['body'].warnings == par.stages['body'].warnings
    assert serial.versions == par.versions
    assert serial.stages['adapt'].checks == par.stages['adapt'].checks


def test_body_stage_actually_runs_concurrently(monkeypatch):
    """用「同时在跑的段落数」断言并发，避免计时断言在慢机器上抖动。"""
    monkeypatch.setenv('PARALLEL_WORKERS', '4')

    class TrackingAgent(MockAgent):
        def __init__(self):
            super().__init__()
            self._lock = threading.Lock()
            self.active = 0
            self.max_active = 0

        def _body(self, prompt):
            with self._lock:
                self.active += 1
                self.max_active = max(self.max_active, self.active)
            time.sleep(0.1)
            with self._lock:
                self.active -= 1
            return super()._body(prompt)

    agent = TrackingAgent()
    result = run_job(_job(), agent)

    assert not result.failed
    assert agent.max_active >= 2, f'正文阶段没有并发：最大同时 {agent.max_active} 段'


def test_agent_error_still_fails_body_stage(monkeypatch):
    """并发中任一段遇到 AgentError（缺依赖/Key 无效）仍让整阶段 FAILED。"""
    monkeypatch.setenv('PARALLEL_WORKERS', '4')

    class KeyDeadAgent(MockAgent):
        def _body(self, prompt):
            raise __import__('agents.core', fromlist=['AgentError']).AgentError('key invalid')

    result = run_job(_job(), KeyDeadAgent())
    assert result.stages['body'].status is StageStatus.FAILED
    assert any('key invalid' in w for w in result.stages['body'].warnings)
