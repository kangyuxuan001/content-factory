"""写作类工具：字数句式统计、标题打分、事实扫描。

三个工具都只依赖标准库与 ``data/`` 下的静态规则文件，
不联网、不消耗 token，因此可以脱离模型单独测试与演示。

对外暴露的 ``*_tool`` 函数遵循框架约定：第一个参数是 ``args: dict``，
异常不外抛（由 ToolRegistry 统一转成 ``{"error": ...}``）。
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Any, Dict, List

from tools.paths import DATA_DIR

# ---------------------------------------------------------------------------
# 内部实现（纯函数，便于单元测试直接调用）
# ---------------------------------------------------------------------------

#: 判断句末的标点
_SENTENCE_END = '。！？；!?;'
#: 口语化特征词，用于估算文本的口语程度
_COLLOQUIAL_WORDS = (
    '其实', '就是', '真的', '特别', '挺', '咱们', '你', '我', '吧', '呢',
    '啊', '哈', '嘛', '说白了', '反正', '基本上',
)


def _split_sentences(text: str) -> List[str]:
    """按中文标点切句，保留非空句。"""
    if not text:
        return []
    parts = re.split(f'([{_SENTENCE_END}])', text)
    sentences: List[str] = []
    buffer = ''
    for part in parts:
        buffer += part
        if part and part in _SENTENCE_END:
            if buffer.strip():
                sentences.append(buffer.strip())
            buffer = ''
    if buffer.strip():
        sentences.append(buffer.strip())
    return sentences


def word_stat_impl(text: str) -> Dict[str, Any]:
    """统计文本的字数、句式与口语度。

    Args:
        text: 待统计的正文。

    Returns:
        含字符数、句数、平均句长、最长句、段落数、口语度等指标。
    """
    if not text or not text.strip():
        raise ValueError('text 不能为空')

    text = text.strip()
    chinese = sum(1 for ch in text if '\u4e00' <= ch <= '\u9fff')
    sentences = _split_sentences(text)
    sentence_lengths = [len(s) for s in sentences] or [0]
    paragraphs = [p for p in re.split(r'\n\s*\n', text) if p.strip()]

    collo_hits = sum(text.count(w) for w in _COLLOQUIAL_WORDS)
    # 口语度：短句占比与口语词密度的加权，归一到 0-100
    short_ratio = sum(1 for n in sentence_lengths if n <= 20) / max(1, len(sentence_lengths))
    density = min(1.0, collo_hits / max(1, len(text) / 100))
    colloquial = round((short_ratio * 0.6 + density * 0.4) * 100, 1)

    too_long = [s for s in sentences if len(s) > 50]

    return {
        '字符数（含空格）': len(text),
        '字符数（不含空格）': len(text.replace(' ', '')),
        '中文字数': chinese,
        '句数': len(sentences),
        '平均句长': round(sum(sentence_lengths) / len(sentence_lengths), 1),
        '最长句长': max(sentence_lengths),
        '超长句数（>50字）': len(too_long),
        '段落数': len(paragraphs),
        '口语度（0-100）': colloquial,
    }


@lru_cache(maxsize=1)
def _load_title_rules() -> Dict[str, Any]:
    """读取标题打分规则（带缓存，文件只在首次读取）。"""
    path = DATA_DIR / 'title_rules.json'
    with open(path, encoding='utf-8') as fh:
        return json.load(fh)


def title_score_impl(titles: List[str], platform: str = 'wechat') -> List[Dict[str, Any]]:
    """给一组候选标题打分并排序。

    评分口径全部来自 ``data/title_rules.json``，改权重不需要动代码。

    Args:
        titles: 候选标题列表。
        platform: 目标平台，用于取标题长度上限。

    Returns:
        按得分降序的列表，每项含标题、总分、各分项与改进建议。
    """
    rules = _load_title_rules()
    weights = rules['weights']
    length_cfg = rules['length']
    limits = rules.get('platform_title_limit', {})
    platform_max = limits.get(platform, length_cfg['hard_max'])

    results: List[Dict[str, Any]] = []
    for raw in titles:
        title = (raw or '').strip()
        if not title:
            continue

        breakdown: Dict[str, int] = {}
        problems: List[str] = []
        suggestions: List[str] = []
        n = len(title)

        # 长度
        if length_cfg['ideal_min'] <= n <= length_cfg['ideal_max']:
            breakdown['长度合适'] = weights['length_ok']
        elif length_cfg['ideal_min'] - 5 <= n <= length_cfg['ideal_max'] + 5:
            breakdown['长度接近合适'] = weights['length_near']
            suggestions.append('标题长度接近区间边界，可再收一收')
        else:
            breakdown['长度不合适'] = 0
            problems.append(f'长度 {n} 字，理想区间 {length_cfg["ideal_min"]}-{length_cfg["ideal_max"]}')
            suggestions.append(f'压缩到 {length_cfg["ideal_min"]}-{length_cfg["ideal_max"]} 字之间')

        if n > platform_max:
            breakdown['超出平台上限'] = weights['too_long_penalty']
            problems.append(f'超过 {platform} 的标题上限 {platform_max} 字')

        # 数字
        if re.search(r'\d', title):
            breakdown['含数字'] = weights['has_number']
        else:
            suggestions.append('加入具体数字（预算、数量、时长）更容易被点开')

        # 疑问
        if any(w in title for w in rules['question_words']):
            breakdown['含疑问'] = weights['has_question']

        # 利益点
        benefit = [w for w in rules['benefit_words'] if w in title]
        if benefit:
            breakdown['含利益点'] = weights['has_benefit']

        # 情绪
        emotion = [w for w in rules['emotion_words'] if w in title]
        if emotion:
            breakdown['含情绪词'] = weights['has_emotion']

        # 具体性
        if any(w in title for w in rules['specific_words']):
            breakdown['含具体限定'] = weights['has_specific']

        # 标题党
        clickbait = [w for w in rules['clickbait_words'] if w in title]
        if clickbait:
            breakdown['标题党扣分'] = weights['clickbait_penalty']
            problems.append('含标题党词：' + '、'.join(clickbait))
            suggestions.append('删掉夸张词，换成具体结果描述')

        results.append({
            'title': title,
            'length': n,
            'score': sum(breakdown.values()),
            'breakdown': breakdown,
            'problems': problems,
            'suggestions': suggestions[:3],
        })

    results.sort(key=lambda x: x['score'], reverse=True)
    for rank, item in enumerate(results, 1):
        item['rank'] = rank
    return results


#: 出现这些词，认为该句已交代来源
_SOURCE_MARKERS = (
    '据', '来源', '数据显示', '研究', '报告', '统计', '调查', '官方',
    '引用', '以上数据', '[待核实]', '（待核实）', '(待核实)',
)

#: 需要核查的事实性表述
_FACT_PATTERNS = (
    ('百分比', re.compile(r'\d+(?:\.\d+)?\s*[%％]')),
    ('金额', re.compile(r'[¥$￥]?\s*\d+(?:\.\d+)?\s*(?:元|块|万元|美元|万)')),
    ('数量带单位', re.compile(r'\d+(?:\.\d+)?\s*(?:倍|次|年|个月|天|小时|分钟|人|款|种|项|台|个)')),
    # 中文数字只查「时间跨度」与「倍数」这类真正的量化断言。
    # 「三个参数」「第一台」属于修辞而非数据，纳入会造成大量误报，
    # 与「宁可多标」的取舍相比，噪声过高的报告反而没人看。
    ('中文时间/倍数', re.compile(
        r'[一二三四五六七八九十百千万两半]+\s*(?:倍|年|个月|天|小时|分钟)'
    )),
    ('引号引用', re.compile(r'[“"「『][^”"」』]{6,}[”"」』]')),
    ('确切年份', re.compile(r'(?:19|20)\d{2}\s*年')),
)


def fact_scan_impl(text: str, mark: bool = False) -> Dict[str, Any]:
    """扫描文本中缺少出处的事实性表述。

    只看「带具体数字或引号引用」的句子，判断该句是否交代了来源。
    这是启发式规则，必然存在误报（如年份、成语中的数字），
    设计上宁可多标也不漏标——交由人工判断，而不是自动删除。

    Args:
        text: 待扫描正文。
        mark: 为 True 时在疑似句子末尾追加 ``[待核实]``，返回标注后文本。

    Returns:
        命中列表、总句数与可疑占比；``mark=True`` 时额外返回 ``marked_text``。
    """
    if not text or not text.strip():
        raise ValueError('text 不能为空')

    sentences = _split_sentences(text)
    hits: List[Dict[str, Any]] = []

    for idx, sentence in enumerate(sentences):
        matched_types: List[str] = []
        samples: List[str] = []
        for label, pattern in _FACT_PATTERNS:
            for m in pattern.finditer(sentence):
                matched_types.append(label)
                samples.append(m.group(0).strip())
        if not matched_types:
            continue

        has_source = any(marker in sentence for marker in _SOURCE_MARKERS)
        if has_source:
            continue

        hits.append({
            'sentence_index': idx,
            'sentence': sentence,
            'types': sorted(set(matched_types)),
            'samples': samples[:3],
        })

    result: Dict[str, Any] = {
        '总句数': len(sentences),
        '可疑句数': len(hits),
        '可疑占比': round(len(hits) / max(1, len(sentences)) * 100, 1),
        '命中': hits,
    }

    if mark and hits:
        # 在**原文**上按字符位置插入标记，而不是重新拼接句子。
        # 重新拼接会丢掉原文的换行与空行，段落结构被压成一整段，
        # 后续平台改写会因此失去分段信息。
        positions: List[int] = []
        cursor = 0
        for hit in hits:  # hits 按句子顺序，用游标顺序查找避免重复句错位
            idx = text.find(hit['sentence'], cursor)
            if idx >= 0:
                end = idx + len(hit['sentence'])
                positions.append(end)
                cursor = end
        marked = text
        for pos in sorted(set(positions), reverse=True):
            marked = marked[:pos] + '[待核实]' + marked[pos:]
        result['marked_text'] = marked

    return result


# ---------------------------------------------------------------------------
# 对外工具入口（统一 args: dict 约定）
# ---------------------------------------------------------------------------


def word_stat(args: Dict[str, Any]) -> Dict[str, Any]:
    """统计一段文本的字数、句数、段落数与口语度。

    当需要判断文案是否达到平台字数要求、或句子是否过长时调用。
    参数：text（字符串，必填）
    """
    text = str(args.get('text', ''))
    return word_stat_impl(text)


def title_score(args: Dict[str, Any]) -> Dict[str, Any]:
    """给候选标题打分排序，用于在多个标题中挑选最优。

    当已经生成了若干标题、需要按规则挑出更好的那个时调用。
    参数：titles（字符串列表，必填）、platform（wechat / xiaohongshu / douyin）
    """
    titles = args.get('titles') or []
    if isinstance(titles, str):
        titles = [t for t in re.split(r'[\n,，;；]', titles) if t.strip()]
    if not titles:
        raise ValueError('titles 不能为空，需传入标题列表')
    platform = str(args.get('platform', 'wechat'))
    return {
        'platform': platform,
        'ranking': title_score_impl([str(t) for t in titles], platform),
    }


def fact_scan(args: Dict[str, Any]) -> Dict[str, Any]:
    """扫描正文中缺少出处的事实性表述（数字、金额、引号引用）。

    当需要检查文案是否存在编造数据、或生成完成后做事实自查时调用。
    参数：text（字符串，必填）、mark（布尔，是否在疑似句追加 [待核实]）
    """
    text = str(args.get('text', ''))
    return fact_scan_impl(text, mark=bool(args.get('mark', False)))
