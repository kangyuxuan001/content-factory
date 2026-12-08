"""合规自查阶段（纯工具，不调用模型）。

对正文与每个平台版本跑一遍敏感词扫描，汇总成一份可展示的报告。

命中不阻断发布流程——这里的设计立场是：工具负责**发现**，
人负责**判断**。命中的词给出替换建议，由编辑决定是改词还是保留
（有些词在特定语境下是合理的，比如引用别人的说法）。
"""

from __future__ import annotations

from typing import Any, Dict, List

from agents.types import PLATFORM_NAMES, PipelineContext, StageOutput, StageStatus, Timer


def _scan(ctx: PipelineContext, text: str) -> Dict[str, Any]:
    """扫描一段文本，返回报告字典。"""
    if not text or not text.strip():
        return {'命中数': 0, '按类别统计': {}, '命中': []}
    result = ctx.call_tool('compliance_scan', {'text': text})
    if not isinstance(result, dict) or result.get('error'):
        return {
            '命中数': 0,
            '按类别统计': {},
            '命中': [],
            'error': result.get('error') if isinstance(result, dict) else '工具返回异常',
        }
    return result


def run(ctx: PipelineContext) -> StageOutput:
    """执行合规阶段。"""
    timer = Timer()
    job = ctx.job

    report: Dict[str, Any] = {}
    warnings: List[str] = []
    status = StageStatus.PASSED
    total_hits = 0
    by_category: Dict[str, int] = {}

    # 正文（含 [待核实] 标注）也扫一遍
    body = ctx.text('quality') or ctx.text('body')
    report['body'] = _scan(ctx, body)

    adapt_output = ctx.outputs.get('adapt')
    versions = adapt_output.extra.get('versions', {}) if adapt_output else {}
    for platform, text in versions.items():
        key = PLATFORM_NAMES.get(platform, platform)
        report[platform] = _scan(ctx, text)

    for key, result in report.items():
        if not isinstance(result, dict):
            continue
        if result.get('error'):
            warnings.append(f'{key} 合规检查未完成：{result["error"]}')
            status = StageStatus.DEGRADED
            continue
        count = int(result.get('命中数', 0))
        total_hits += count
        for category, num in (result.get('按类别统计') or {}).items():
            by_category[category] = by_category.get(category, 0) + num

    if total_hits:
        warnings.append(f'共发现 {total_hits} 处敏感词或违规表述，已标注替换建议')

    # 汇总一份跨版本的去重清单，方便前端直接展示
    merged: Dict[str, Dict[str, Any]] = {}
    for key, result in report.items():
        for hit in (result.get('命中') or []) if isinstance(result, dict) else []:
            word = hit.get('word')
            if word and word not in merged:
                merged[word] = {
                    'word': word,
                    'suggestion': hit.get('suggestion', ''),
                    'category_name': hit.get('category_name', ''),
                    'found_in': [key],
                }
            elif word:
                # 同一个词在一个版本里可能命中多次，found_in 只记「出现在哪些版本」，
                # 重复追加会得到 ['body','body','body'] 这种噪声。
                if key not in merged[word]['found_in']:
                    merged[word]['found_in'].append(key)

    return StageOutput(
        stage='compliance',
        content='',
        checks={
            '总命中数': total_hits,
            '按类别统计': by_category,
            '涉及版本数': len(report),
        },
        status=status,
        elapsed_ms=timer.elapsed_ms,
        warnings=warnings,
        extra={
            'report': report,
            'merged_hits': list(merged.values()),
        },
    )
