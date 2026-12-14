"""标题生成与打分阶段。

先用模型生成候选标题，再交给本地 ``title_score`` 工具按规则打分排序。

这样做的意义：标题好不好不该由模型自己说「这个标题更吸引人」，
而是由可解释的规则给出分数和扣分项。答辩时可以现场指着 breakdown 说明
每个标题为什么得分高——这是可验证的判断，不是模型的自我评价。
"""

from __future__ import annotations

import re

from typing import Any, Dict, List

from agents import prompts
from agents.types import PipelineContext, StageOutput, StageStatus, Timer

#: 交给模型做摘要的正文字数上限
DIGEST_CHARS = 400
#: 期望拿到的候选标题数
EXPECTED_TITLES = 5


#: 只去掉「序号 + 分隔符」这样的前缀，不能用 lstrip 字符集
#: —— ``lstrip('0123456789.、')`` 会把标题开头的数字一起吃掉，
#: 实测中「500元、1000元三档怎么选」被截成了「元、1000元三档怎么选」
_INDEX_PREFIX = re.compile(r'^\s*(?:\d+\s*[.、)．]\s*|[-*•]\s*)')


def _extract_titles(text: str) -> List[str]:
    """从模型回复中提取候选标题（去掉编号前缀、引号、空行）。"""
    titles: List[str] = []
    for line in (text or '').splitlines():
        cleaned = _INDEX_PREFIX.sub('', line).strip()
        cleaned = cleaned.strip('*"“”「」').strip()
        if 4 <= len(cleaned) <= 60:
            titles.append(cleaned)
    return titles[:EXPECTED_TITLES + 1]


def run(ctx: PipelineContext) -> StageOutput:
    """执行标题阶段。"""
    timer = Timer()
    job = ctx.job
    body = ctx.text('quality') or ctx.text('body')

    digest = body[:DIGEST_CHARS].replace('\n', ' ')
    prompt = prompts.build(
        'title',
        topic=job.topic,
        style_guide=job.style_guide,
        digest=digest,
    )
    raw = ctx.agent.chat(prompt)

    titles = _extract_titles(raw)
    warnings: List[str] = []
    status = StageStatus.PASSED

    if len(titles) < 2:
        status = StageStatus.DEGRADED
        warnings.append(f'仅解析出 {len(titles)} 个候选标题，无法排序')

    ranking: List[Dict[str, Any]] = []
    if titles:
        result = ctx.call_tool(
            'title_score',
            {'titles': titles, 'platform': job.platforms[0]},
        )
        if result.get('error'):
            warnings.append(f'标题打分失败：{result["error"]}')
            status = StageStatus.DEGRADED
        else:
            ranking = result.get('ranking', [])

    return StageOutput(
        stage='title',
        content=raw.strip(),
        checks={
            '候选数': len(titles),
            '最高分': ranking[0]['score'] if ranking else 0,
            '推荐标题': ranking[0]['title'] if ranking else '',
        },
        status=status,
        elapsed_ms=timer.elapsed_ms,
        warnings=warnings,
        extra={'candidates': titles, 'ranking': ranking},
    )
