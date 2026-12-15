"""平台改写阶段。

同一份正文，按每个目标平台的硬规则改写成对应版本。

关键在于**规则来自数据而不是代码**：``data/platform_specs.json`` 里描述
每个平台的字数区间、段落数、标签数、是否允许 emoji，这里把它原文注入提示词。
新增一个平台 → 在 JSON 里加一条记录 → 不改代码就能产出新版本。
这也是「平台差异是数据，不是三套 prompt」这条设计决策的落地。

三个平台的改写互不依赖：支持并发的智能体会并行发出（见 ``agents/parallel.py``），
把串行的 3 次改写压成 1 轮。结果仍按 ``job.platforms`` 的顺序组装。
"""

from __future__ import annotations

from typing import Any, Dict, List

from agents import parallel, prompts
from agents.core import AgentError
from agents.types import PLATFORM_NAMES, PipelineContext, StageOutput, StageStatus, Timer


def _rules_text(spec: Dict[str, Any]) -> str:
    """把平台规则拼成给模型看的多行文本。"""
    return '\n'.join([
        f'- 字数区间：{spec.get("min_len")}-{spec.get("max_len")} 字（硬性）',
        f'- 段落数：{spec.get("min_paragraphs")}-{spec.get("max_paragraphs")} 段',
        f'- 单句长度：不超过 {spec.get("sentence_max", 40)} 字',
        f'- 结构要求：{spec.get("structure", "")}',
        f'- 风格要求：{spec.get("style", "")}',
    ])


def _rewrite_one(ctx: PipelineContext, job, platform: str, body: str) -> Dict[str, Any]:
    """改写单个平台，返回结构化结果。

    ``text`` 为 ``None`` 表示该平台没有产出（规则读取失败）；
    为 ``''`` 表示调用了模型但失败（保留空版本条目，与原串行逻辑一致）。
    """
    result: Dict[str, Any] = {
        'platform': platform,
        'name': PLATFORM_NAMES.get(platform, platform),
        'text': None,
        'checks': None,
        'warnings': [],
        'degraded': False,
    }

    spec = ctx.call_tool('platform_spec', {'platform': platform})
    if spec.get('error'):
        result['warnings'].append(f'{platform} 规则读取失败：{spec["error"]}')
        return result

    name = spec.get('name') or PLATFORM_NAMES.get(platform, platform)
    result['name'] = name
    emoji_rule = (
        '- 可以使用少量 emoji 做视觉分隔，每段不超过 1 个'
        if spec.get('allow_emoji')
        else '- 不要使用任何 emoji'
    )
    tag_count = int(spec.get('tag_count') or 0)
    tag_rule = (
        f'- 结尾另起一行，加 {tag_count} 个话题标签，格式为 #标签，标签之间用空格分隔'
        if tag_count
        else '- 不要添加话题标签'
    )
    # 标题符号规则必须按平台注入，不能在模板里写死。
    # 否则一次改写里会同时出现其它平台的名字，模型会被无关信息干扰
    # （实测中曾导致三个平台的输出版本串味，长度与结构完全一致）。
    heading_rule = (
        '- 可以用三级小标题（###）分层，不要使用一级和二级标题'
        if spec.get('tag_count') == 0 and spec.get('min_len', 0) >= 800
        else '- 不要使用任何标题符号（#），段落之间用空行分隔'
    )

    prompt = prompts.build(
        'adapt',
        platform_name=name,
        style_guide=job.style_guide,
        rules=_rules_text(spec),
        body=body,
        min_len=spec.get('min_len', 300),
        max_len=spec.get('max_len', 2000),
        sentence_max=spec.get('sentence_max', 40),
        emoji_rule=emoji_rule,
        tag_rule=tag_rule,
        heading_rule=heading_rule,
    )

    try:
        text = ctx.agent.chat(prompt).strip()
    except AgentError:
        # 环境问题（没装依赖 / Key 无效）不该变成「这个平台版本是空的」，
        # 否则界面上只会看到 0 字和「区间 -」，看不出真正原因。
        raise
    except Exception as exc:  # noqa: BLE001 - 单平台失败不影响其他平台
        result['warnings'].append(f'{name}版改写失败：{exc}')
        result['text'] = ''
        return result

    result['text'] = text

    # 用工具核对是否真的落在字数区间内（模型经常超长）
    stat = ctx.call_tool('word_stat', {'text': text}) if text else {}
    chars = stat.get('中文字数', 0) if isinstance(stat, dict) else 0
    # 用平台代号（wechat / xiaohongshu / douyin）做键，不要用显示名：
    # 显示名会带「口播」这类后缀，前端按 PLATFORM_NAMES 查就查不到，
    # 表现为字数显示 0、区间显示「-」。
    checks = {
        '中文字数': chars,
        '区间': f'{spec.get("min_len")}-{spec.get("max_len")}',
        '达标': spec.get('min_len', 0) <= chars <= spec.get('max_len', 10 ** 6),
    }
    result['checks'] = checks
    if chars and not checks['达标']:
        result['warnings'].append(
            f'{name}版 {chars} 字，超出区间 {spec.get("min_len")}-{spec.get("max_len")}'
        )
        result['degraded'] = True
    return result


def run(ctx: PipelineContext) -> StageOutput:
    """执行平台改写阶段。"""
    timer = Timer()
    job = ctx.job
    body = ctx.text('quality') or ctx.text('body')

    if not body.strip():
        return StageOutput(
            stage='adapt',
            content='',
            status=StageStatus.FAILED,
            elapsed_ms=timer.elapsed_ms,
            warnings=['正文为空，无法改写'],
        )

    results = parallel.map_ordered(
        ctx.agent,
        list(job.platforms),
        lambda platform: _rewrite_one(ctx, job, platform, body),
    )

    versions: Dict[str, str] = {}
    checks: Dict[str, Any] = {}
    warnings: List[str] = []
    status = StageStatus.PASSED

    for res in results:
        platform = res['platform']
        warnings.extend(res['warnings'])
        if res['text'] is not None:
            versions[platform] = res['text']
        if res['checks'] is not None:
            checks[platform] = res['checks']
        if res['degraded']:
            status = StageStatus.DEGRADED

    if warnings and status == StageStatus.PASSED:
        status = StageStatus.DEGRADED

    return StageOutput(
        stage='adapt',
        content='\n\n'.join(
            f'===== {PLATFORM_NAMES.get(k, k)} =====\n{v}' for k, v in versions.items() if v
        ),
        checks=checks,
        status=status,
        elapsed_ms=timer.elapsed_ms,
        warnings=warnings[:6],
        extra={'versions': versions},
    )
