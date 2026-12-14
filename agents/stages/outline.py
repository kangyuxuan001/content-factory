"""大纲生成阶段。

输入：``job.topic``、``job.style``
输出：``StageOutput.content`` 为原始模型回复，``extra['points']`` 为解析出的分论点列表

校验：分论点数量 ≥ 3 且每条 ≤ 24 字。不满足时状态置为 DEGRADED，
由流水线按重试预算重试；重试用尽后带着标注继续往下走，不阻断主链路。
"""

from __future__ import annotations

import re
from typing import List

from agents import prompts
from agents.types import PipelineContext, StageOutput, StageStatus, Timer

#: 匹配「1. 内容」「2、内容」「- 内容」这类列表行
_LIST_LINE = re.compile(r'^\s*(?:\d+[.、)．]|[-*•])\s*(.+?)\s*$')

#: 分论点字数上限
MAX_POINT_CHARS = 24
#: 分论点数量下限
MIN_POINTS = 3


def parse_points(text: str) -> List[str]:
    """从模型回复中解析分论点列表。

    模型偶尔会不按格式输出（比如用「一、二、」或直接分段），
    因此解析做了三层兜底：编号行 → 短行 → 空列表。
    """
    points: List[str] = []
    for line in (text or '').splitlines():
        match = _LIST_LINE.match(line)
        if match:
            candidate = match.group(1).strip()
            # 去掉可能的加粗标记与句末标点
            # 注意顺序：``**先说结论**。`` 必须一次性剥掉星号和句号，
            # 先 strip('*') 再 strip('。') 会因为句号挡在外面而失败。
            candidate = candidate.strip('*。').strip()
            if candidate:
                points.append(candidate)

    if len(points) >= MIN_POINTS:
        return points[:5]

    # 兜底：模型没按编号输出时，取长度合适的非空行
    fallback = [
        line.strip().strip('*').strip('。')
        for line in (text or '').splitlines()
        if 4 <= len(line.strip()) <= MAX_POINT_CHARS * 2 and line.strip()
    ]
    return (points or fallback)[:5]


def run(ctx: PipelineContext) -> StageOutput:
    """执行大纲阶段。"""
    timer = Timer()
    job = ctx.job

    hint = ctx.call_tool('topic_hint', {'topic': job.topic})
    angles = '\n'.join(f'- {a}' for a in hint.get('角度建议', [])) or '- 无可用角度，自行判断'

    prompt = prompts.build(
        'outline',
        platform_name=job.platform_name(job.platforms[0]),
        topic=job.topic,
        angles=angles,
        style_guide=job.style_guide,
    )

    raw = ctx.agent.chat(prompt)
    points = parse_points(raw)

    warnings: List[str] = []
    status = StageStatus.PASSED

    if len(points) < MIN_POINTS:
        status = StageStatus.DEGRADED
        warnings.append(f'分论点仅 {len(points)} 个，少于要求的 {MIN_POINTS} 个')
    overlong = [p for p in points if len(p) > MAX_POINT_CHARS]
    if overlong:
        status = StageStatus.DEGRADED
        warnings.append(f'{len(overlong)} 条分论点超过 {MAX_POINT_CHARS} 字：{overlong[0][:20]}…')

    return StageOutput(
        stage='outline',
        content=raw.strip(),
        checks={
            '分论点数': len(points),
            '最长分论点字数': max((len(p) for p in points), default=0),
            '要求': f'≥{MIN_POINTS} 条，每条 ≤{MAX_POINT_CHARS} 字',
        },
        status=status,
        elapsed_ms=timer.elapsed_ms,
        warnings=warnings,
        extra={'points': points, 'angles': hint.get('角度建议', [])},
    )
