"""阶段内部的并发执行工具。

为什么是「阶段内部并行」而不是「六个阶段并行」
------------------------------------------------
六个阶段之间有严格的数据依赖：大纲 → 正文 → 质检 → 标题 → 改写 → 合规，
后一阶段的输入来自前一阶段的产出，阶段之间必须串行。

但阶段内部存在互不依赖的多次模型调用：

- 正文阶段：每个分论点独立成段，4 段之间没有先后关系；
- 改写阶段：公众号 / 小红书 / 抖音 三版各自独立改写。

把它们放进线程池并发执行，一次任务从约 9–10 次串行往返压到约 4 轮
（大纲 1 轮 → 正文 1 轮 → 标题 1 轮 → 改写 1 轮）。

为什么要检查 ``supports_concurrency``
------------------------------------
不是所有智能体都能被多线程同时调用：

- ``OpenAICompatAgent`` / ``MockAgent``：无共享可变状态，可以并发；
- ``MsAgentAgent``：底层 ``ms_agent.LLMAgent`` 会在实例上保存会话与配置
  （``session_log`` / ``runtime`` / ``config``），多线程共用同一实例会互相踩，
  所以它不声明并发能力，退化为串行。

并发线程数可用环境变量 ``PARALLEL_WORKERS`` 调整（默认 4，设为 1 即关闭并发）。
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, List, Sequence, TypeVar

T = TypeVar('T')
R = TypeVar('R')

#: 默认并发线程数上限
DEFAULT_WORKERS = 4


def max_workers() -> int:
    """读取并发线程数上限；环境变量非法时回退默认值。"""
    raw = os.getenv('PARALLEL_WORKERS', str(DEFAULT_WORKERS)).strip()
    try:
        return max(1, int(raw))
    except ValueError:
        return DEFAULT_WORKERS


def can_parallelize(agent, n_items: int) -> bool:
    """该智能体 + 该任务数是否适合并发。"""
    return (
        n_items > 1
        and bool(getattr(agent, 'supports_concurrency', False))
        and max_workers() > 1
    )


def map_ordered(agent, items: Sequence[T], fn: Callable[[T], R]) -> List[R]:
    """对每个元素执行 ``fn``，按输入顺序返回结果。

    - 智能体不支持并发（或元素不足 2 个 / ``PARALLEL_WORKERS=1``）时串行执行；
    - 任一任务抛出的异常会在所有任务结束后原样抛出（保持原有失败语义）。
    """
    if not can_parallelize(agent, len(items)):
        return [fn(item) for item in items]

    workers = min(max_workers(), len(items))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(fn, item) for item in items]
        results: List = []
        first_error: BaseException | None = None
        for future in futures:
            try:
                results.append(future.result())
            except BaseException as exc:  # noqa: BLE001 - 收集后在下方原样抛出
                if first_error is None:
                    first_error = exc
                results.append(None)
    if first_error is not None:
        raise first_error
    return results
