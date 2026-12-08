"""项目工具层。

把「函数」包装成智能体可调用的工具，并统一成 OpenAI function calling
与 ms_agent ``ToolBase`` 都能消费的 schema。

工具分两类：

- **业务工具**（六个）：选题建议、字数句式、标题打分、平台规则、
  事实扫描、敏感词扫描，全部纯本地实现，零网络依赖。
- **验证工具**：``calculator``，用于冒烟测试确认工具调用链路是通的。

新增一个工具只需三步：

1. 在 ``tools/writing.py`` / ``compliance.py`` / ``topic.py`` 里写函数
   （第一个参数固定为 ``args: dict``）；
2. 在 :func:`build_default_registry` 里 ``registry.register(...)``；
3. 把 description 写清楚「什么时候该调用我」——模型据此决定是否调用。
"""

from __future__ import annotations

import ast
import json
from typing import Any, Callable, Dict, List, Optional


class ToolError(RuntimeError):
    """工具执行失败（参数不对、外部接口挂了等）。"""


class Tool:
    """一个可被智能体调用的工具。"""

    def __init__(self, func: Callable[[Dict[str, Any]], Any], name: str,
                 description: str, parameters: Dict[str, Any]) -> None:
        self.func = func
        self.name = name
        self.description = description
        self.parameters = parameters

    def __call__(self, args: Dict[str, Any]) -> Any:
        try:
            return self.func(args)
        except Exception as exc:  # 工具出错不应该让整个智能体崩
            raise ToolError(f"工具 {self.name} 执行失败：{exc}") from exc

    def to_schema(self) -> Dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ToolRegistry:
    """工具注册表。"""

    def __init__(self) -> None:
        self._tools: Dict[str, Tool] = {}

    def register(self, func: Callable[[Dict[str, Any]], Any], name: Optional[str] = None,
                 description: Optional[str] = None,
                 parameters: Optional[Dict[str, Any]] = None) -> Callable:
        """注册一个工具。"""
        tool = Tool(
            func=func,
            name=name or func.__name__,
            description=description or (func.__doc__ or "").strip(),
            parameters=parameters or {"type": "object", "properties": {}},
        )
        self._tools[tool.name] = tool
        return func

    def get(self, name: str) -> Optional[Tool]:
        return self._tools.get(name)

    def all(self) -> List[Tool]:
        return list(self._tools.values())

    def names(self) -> List[str]:
        return list(self._tools.keys())

    def call(self, name: str, args: Optional[Dict[str, Any]] = None) -> str:
        """调用工具，返回给模型看的文本（异常转成 error JSON，不向上抛）。"""
        tool = self._tools.get(name)
        if tool is None:
            return json.dumps(
                {"error": f"工具 {name} 不存在", "available": self.names()},
                ensure_ascii=False,
            )
        try:
            result = tool(args or {})
        except ToolError as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)
        if isinstance(result, str):
            return result
        return json.dumps(result, ensure_ascii=False, default=str)


# ---------------------------------------------------------------------------
# 验证工具
# ---------------------------------------------------------------------------


def calculator(args: Dict[str, Any]) -> Dict[str, Any]:
    """计算数学表达式。当用户要求算数、求值、百分比时调用。

    参数：expression（字符串），如 "2*3+1"
    """
    expression = str(args.get("expression", "")).strip()
    if not expression:
        raise ToolError("expression 不能为空")
    allowed = set("0123456789+-*/().%^ ")
    if not set(expression) <= allowed:
        raise ToolError("表达式含不支持的字符，只允许数字和 + - * / ( ) . % ^")
    if "^" in expression:
        expression = expression.replace("^", "**")
    expression = expression.replace("%", "/100*")
    try:
        result = _safe_eval(expression)
    except Exception as exc:
        raise ToolError(f"表达式无法计算：{exc}") from exc
    return {"expression": expression, "result": result}


def _safe_eval(expr: str) -> float:
    """只允许数字与四则运算的安全求值（不用 eval）。"""
    tree = ast.parse(expr, mode="eval")

    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                return float(node.value)
            raise ToolError("表达式只允许数字")
        if isinstance(node, ast.UnaryOp):
            value = _eval(node.operand)
            if isinstance(node.op, ast.UAdd):
                return value
            if isinstance(node.op, ast.USub):
                return -value
        if isinstance(node, ast.BinOp):
            left, right = _eval(node.left), _eval(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                if right == 0:
                    raise ToolError("除数不能为 0")
                return left / right
            if isinstance(node.op, ast.Pow):
                if abs(left) > 1e6 or abs(right) > 100:
                    raise ToolError("幂运算数值过大")
                return left ** right
        raise ToolError("表达式只支持 + - * / ** 和括号")

    return _eval(tree)


# ---------------------------------------------------------------------------
# 业务工具（实现分布在 writing / compliance / topic 三个模块）
# ---------------------------------------------------------------------------

from tools.compliance import compliance_scan  # noqa: E402
from tools.topic import platform_spec, topic_hint  # noqa: E402
from tools.writing import fact_scan, title_score, word_stat  # noqa: E402


def build_default_registry() -> ToolRegistry:
    """构造默认工具注册表。**在这里加你自己的工具。**"""
    registry = ToolRegistry()

    registry.register(
        topic_hint,
        name="topic_hint",
        description=(
            "根据选题关键词给出可选的写作角度与推荐平台。"
            "在大纲生成之前调用，用来获得具体的切入角度。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "topic": {"type": "string", "description": "用户输入的选题，如「新手如何挑选咖啡机」"},
            },
            "required": ["topic"],
        },
    )

    registry.register(
        word_stat,
        name="word_stat",
        description=(
            "统计文本的字数、句数、平均句长、段落数与口语度。"
            "当需要判断文案是否达到平台字数要求、或句子是否过长时调用。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "要统计的正文"},
            },
            "required": ["text"],
        },
    )

    registry.register(
        title_score,
        name="title_score",
        description=(
            "给一组候选标题按规则打分并排序，返回最优标题与改进建议。"
            "当已经生成多个标题、需要挑出更好的那个时调用。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "titles": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "候选标题列表，至少两个",
                },
                "platform": {
                    "type": "string",
                    "enum": ["wechat", "xiaohongshu", "douyin"],
                    "description": "目标平台，影响标题长度上限",
                },
            },
            "required": ["titles"],
        },
    )

    registry.register(
        platform_spec,
        name="platform_spec",
        description=(
            "查询目标平台的格式硬规则：字数区间、段落数、标签数量、是否允许 emoji、标题上限。"
            "在改写平台版本之前调用。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "platform": {
                    "type": "string",
                    "enum": ["wechat", "xiaohongshu", "douyin"],
                    "description": "目标平台",
                },
            },
            "required": ["platform"],
        },
    )

    registry.register(
        fact_scan,
        name="fact_scan",
        description=(
            "扫描正文中缺少出处的事实性表述（具体数字、金额、引号引用、年份）。"
            "当需要检查文案是否编造数据、或生成完成后做事实自查时调用。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "要扫描的正文"},
                "mark": {
                    "type": "boolean",
                    "description": "是否在疑似句末尾追加 [待核实] 标记",
                },
            },
            "required": ["text"],
        },
    )

    registry.register(
        compliance_scan,
        name="compliance_scan",
        description=(
            "扫描文案中的敏感词与违规表述（广告法极限词、绝对化承诺、医疗夸大、"
            "金融违规、诱导引流、平台禁用表述），返回位置、类别与替换建议。"
            "在发布前做合规自查时调用。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "要扫描的正文"},
            },
            "required": ["text"],
        },
    )

    registry.register(
        calculator,
        name="calculator",
        description="计算数学表达式。当用户要求算数、求值、百分比时调用。",
        parameters={
            "type": "object",
            "properties": {
                "expression": {"type": "string", "description": "要计算的表达式，如 2*3+1"},
            },
            "required": ["expression"],
        },
    )

    return registry
