"""冒烟测试：验证智能体后端能连通，并真实调用一个工具。

用法：

    python scripts/smoke_test.py            # 默认测 ms_agent 后端
    python scripts/smoke_test.py openai_compat

判定标准：模型能看懂问题、调用 calculator 工具、最终回答包含 96。

这个脚本会消耗极少量 token（单轮问答，约 1k prompt tokens）。
不加 API Key 时会在构造阶段给出明确报错，不会静默失败。
"""

from __future__ import annotations

import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from agents.core import AgentError, build_agent, load_dotenv  # noqa: E402
from tools import build_default_registry  # noqa: E402

load_dotenv()  # 先把 .env 注入环境变量，再做 Key 检查

QUESTION = "用 calculator 工具计算 (128*3)/4，只回答结果数字，不要解释。"
EXPECTED = "96"


def main() -> int:
    backend = sys.argv[1] if len(sys.argv) > 1 else "ms_agent"

    print(f"项目根目录: {ROOT}")
    print(f"后端      : {backend}")
    print(f"模型      : {os.getenv('MODEL_NAME', 'qwen-plus')}")

    if not os.getenv("DASHSCOPE_API_KEY"):
        print("\n[FAIL] 未检测到 DASHSCOPE_API_KEY，请先填写 .env")
        return 1

    try:
        agent = build_agent(backend=backend, registry=build_default_registry())
        print(f"可用工具  : {agent.available_tools()}")
    except AgentError as exc:
        print(f"\n[FAIL] 构造智能体失败：{exc}")
        return 1

    print(f"\n提问: {QUESTION}")
    try:
        answer = agent.ask_with_tools(QUESTION)
    except AgentError as exc:
        print(f"\n[FAIL] 调用失败：{exc}")
        return 1

    print(f"回答: {answer}")

    if EXPECTED not in answer:
        print(f"\n[FAIL] 回答中未包含预期结果 {EXPECTED}，工具调用可能未生效")
        return 1

    print("\n[OK] 冒烟测试通过：模型成功调用本地工具并返回正确结果")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
