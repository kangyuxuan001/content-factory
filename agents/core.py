"""项目骨架 · 智能体核心

本模块提供一个**双实现**的智能体，骨架开箱即可运行：

- ``OpenAICompatAgent``：用 ``openai`` SDK 走 DashScope OpenAI 兼容端点，
  自己管理 function calling 循环。**无需任何 Agent 框架**，依赖最少，
  对应课程第 07-08 讲的内容，最容易跑通。
- ``MsAgentAgent``：用 ``ms_agent.LLMAgent``（ModelScope-Agent / MS-Agent）。
  对应课程第 07 讲 Ch3 的框架部分。

两条路实现同一个 :class:`BaseAgent` 接口，**上层业务代码不用改**。
换实现只需要改 ``backend`` 一行。

首次使用请先复制 ``.env.example`` 为 ``.env`` 并填入 API Key。
"""

from __future__ import annotations

import json
import os
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

# tools 是项目根目录下的顶层包；兼容「作为包导入」与「直接运行项目根目录」两种情况
try:
    from tools import ToolRegistry, build_default_registry
except ImportError:  # pragma: no cover - 仅在非常规导入路径下触发
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from tools import ToolRegistry, build_default_registry

DEFAULT_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"


def load_dotenv() -> None:
    """极简 .env 加载（避免强依赖 python-dotenv）。"""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            os.environ.setdefault(key, value)


@dataclass
class AgentConfig:
    """智能体配置。全部来自环境变量，不硬编码密钥。"""

    model: str = field(default_factory=lambda: os.getenv("MODEL_NAME", "qwen-max"))
    api_key: str = field(default_factory=lambda: os.getenv("DASHSCOPE_API_KEY", ""))
    base_url: str = field(
        default_factory=lambda: os.getenv("DASHSCOPE_BASE_URL", DEFAULT_BASE_URL)
    )
    temperature: float = field(
        default_factory=lambda: float(os.getenv("TEMPERATURE", "0.3"))
    )
    max_tool_rounds: int = field(
        default_factory=lambda: int(os.getenv("MAX_TOOL_ROUNDS", "5"))
    )
    system_prompt: str = field(
        default_factory=lambda: os.getenv(
            "SYSTEM_PROMPT",
            "你是一个严谨、务实的智能体助手。先理解用户意图，"
            "需要外部信息时再调用工具，不要编造工具返回的事实。",
        )
    )

    def missing_key(self) -> bool:
        return not self.api_key


class AgentError(RuntimeError):
    """智能体运行期错误（缺 Key、接口失败、工具异常）。"""


class BaseAgent(ABC):
    """智能体统一接口。上层业务只依赖这四个方法。

    ``supports_concurrency`` 表示该智能体能否被多线程同时调用：
    阶段内部（正文分段、平台改写）会据此决定是否并发，未声明的保持串行。
    """

    name: str = "base"
    #: 是否允许 ``chat`` 被多个线程同时调用（子类按自身线程安全性声明）
    supports_concurrency: bool = False

    @abstractmethod
    def chat(self, message: str, history: Optional[List[Dict[str, str]]] = None) -> str:
        """单轮对话，返回最终文本。"""

    @abstractmethod
    def ask_with_tools(self, message: str) -> str:
        """带工具调用的一次完整问答（内部自行决定是否调用工具）。"""

    @abstractmethod
    def available_tools(self) -> List[str]:
        """返回可用工具名列表。"""


class OpenAICompatAgent(BaseAgent):
    """基于 OpenAI 兼容端点 + 自管 function calling 循环。

    这是课程第 07-08 讲演示过的写法，依赖最少，**推荐先用它跑通**。
    之后再迁移到 ``MsAgentAgent`` 也不影响业务代码。
    """

    name = "openai_compat"
    #: OpenAI 客户端（底层 httpx）支持多线程并发调用
    supports_concurrency = True

    def __init__(self, config: Optional[AgentConfig] = None,
                 registry: Optional[ToolRegistry] = None) -> None:
        load_dotenv()
        self.config = config or AgentConfig()
        self.registry = registry or build_default_registry()
        self._client = None
        self._client_lock = threading.Lock()

    def _get_client(self):
        # 双重检查：正文分段 / 平台改写会多线程同时首次调用，
        # 用锁避免并发重复构造客户端。
        if self._client is None:
            with self._client_lock:
                if self._client is None:
                    if self.config.missing_key():
                        raise AgentError(
                            "缺少 DASHSCOPE_API_KEY。请复制 .env.example 为 .env 并填入 API Key。"
                        )
                    try:
                        from openai import OpenAI
                    except ImportError as exc:
                        raise AgentError(
                            "缺少依赖 openai，请执行 pip install -r requirements.txt"
                        ) from exc
                    self._client = OpenAI(
                        api_key=self.config.api_key,
                        base_url=self.config.base_url,
                    )
        return self._client

    def available_tools(self) -> List[str]:
        return self.registry.names()

    def _tool_schemas(self) -> List[Dict[str, Any]]:
        """把工具转成 OpenAI function calling 的 schema。"""
        return [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters,
                },
            }
            for tool in self.registry.all()
        ]

    def ask_with_tools(self, message: str) -> str:
        client = self._get_client()
        tools = self._tool_schemas()
        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": self.config.system_prompt},
            {"role": "user", "content": message},
        ]

        for _ in range(self.config.max_tool_rounds):
            rsp = client.chat.completions.create(
                model=self.config.model,
                messages=messages,
                tools=tools if tools else None,
                temperature=self.config.temperature,
            )
            choice = rsp.choices[0].message
            calls = getattr(choice, "tool_calls", None)
            if not calls:
                return choice.content or ""

            messages.append({
                "role": "assistant",
                "content": choice.content or "",
                "tool_calls": [
                    {
                        "id": call.id,
                        "type": "function",
                        "function": {
                            "name": call.function.name,
                            "arguments": call.function.arguments,
                        },
                    }
                    for call in calls
                ],
            })

            for call in calls:
                name = call.function.name
                try:
                    args = json.loads(call.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                result = self.registry.call(name, args)
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.id,
                    "name": name,
                    "content": result if isinstance(result, str) else json.dumps(result, ensure_ascii=False),
                })

        return "（已达到最大工具调用轮数，请提高 MAX_TOOL_ROUNDS 或缩小问题范围。）"

    def chat(self, message: str, history: Optional[List[Dict[str, str]]] = None) -> str:
        client = self._get_client()
        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": self.config.system_prompt},
        ]
        messages.extend(history or [])
        messages.append({"role": "user", "content": message})
        rsp = client.chat.completions.create(
            model=self.config.model,
            messages=messages,
            temperature=self.config.temperature,
        )
        return rsp.choices[0].message.content or ""


class MsAgentAgent(BaseAgent):
    """基于 MS-Agent（``ms_agent.LLMAgent``）的实现。

    对应课程第 07 讲 Ch3「ModelScope-Agent 概述与系统架构」。

    注意：MS-Agent 1.x 用 YAML 配置驱动，依赖 ``ms-agent`` 包
    （``pip install ms-agent``）。本类做了一层薄封装，把它的返回值
    拉平成字符串，便于和 ``OpenAICompatAgent`` 互换。

    如果你的环境里没有 ``ms_agent``，构造函数会抛 :class:`AgentError`，
    提示改用 ``OpenAICompatAgent``——不会让整个程序崩掉。
    """

    name = "ms_agent"
    #: LLMAgent 在实例上保存 session_log / runtime / config 等运行期状态，
    #: 多线程共用同一实例会互相覆盖，因此不声明并发，阶段内部退化为串行。
    supports_concurrency = False

    def __init__(self, config: Optional[AgentConfig] = None,
                 registry: Optional[ToolRegistry] = None,
                 agent_config_path: Optional[str] = None) -> None:
        load_dotenv()
        self.config = config or AgentConfig()
        self.registry = registry or build_default_registry()
        self.agent_config_path = agent_config_path or os.getenv("MS_AGENT_CONFIG", "")
        self._agent = None

    def _resolve_config_path(self) -> Path:
        """定位 agent.yaml 的绝对路径。

        骨架原实现直接把 ``MS_AGENT_CONFIG`` 的字符串传给 ``LLMAgent(config=...)``，
        而 ``LLMAgent`` 只接受 DictConfig，回落到字符串会抛 ValueError。
        这里改为先解析出路径，再由 :meth:`_get_agent` 用 OmegaConf 加载。
        """
        raw = self.agent_config_path or os.getenv("MS_AGENT_CONFIG", "")
        if not raw:
            raise AgentError(
                "ms_agent 后端需要在 .env 中设置 MS_AGENT_CONFIG（指向 agents/agent.yaml），"
                "或改用 backend='openai_compat'。"
            )
        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = (Path(__file__).resolve().parent.parent / path).resolve()
        if not path.exists():
            raise AgentError(f"找不到 ms_agent 配置文件：{path}")
        return path

    def _get_agent(self):
        if self._agent is not None:
            return self._agent

        # 处理 httpx / httpx2 的类型冲突，必须在导入 ms_agent 之前生效
        from agents.compat import apply as apply_compat

        apply_compat()

        try:
            from ms_agent import LLMAgent
        except ImportError as exc:
            raise AgentError(
                "未安装 ms_agent。请执行 pip install ms-agent，"
                "或改用 backend='openai_compat'（依赖更少，推荐先用它跑通）。"
            ) from exc

        config_path = self._resolve_config_path()

        try:
            from omegaconf import OmegaConf
        except ImportError as exc:  # pragma: no cover - 随 ms-agent 安装
            raise AgentError("缺少依赖 omegaconf（随 ms-agent 一并安装）") from exc

        cfg = OmegaConf.load(str(config_path))
        # local_dir 必须是绝对路径：ms_agent 会据此把项目根插入 sys.path，
        # 否则 tools/custom_tool.py 无法被 import
        cfg.local_dir = str(config_path.parent.parent)
        try:
            OmegaConf.resolve(cfg)
        except Exception as exc:  # noqa: BLE001
            raise AgentError(
                f"解析 {config_path.name} 失败，通常是 .env 里的 DASHSCOPE_API_KEY 未填写：{exc}"
            ) from exc

        self._agent = LLMAgent(
            config=cfg,
            tag="content-factory",
            trust_remote_code=True,
        )
        return self._agent

    def available_tools(self) -> List[str]:
        return self.registry.names()

    @staticmethod
    def _content_to_text(content: Any) -> str:
        """把 ``message.content`` 归一化成纯文本。

        MS-Agent 返回的 content 既可能是字符串，也可能是 ContentPart 列表，
        直接 ``str()`` 会得到 ``[ContentPart(text=...)]`` 这类不可读内容。
        """
        if content is None:
            return ""
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, (list, tuple)):
            parts: List[str] = []
            for part in content:
                text = getattr(part, "text", None)
                if text is None and isinstance(part, dict):
                    text = part.get("text")
                if text:
                    parts.append(str(text))
            return "".join(parts).strip()
        return str(content).strip()

    def _flatten(self, result: Any) -> str:
        """把 MS-Agent 的消息列表压成纯文本。

        ``LLMAgent.run()`` 在 ``stream=False`` 时返回 ``List[Message]``。
        这里优先取最后一条 assistant 消息（即给用户的最终答复），
        没有 assistant 消息时才退化为全部内容拼接。
        """
        if result is None:
            return ""
        if isinstance(result, str):
            return result
        try:
            messages = list(result)
        except TypeError:
            return str(result)

        assistant_texts: List[str] = []
        all_texts: List[str] = []
        for message in messages:
            role = getattr(message, "role", "")
            if not role and isinstance(message, dict):
                role = message.get("role", "")
            content = getattr(message, "content", None)
            if content is None and isinstance(message, dict):
                content = message.get("content")
            text = self._content_to_text(content)
            if not text:
                continue
            all_texts.append(text)
            if role == "assistant":
                assistant_texts.append(text)

        if assistant_texts:
            return assistant_texts[-1]
        return "\n".join(all_texts) if all_texts else str(result)

    def ask_with_tools(self, message: str) -> str:
        agent = self._get_agent()
        try:
            import asyncio
            result = asyncio.run(agent.run(message))
        except RuntimeError:
            # 已在事件循环里（例如 Streamlit 的情境）
            import asyncio
            result = asyncio.get_event_loop().run_until_complete(agent.run(message))
        return self._flatten(result)

    def chat(self, message: str, history: Optional[List[Dict[str, str]]] = None) -> str:
        return self.ask_with_tools(message)


def build_agent(backend: str = "openai_compat",
                config: Optional[AgentConfig] = None,
                registry: Optional[ToolRegistry] = None) -> BaseAgent:
    """工厂函数：按名字创建智能体。

    backend 可选 ``openai_compat``（默认，推荐）或 ``ms_agent``。
    """
    backend = (backend or "openai_compat").strip().lower()
    if backend in ("openai_compat", "openai", "compat"):
        return OpenAICompatAgent(config=config, registry=registry)
    if backend in ("ms_agent", "modelscope", "msagent"):
        return MsAgentAgent(config=config, registry=registry)
    raise AgentError(f"未知 backend：{backend}（可选 openai_compat / ms_agent）")
