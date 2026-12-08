"""提示词模板加载与渲染。

模板放在 ``data/prompts/`` 下，用 ``{{变量名}}`` 占位。
把模板与代码分离，是为了让运营侧可以调文案而不动 Python 代码——
改一个词不用重新过测试，也不容易改出语法错误。
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, Dict

from tools.paths import PROMPT_DIR

_PLACEHOLDER = re.compile(r'\{\{\s*(\w+)\s*\}\}')


@lru_cache(maxsize=8)
def load_prompt(name: str) -> str:
    """读取模板文件（不含扩展名）。

    Args:
        name: 模板名，如 ``outline``。

    Returns:
        模板原文。

    Raises:
        FileNotFoundError: 模板不存在。
    """
    path = PROMPT_DIR / f'{name}.md'
    if not path.exists():
        raise FileNotFoundError(f'提示词模板不存在：{path}')
    return path.read_text(encoding='utf-8')


def render(template: str, **variables: Any) -> str:
    """把 ``{{key}}`` 替换成对应的值，缺失的变量替换为空字符串。"""
    def _sub(match: re.Match) -> str:
        key = match.group(1)
        value = variables.get(key, '')
        return str(value) if value is not None else ''

    return _PLACEHOLDER.sub(_sub, template)


def build(name: str, **variables: Any) -> str:
    """读取并渲染模板。"""
    return render(load_prompt(name), **variables)


def available() -> Dict[str, str]:
    """列出所有可用模板名与首行说明，供调试与文档使用。"""
    result: Dict[str, str] = {}
    for path in sorted(PROMPT_DIR.glob('*.md')):
        first_line = path.read_text(encoding='utf-8').splitlines()[0]
        result[path.stem] = first_line[:60]
    return result
