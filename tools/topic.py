"""选题与平台规则工具。

- ``topic_hint``：根据选题关键词给出写作角度建议与推荐平台。
- ``platform_spec``：返回目标平台的硬性格式规则。

两者都只读本地 JSON，改动规则不需要改代码。

说明：选题建议基于人工整理的静态角度库，时效性弱于真实热点榜单。
这是有意的取舍——把外部依赖降到零，换取演示时的稳定性。
局限性已写入 README 的「已知限制」。
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any, Dict, List

from tools.paths import DATA_DIR
from tools.compliance import load_platform_specs


@lru_cache(maxsize=1)
def _load_topics() -> Dict[str, Any]:
    """读取选题角度库（带缓存）。"""
    path = DATA_DIR / 'topics.json'
    with open(path, encoding='utf-8') as fh:
        return json.load(fh)


def topic_hint_impl(topic: str, top_k: int = 5) -> Dict[str, Any]:
    """根据选题关键词匹配写作角度。

    匹配策略：对每个分类桶统计命中关键词数量，取命中最多的一桶；
    全部未命中时回退到通用角度，保证任何选题都有可用建议。

    Args:
        topic: 用户输入的选题。
        top_k: 最多返回几个角度。

    Returns:
        命中的分类、角度列表、推荐平台与匹配依据。
    """
    if not topic or not topic.strip():
        raise ValueError('topic 不能为空')

    topic = topic.strip()
    data = _load_topics()

    best_bucket = None
    best_hits: List[str] = []
    for bucket in data.get('buckets', []):
        hits = [kw for kw in bucket.get('keywords', []) if kw in topic]
        if hits and len(hits) > len(best_hits):
            best_bucket = bucket
            best_hits = hits

    if best_bucket:
        return {
            '选题': topic,
            '匹配分类': best_bucket['name'],
            '命中关键词': best_hits,
            '角度建议': best_bucket['angles'][:top_k],
            '推荐平台': best_bucket.get('platforms', []),
            '来源': '分类库命中',
        }

    return {
        '选题': topic,
        '匹配分类': '通用',
        '命中关键词': [],
        '角度建议': data.get('default_angles', [])[:top_k],
        '推荐平台': ['wechat', 'xiaohongshu'],
        '来源': '通用角度（未命中分类库）',
    }


def topic_hint(args: Dict[str, Any]) -> Dict[str, Any]:
    """根据选题给出可选的写作角度和推荐平台。

    在大纲生成之前调用，用于给模型提供具体的切入角度，
    避免每篇文章都写成「先讲定义再讲优点」的套路。
    参数：topic（字符串，必填）
    """
    topic = str(args.get('topic', ''))
    return topic_hint_impl(topic)


def platform_spec(args: Dict[str, Any]) -> Dict[str, Any]:
    """查询目标平台的格式硬规则（字数、段落数、标签数、是否允许 emoji）。

    在改写平台版本之前调用，把规则原文注入提示词，
    保证三个平台版本的结构差异来自数据而非硬编码。
    参数：platform（wechat / xiaohongshu / douyin，必填）
    """
    platform = str(args.get('platform', '')).strip().lower()
    specs = load_platform_specs()

    if not platform:
        return {
            '可用平台': {k: v['name'] for k, v in specs.items()},
            '提示': '传入 platform 参数以获取具体规则',
        }
    if platform not in specs:
        return {
            'error': f'未知平台 {platform}',
            '可用平台': list(specs.keys()),
        }
    return {'platform': platform, **specs[platform]}
