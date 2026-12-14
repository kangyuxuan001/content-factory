"""正文扩写阶段。

按大纲里的每个分论点单独调用一次模型，而不是把整篇塞进一次请求：

- 单段失败只需重试该段，不必重写全文；
- 进度可见（4 段就是 4 次调用，前端能算出进度）；
- 单段上下文短，token 消耗可控。

某一段失败时用占位段落补位并记录 warning，不中断整篇生成。
"""

from __future__ import annotations

from typing import List

from agents import prompts
from agents.core import AgentError
from agents.types import PipelineContext, StageOutput, StageStatus, Timer

#: 单段最少字数，低于此值视为生成失败
MIN_PARA_CHARS = 80


def run(ctx: PipelineContext) -> StageOutput:
    """执行正文阶段。"""
    timer = Timer()
    job = ctx.job
    points: List[str] = ctx.points()

    warnings: List[str] = []

    if not points:
        # 大纲阶段完全失败时的兜底：用选题本身造一个分论点
        points = [job.topic]
        warnings.append('大纲为空，已按选题直接生成正文')

    outline_text = '\n'.join(f'{i}. {p}' for i, p in enumerate(points, 1))
    para_len = max(150, job.target_length // max(1, len(points)))
    platform_name = job.platform_name(job.platforms[0])

    paragraphs: List[str] = []
    failed: List[int] = []

    for index, point in enumerate(points, 1):
        prompt = prompts.build(
            'body',
            topic=job.topic,
            platform_name=platform_name,
            style_guide=job.style_guide,
            point=point,
            outline=outline_text,
            para_len=para_len,
        )
        try:
            paragraph = ctx.agent.chat(prompt).strip()
        except AgentError:
            # 依赖缺失 / Key 无效这类环境问题不是「这一段写得不好」，
            # 重试和占位都没意义，直接抛出去让界面显示真正原因。
            raise
        except Exception as exc:  # noqa: BLE001 - 单段失败不应中断全文
            paragraph = ''
            failed.append(index)
            warnings.append(f'第 {index} 段生成失败：{exc}')

        if len(paragraph) < MIN_PARA_CHARS:
            failed.append(index)
            warnings.append(f'第 {index} 段内容过短（{len(paragraph)} 字）')

        paragraphs.append(paragraph or f'（第 {index} 段生成未完成，分论点：{point}）')

    content = '\n\n'.join(paragraphs)
    status = StageStatus.DEGRADED if failed else StageStatus.PASSED

    return StageOutput(
        stage='body',
        content=content,
        checks={
            '分段数': len(points),
            '失败段数': len(set(failed)),
            '单段目标字数': para_len,
        },
        status=status,
        elapsed_ms=timer.elapsed_ms,
        warnings=warnings[:5],
        extra={'failed_paragraphs': sorted(set(failed))},
    )
