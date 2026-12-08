"""流水线状态机。

设计要点
--------
**不做什么**：不让智能体自主决定「下一步做哪件事」。阶段顺序写死在
:data:`agents.stages.STAGES` 里。

**为什么**：5 分钟现场演示要求流程可复现、进度可见、每一步可断言。
自由规划在一次演示里可能少走一步或多走一步，讲稿立刻对不上。
灵活性放在阶段内部——每段正文怎么写仍由模型自由发挥，
但「做哪一步、什么顺序」是确定的。

**重试与降级**：

- 阶段校验不通过（:attr:`StageStatus.DEGRADED`）时按预算重试；
- 预算用尽仍不达标，带着标注继续往下走，**不阻断主链路**；
- 阶段抛异常记为 ``FAILED`` 并继续，最终由 :class:`JobResult` 汇总，
  前端能明确指出「哪一步没完成」，而不是整页报错。
"""

from __future__ import annotations

import time
from typing import Callable, Dict, List, Optional

from agents.stages import STAGE_LABELS, STAGES
from agents.types import (
    Job,
    JobResult,
    PipelineContext,
    StageEvent,
    StageOutput,
    StageStatus,
)

EventHandler = Callable[[StageEvent], None]


class Pipeline:
    """按固定顺序执行六个阶段的编排器。"""

    def __init__(self, agent, registry=None) -> None:
        self.agent = agent
        if registry is None:
            from tools import build_default_registry

            registry = build_default_registry()
        self.registry = registry

    # -- 对外接口 ---------------------------------------------------------

    def run(self, job: Job, on_event: Optional[EventHandler] = None) -> JobResult:
        """执行一次完整的内容生成。

        Args:
            job: 任务输入。
            on_event: 进度回调，前端用它刷新进度条。

        Returns:
            含各阶段产出、耗时与降级标记的结果对象。
        """
        started = time.perf_counter()
        ctx = PipelineContext(job=job, agent=self.agent, registry=self.registry)

        for name, func, budget in STAGES:
            self._emit(on_event, StageEvent(stage=name, status=StageStatus.RUNNING,
                                            message=f'开始{STAGE_LABELS.get(name, name)}'))
            output = self._execute(name, func, budget, ctx, on_event)
            ctx.outputs[name] = output
            self._emit(on_event, StageEvent(stage=name, status=output.status,
                                            message=STAGE_LABELS.get(name, name),
                                            output=output))

        total_ms = int((time.perf_counter() - started) * 1000)
        return JobResult(job=job, stages=dict(ctx.outputs), total_ms=total_ms)

    @staticmethod
    def estimate_calls(job: Job) -> int:
        """估算一次任务大约会发起几次模型调用（用于成本估算与进度预估）。

        大纲 1 次 + 正文按分论点（按 4 段估）+ 标题 1 次 + 每个平台 1 次改写。
        不含重试。
        """
        return 1 + 4 + 1 + len(job.platforms)

    # -- 内部实现 ---------------------------------------------------------

    def _execute(self, name: str, func, budget: int,
                 ctx: PipelineContext, on_event: Optional[EventHandler]) -> StageOutput:
        """执行单个阶段，处理重试与异常兜底。"""
        attempts = 0
        output: Optional[StageOutput] = None

        while attempts <= budget:
            attempts += 1
            try:
                candidate = func(ctx)
            except Exception as exc:  # noqa: BLE001 - 阶段失败不应让整页崩掉
                candidate = StageOutput(
                    stage=name,
                    content='',
                    status=StageStatus.FAILED,
                    warnings=[f'{STAGE_LABELS.get(name, name)}失败：{exc}'],
                    elapsed_ms=0,
                )
                candidate.attempts = attempts
                return candidate

            candidate.attempts = attempts
            output = candidate

            # 通过则直接返回；降级且还有预算则重试
            if candidate.status != StageStatus.DEGRADED:
                return candidate
            if attempts > budget:
                break

            self._emit(on_event, StageEvent(
                stage=name,
                status=StageStatus.RUNNING,
                message=f'{STAGE_LABELS.get(name, name)}未达标，第 {attempts} 次重试',
            ))

        assert output is not None
        return output

    @staticmethod
    def _emit(handler: Optional[EventHandler], event: StageEvent) -> None:
        """安全地触发回调——前端渲染出错不应中断生成。"""
        if handler is None:
            return
        try:
            handler(event)
        except Exception:  # noqa: BLE001
            pass


def run_job(job: Job, agent, registry=None,
            on_event: Optional[EventHandler] = None) -> JobResult:
    """便捷函数：一次性跑完一个任务。"""
    return Pipeline(agent=agent, registry=registry).run(job, on_event=on_event)
