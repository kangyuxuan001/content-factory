"""流水线共享的数据结构。

集中放在这里的原因：``pipeline.py`` 与 ``stages/*.py`` 都要用这些类型，
若定义在 pipeline 里，stages 反向导入 pipeline 会形成循环依赖。

三个核心结构也是模块之间的唯一契约：

- :class:`Job`         —— 前端 → 编排层：一次生成任务的全部输入
- :class:`StageEvent`  —— 编排层 → 前端：阶段进度事件
- :class:`JobResult`   —— 编排层 → 前端：最终结果

改动这三个结构的字段，意味着前端与编排层要同步改，因此在阶段一末尾冻结。
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple


class StageStatus(str, Enum):
    """阶段执行状态。"""

    PENDING = 'pending'
    RUNNING = 'running'
    PASSED = 'passed'
    #: 校验未通过但内容可用，继续往下走并标注
    DEGRADED = 'degraded'
    FAILED = 'failed'


#: 平台代号 → 中文名（与 data/platform_specs.json 的 key 对应）
PLATFORM_NAMES: Dict[str, str] = {
    'wechat': '公众号',
    'xiaohongshu': '小红书',
    'douyin': '抖音',
}

#: 写作风格代号 → 界面上显示的一句话（要短，侧栏要放得下）
STYLE_HINTS: Dict[str, str] = {
    'dry': '信息密度高，先给结论再给方法',
    'emotional': '先讲场景和感受，再给方法',
    'story': '用第一人称讲一次经历',
}

#: 写作风格代号 → 注入提示词的风格规范（要具体，模型才能照做）
#
# 干净利落的做法是把「开篇方式 / 人称 / 句式 / 禁用项」四件事都写死，
# 而不是只说「干货一点」「有情绪一点」——后者模型无从下手，
# 实测三种风格会产出高度雷同的文本（这也正是本模块存在的起因）。
STYLE_GUIDES: Dict[str, str] = {
    'dry': (
        '干货型：开篇直接给结论，正文用「第一/第二/第三」这类条目推进；'
        '多用短陈述句，不用第一人称讲自己的经历，不用感叹句和反问句'
    ),
    'emotional': (
        '情绪型：开篇先描述一个具体场景和当时的感受，再转到方法；'
        '多用第二人称「你」、反问句和感叹句，让读者觉得「被说中」'
    ),
    'story': (
        '故事型：用第一人称按时间顺序讲一次完整经历（当时—过程—后来），'
        '把方法藏在情节里，不用条目罗列，结尾落到「我现在怎么做」'
    ),
}


@dataclass
class Job:
    """一次内容生成任务的输入。"""

    topic: str
    platforms: Tuple[str, ...] = ('wechat', 'xiaohongshu', 'douyin')
    style: str = 'dry'
    target_length: int = 1200
    job_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    @property
    def style_hint(self) -> str:
        """界面与导出用的一句话风格说明。"""
        return STYLE_HINTS.get(self.style, STYLE_HINTS['dry'])

    @property
    def style_guide(self) -> str:
        """注入提示词的风格规范；没写到的风格退化成干货型。"""
        return STYLE_GUIDES.get(self.style, STYLE_GUIDES['dry'])

    def platform_name(self, platform: str) -> str:
        return PLATFORM_NAMES.get(platform, platform)

    def __post_init__(self) -> None:
        # 输入校验放在构造时：非法参数早点炸，不要拖到第六个阶段才发现
        # 「平台名写错了」，那时已经烧掉十几次模型调用了。
        if not self.topic or not self.topic.strip():
            raise ValueError('选题不能为空')
        self.topic = self.topic.strip()

        self.platforms = tuple(self.platforms)
        if not self.platforms:
            raise ValueError('至少需要选择一个目标平台')
        unknown = [p for p in self.platforms if p not in PLATFORM_NAMES]
        if unknown:
            raise ValueError(f'未知平台 {unknown}，可选：{list(PLATFORM_NAMES)}')

        if self.style not in STYLE_HINTS:
            raise ValueError(f'未知风格 {self.style}，可选：{list(STYLE_HINTS)}')

        if not 300 <= int(self.target_length) <= 3000:
            raise ValueError(f'目标篇幅 {self.target_length} 超出合理范围 300-3000 字')


@dataclass
class StageOutput:
    """单个阶段的产出。"""

    stage: str
    content: str = ''
    checks: Dict[str, Any] = field(default_factory=dict)
    status: StageStatus = StageStatus.PASSED
    attempts: int = 1
    elapsed_ms: int = 0
    warnings: List[str] = field(default_factory=list)
    #: 结构化附加数据（如标题排名、各平台版本、合规命中）
    extra: Dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status in (StageStatus.PASSED, StageStatus.DEGRADED)


@dataclass
class StageEvent:
    """阶段进度事件，供前端渲染进度条与日志。"""

    stage: str
    status: StageStatus
    message: str = ''
    output: Optional[StageOutput] = None


@dataclass
class JobResult:
    """一次任务的完整结果。"""

    job: Job
    stages: Dict[str, StageOutput] = field(default_factory=dict)
    total_ms: int = 0

    @property
    def degraded(self) -> bool:
        """是否有任一阶段处于降级状态。"""
        return any(s.status == StageStatus.DEGRADED for s in self.stages.values())

    @property
    def failed(self) -> bool:
        return any(s.status == StageStatus.FAILED for s in self.stages.values())

    def text(self, stage: str) -> str:
        output = self.stages.get(stage)
        return output.content if output else ''

    @property
    def outline(self) -> List[str]:
        output = self.stages.get('outline')
        return output.extra.get('points', []) if output else []

    @property
    def body(self) -> str:
        return self.text('quality') or self.text('body')

    @property
    def titles(self) -> List[Dict[str, Any]]:
        output = self.stages.get('title')
        return output.extra.get('ranking', []) if output else []

    @property
    def versions(self) -> Dict[str, str]:
        output = self.stages.get('adapt')
        return output.extra.get('versions', {}) if output else {}

    @property
    def compliance(self) -> Dict[str, Any]:
        output = self.stages.get('compliance')
        return output.extra.get('report', {}) if output else {}

    @property
    def fact_report(self) -> Dict[str, Any]:
        output = self.stages.get('quality')
        return output.extra.get('fact_report', {}) if output else {}


@dataclass
class PipelineContext:
    """流水线执行上下文，供各阶段读取前序产出。"""

    job: Job
    agent: Any
    registry: Any
    outputs: Dict[str, StageOutput] = field(default_factory=dict)

    def text(self, stage: str) -> str:
        output = self.outputs.get(stage)
        return output.content if output else ''

    def points(self) -> List[str]:
        output = self.outputs.get('outline')
        return list(output.extra.get('points', [])) if output else []

    def call_tool(self, name: str, args: Dict[str, Any]) -> Any:
        """调用本地工具并解析 JSON 结果；出错返回空 dict。"""
        import json

        raw = self.registry.call(name, args)
        try:
            return json.loads(raw) if isinstance(raw, str) else raw
        except (json.JSONDecodeError, TypeError):
            return {'error': raw}


#: 阶段函数签名：接收上下文，返回 StageOutput
StageFunc = Callable[[PipelineContext], StageOutput]


class Timer:
    """记录耗时的小工具，用于填充 StageOutput.elapsed_ms。"""

    def __init__(self) -> None:
        self._start = time.perf_counter()

    @property
    def elapsed_ms(self) -> int:
        return int((time.perf_counter() - self._start) * 1000)
