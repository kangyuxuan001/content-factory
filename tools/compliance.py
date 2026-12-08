"""合规类工具：敏感词扫描。

实现说明
--------
使用 **Aho-Corasick 自动机**做多模式匹配，而非逐词 ``in`` 判断：

- 逐词判断的复杂度是 O(词数 × 文本长度)，词表上千条时会明显变慢；
- AC 自动机先建一次状态机，匹配阶段只与文本长度线性相关，
  与词表规模基本无关，适合「词表会持续扩充」的合规场景。

词表格式（``data/sensitive_words.txt``）::

    原词|建议替换|类别
    # 以 # 开头的行为注释，空行忽略

同一位置若命中多个词（如「最」与「最好」），只保留最长的那一个，
避免同一处重复报警。
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any, Dict, List, Tuple

from tools.paths import DATA_DIR


class _Node:
    """AC 自动机节点。"""

    __slots__ = ('children', 'fail', 'output')

    def __init__(self) -> None:
        self.children: Dict[str, '_Node'] = {}
        self.fail: '_Node | None' = None
        self.output: List[str] = []


class AhoCorasick:
    """多模式字符串匹配自动机。"""

    def __init__(self, words: List[str]) -> None:
        self.root = _Node()
        for word in words:
            if word:
                self._insert(word)
        self._build_fail()

    def _insert(self, word: str) -> None:
        node = self.root
        for ch in word:
            node = node.children.setdefault(ch, _Node())
        if word not in node.output:
            node.output.append(word)

    def _build_fail(self) -> None:
        """BFS 构建失败指针。"""
        queue: List[_Node] = []
        for child in self.root.children.values():
            child.fail = self.root
            queue.append(child)

        while queue:
            current = queue.pop(0)
            for ch, nxt in current.children.items():
                fail = current.fail
                while fail is not None and ch not in fail.children:
                    fail = fail.fail
                nxt.fail = fail.children[ch] if fail and ch in fail.children else self.root
                # 合并失败节点的输出，保证一次走到位能拿到所有模式
                nxt.output.extend(nxt.fail.output)
                queue.append(nxt)

    def find(self, text: str) -> List[Tuple[int, int, str]]:
        """返回所有命中的 ``(start, end, word)``，同一位置取最长匹配。"""
        matches: List[Tuple[int, int, str]] = []
        node = self.root
        for i, ch in enumerate(text):
            while node is not self.root and ch not in node.children:
                node = node.fail
            node = node.children.get(ch, self.root)
            if node.output:
                longest = max(node.output, key=len)
                start = i - len(longest) + 1
                matches.append((start, i + 1, longest))
        return matches


@lru_cache(maxsize=1)
def _load_wordlist() -> Tuple[Tuple[str, str, str], ...]:
    """读取敏感词表，返回 (原词, 建议, 类别) 元组。"""
    path = DATA_DIR / 'sensitive_words.txt'
    entries: List[Tuple[str, str, str]] = []
    with open(path, encoding='utf-8') as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith('#'):
                continue
            parts = [p.strip() for p in line.split('|')]
            word = parts[0]
            suggestion = parts[1] if len(parts) > 1 else ''
            category = parts[2] if len(parts) > 2 else 'other'
            if word:
                entries.append((word, suggestion, category))
    return tuple(entries)


@lru_cache(maxsize=1)
def _get_matcher() -> Tuple[AhoCorasick, Dict[str, Tuple[str, str]]]:
    """构建一次自动机并复用。"""
    entries = _load_wordlist()
    index = {w: (s, c) for w, s, c in entries}
    return AhoCorasick([w for w, _, _ in entries]), index


@lru_cache(maxsize=1)
def _load_category_names() -> Dict[str, str]:
    """类别代号到中文名的映射（与词表注释保持一致）。"""
    return {
        'extreme': '广告法极限词',
        'promise': '绝对化承诺',
        'medical': '医疗夸大',
        'finance': '金融违规',
        'induce': '诱导引流',
        'platform': '平台禁用表述',
        'other': '其他',
    }


def compliance_scan_impl(text: str, context_chars: int = 12) -> Dict[str, Any]:
    """扫描文本中的敏感词，返回命中位置与替换建议。

    Args:
        text: 待扫描正文。
        context_chars: 命中词前后各保留多少字作为上下文。

    Returns:
        命中列表、总数与按类别的分布统计。
    """
    if not text or not text.strip():
        raise ValueError('text 不能为空')

    matcher, index = _get_matcher()
    category_names = _load_category_names()

    raw_hits: List[Dict[str, Any]] = []
    for start, end, word in matcher.find(text):
        suggestion, category = index.get(word, ('', 'other'))
        left = max(0, start - context_chars)
        right = min(len(text), end + context_chars)
        raw_hits.append({
            'word': word,
            'start': start,
            'end': end,
            'suggestion': suggestion,
            'category': category,
            'category_name': category_names.get(category, category),
            'context': text[left:right].replace('\n', ' '),
        })

    # 去掉被更长命中区间完全包含的短命中。
    # 例如「稳赚不赔」命中时，「稳赚」也必然命中，同一处报两次会让报告变噪。
    hits: List[Dict[str, Any]] = []
    for hit in raw_hits:
        span = hit['end'] - hit['start']
        covered = any(
            other is not hit
            and other['start'] <= hit['start']
            and other['end'] >= hit['end']
            and (other['end'] - other['start']) > span
            for other in raw_hits
        )
        if not covered:
            hits.append(hit)

    by_category: Dict[str, int] = {}
    for hit in hits:
        by_category[hit['category_name']] = by_category.get(hit['category_name'], 0) + 1

    return {
        '命中数': len(hits),
        '按类别统计': by_category,
        '命中': hits,
    }


def compliance_scan(args: Dict[str, Any]) -> Dict[str, Any]:
    """扫描文案中的敏感词与违规表述，返回位置、类别和替换建议。

    当文案生成完成、需要在发布前做合规自查时调用。
    参数：text（字符串，必填）
    """
    text = str(args.get('text', ''))
    return compliance_scan_impl(text)


def load_platform_specs() -> Dict[str, Any]:
    """读取平台规则表（供 platform_spec 工具使用）。"""
    path = DATA_DIR / 'platform_specs.json'
    with open(path, encoding='utf-8') as fh:
        data = json.load(fh)
    return {k: v for k, v in data.items() if not k.startswith('_')}
