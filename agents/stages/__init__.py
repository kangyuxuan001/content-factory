"""流水线的六个阶段。

顺序是固定的（见 :data:`STAGES`），每个阶段是一个
``run(ctx: PipelineContext) -> StageOutput`` 函数。

其中 **quality（质检）与 compliance（合规）不调用模型**，只跑本地工具。
这两个阶段合起来构成了演示的兜底路径：模型接口不可用时，
已经生成的内容仍能被完整地检查与报告。
"""

from __future__ import annotations

from agents.stages import adapt, body, compliance, outline, quality, title
from agents.types import StageFunc

#: (阶段名, 执行函数, 重试预算)
#: 重试预算指「校验不通过时最多再跑几次」。
#: 纯工具阶段预算为 0——工具重跑结果一样，重试没有意义。
STAGES: list[tuple[str, StageFunc, int]] = [
    ('outline', outline.run, 2),
    ('body', body.run, 1),
    ('quality', quality.run, 0),
    ('title', title.run, 1),
    ('adapt', adapt.run, 1),
    ('compliance', compliance.run, 0),
]

#: 阶段中文名，供前端展示
STAGE_LABELS: dict[str, str] = {
    'outline': '生成大纲',
    'body': '扩写正文',
    'quality': '结构质检与事实扫描',
    'title': '标题生成与打分',
    'adapt': '三平台改写',
    'compliance': '合规自查',
}

__all__ = ['STAGES', 'STAGE_LABELS']
