"""工具层共享路径。

所有业务数据都放在项目根的 ``data/`` 下，工具只读不写。
把路径集中在这里，避免每个模块各写一份相对路径推算。
"""

from __future__ import annotations

from pathlib import Path

#: 项目根目录（tools/ 的上一级）
PROJECT_ROOT = Path(__file__).resolve().parent.parent

#: 业务数据目录
DATA_DIR = PROJECT_ROOT / 'data'

#: prompt 模板目录
PROMPT_DIR = DATA_DIR / 'prompts'
