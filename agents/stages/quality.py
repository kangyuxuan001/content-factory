"""结构质检与事实扫描阶段（纯工具，不调用模型）。

这一步是整个项目里最能体现设计意图的地方：**生成交给模型，判定交给代码**。

做两件事：

1. ``word_stat`` 统计字数、句长、段落数，判断是否达到目标篇幅、
   是否存在超长句（移动端阅读的常见问题）；
2. ``fact_scan`` 扫描「带具体数字但没交代出处」的句子，并在句末标注
   ``[待核实]``——标注后的文本会作为后续阶段的正文，标记一路带到最终产物。

因此本阶段不消耗 token，即使模型接口不可用也能独立运行——这也是演示的兜底路径。
"""

from __future__ import annotations

from typing import Any, Dict, List

from agents.types import PipelineContext, StageOutput, StageStatus, Timer

#: 篇幅低于目标字数的这个比例时告警
LENGTH_TOLERANCE = 0.6


def run(ctx: PipelineContext) -> StageOutput:
    """执行质检阶段。"""
    timer = Timer()
    job = ctx.job
    body = ctx.text('body')

    warnings: List[str] = []
    status = StageStatus.PASSED

    stat: Dict[str, Any] = ctx.call_tool('word_stat', {'text': body}) if body else {}
    fact: Dict[str, Any] = ctx.call_tool('fact_scan', {'text': body, 'mark': True}) if body else {}

    # 用标注后的文本替换正文，让 [待核实] 一路带到平台改写环节
    marked_body = fact.get('marked_text') or body

    if not stat or stat.get('error'):
        warnings.append(f'字数统计未完成：{stat.get("error", "无返回")}')
        status = StageStatus.DEGRADED
    else:
        chars = stat.get('中文字数', 0)
        if chars < job.target_length * LENGTH_TOLERANCE:
            warnings.append(
                f'正文 {chars} 字，低于目标的 {int(LENGTH_TOLERANCE * 100)}%（目标 {job.target_length} 字）'
            )
            status = StageStatus.DEGRADED
        if stat.get('超长句数（>50字）', 0) > 0:
            warnings.append(f'存在 {stat["超长句数（>50字）"]} 个超长句（>50 字），移动端阅读体验差')
            status = StageStatus.DEGRADED

    if fact.get('error'):
        warnings.append(f'事实扫描未完成：{fact["error"]}')
        status = StageStatus.DEGRADED

    if fact.get('可疑句数'):
        warnings.append(
            f'发现 {fact["可疑句数"]} 处含具体数字但未交代出处的表述，已标注 [待核实]'
        )

    return StageOutput(
        stage='quality',
        content=marked_body,
        checks={
            '中文字数': stat.get('中文字数', 0),
            '句数': stat.get('句数', 0),
            '平均句长': stat.get('平均句长', 0),
            '段落数': stat.get('段落数', 0),
            '口语度': stat.get('口语度（0-100）', 0),
            '可疑句数': fact.get('可疑句数', 0),
            '可疑占比': fact.get('可疑占比', 0.0),
        },
        status=status,
        elapsed_ms=timer.elapsed_ms,
        warnings=warnings,
        extra={'fact_report': fact},
    )
