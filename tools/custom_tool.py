"""MS-Agent 工具桥接适配器。

作用：把项目现有的 :class:`tools.ToolRegistry`（业务工具的唯一真相）
翻译成 MS-Agent 能识别的 ``ToolBase`` 形式，使同一条工具实现同时服务
两种后端：

- ``ms_agent``    → 通过本适配器被 ``LLMAgent`` 装配
- ``openai_compat`` → 直接读 ``ToolRegistry`` 的 schema

设计要点
--------
1. **不在本文件重写业务逻辑**。所有工具的实现仍在 ``tools/`` 下的各模块里，
   本文件只做「签名翻译」和「调用转发」，避免两份实现漂移。
2. ``_get_tools_inner()`` 返回 ``{server_name: [Tool, ...]}``，其中 ``Tool``
   是 ms_agent 的 TypedDict，字段为 server_name / tool_name / description /
   parameters。
3. ``call_tool()`` 必须返回 **字符串**，因此统一走 ``ToolRegistry.call()``
   ——它本来就把结果 JSON 化成模型可读的文本，且异常也在内部转成
   ``{"error": ...}``，不会向上抛。

注册方式（见 ``agents/agent.yaml``）
-----------------------------------
    tools:
      plugins: [tools/custom_tool]
      custom_tool:
        mcp: false
        include: [echo, ...]

注意 ``mcp: false`` 必须显式写，否则 ms_agent 会把它当作 MCP 服务处理。
"""

from __future__ import annotations

from typing import Any, Dict, List

from ms_agent.llm.utils import Tool
from ms_agent.tools.base import ToolBase

try:  # 作为包内模块被导入（正常情况）
    from tools import build_default_registry
except ImportError:  # pragma: no cover - 兼容以脚本方式加载
    from . import build_default_registry

#: 本适配器暴露给模型的 server 名，调用时按此名路由
SERVER_NAME = 'content_factory'


class ContentFactoryTools(ToolBase):
    """把 ToolRegistry 中的全部工具暴露给 MS-Agent。"""

    def __init__(self, config) -> None:
        super().__init__(config)
        # 读取配置里的 include / exclude（二者不可同时设置）
        tool_config = getattr(getattr(config, 'tools', None), 'custom_tool', None)
        self.exclude_func(tool_config)
        self.registry = build_default_registry()

    async def connect(self) -> None:
        """本地工具无需建立连接，保持空实现以符合接口约定。"""
        return None

    async def _get_tools_inner(self) -> Dict[str, List[Any]]:
        """把 registry 里的每个工具翻译成 ms_agent 的 Tool 声明。"""
        return {
            SERVER_NAME: [
                Tool(
                    tool_name=tool.name,
                    server_name=SERVER_NAME,
                    description=tool.description,
                    parameters=tool.parameters,
                )
                for tool in self.registry.all()
            ]
        }

    async def call_tool(self, server_name: str, *, tool_name: str,
                        tool_args: dict) -> str:
        """转发到 ToolRegistry；返回字符串（模型可读的 JSON 文本）。"""
        if server_name != SERVER_NAME:
            raise ValueError(
                f'未知的 server_name: {server_name!r}，只接受 {SERVER_NAME!r}'
            )
        return self.registry.call(tool_name, tool_args or {})
