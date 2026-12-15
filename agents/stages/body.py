"""正文扩写阶段。

按大纲里的每个分论点单独调用一次模型，而不是把整篇塞进一次请求：

- 单段失败只需重试该段，不必重写全文；
- 进度可见（4 段就是 4 次调用，前端能算出进度）；
- 单段上下文短，token 消耗可控。

各段之间没有依赖，支持并发的智能体会把 4 段并行发出（见 ``agents/parallel.py``），
把串行的 4 次网络往返压缩成 1 轮。

某一段失败时用占位段落补位并记录 warning，不中断整篇生成。
"""

from __future__ import annotations

from typing import List

from agents import parallel, prompts
from agents.core import AgentError
from agents.types import PipelineContext, StageOutput, StageStatus, Timer

#: 单段最少字数，低于此值视为生成失败
MIN_PARA_CHARS = 80


def _write_paragraph(ctx: PipelineContext, job, index: int, point: str,
                     outline_text: str, para_len: int, platform_name: str):
    """生成单个段落，返回 ``(index, point, paragraph, warnings)``。

    单段普通异常在这里消化成 warning；``AgentError``（缺依赖 / Key 无效）
    必须原样抛出，让界面显示真正原因。
    """
    prompt = prompts.build(
        'body',
        topic=job.topic,
        platform_name=platform_name,
        style_guide=job.style_guide,
        point=point,
        outline=outline_text,
        para_len=para_len,
    )
    warnings: List[str] = []
    try:
        paragraph = ctx.agent.chat(prompt).strip()
    except AgentError:
        raise
    except Exception as exc:  # noqa: BLE001 - 单段失败不应中断全文
        paragraph = ''
        warnings.append(f'第 {index} 段生成失败：{exc}')

    if len(paragraph) < MIN_PARA_CHARS:
        warnings.append(f'第 {index} 段内容过短（{len(paragraph)} 字）')

    return index, point, paragraph, warnings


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

    items = list(enumerate(points, 1))
    results = parallel.map_ordered(
        ctx.agent,
        items,
        lambda item: _write_paragraph(
            ctx, job, item[0], item[1], outline_text, para_len, platform_name
        ),
    )

    paragraphs: List[str] = []
    failed: List[int] = []
    for index, point, paragraph, para_warnings in results:
        warnings.extend(para_warnings)
        if para_warnings:
            failed.append(index)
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
