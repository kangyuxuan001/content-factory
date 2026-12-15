"""自媒体内容工厂 · 前端界面

一次选题 → 六个阶段 → 一份长文 + 三个平台版本 + 一份自查报告。

运行：

    streamlit run app.py

设计取舍：

- **流水线是同步的**，进度通过 ``on_event`` 回调实时推到界面；
  不做后台线程，是因为演示时进程越简单越不容易出意外。
- **三种后端可切换**：``ms_agent``（课程要求的 ModelScope-Agent 框架）、
  ``openai_compat``（自管 function calling，出问题时用来定位是框架还是模型）、
  ``mock``（离线演示，不消耗 token，断网也能跑完整流程）。
- 界面只做展示与导出，任何判定都发生在 ``tools/`` 与 ``agents/stages/`` 里。
  这样「换个界面不影响业务规则」，也让这些规则可以单独测。
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import time

# 保证可以从项目根目录 import agents / tools
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import streamlit as st  # noqa: E402

from agents.core import AgentError, build_agent, load_dotenv  # noqa: E402
from agents.mock import MockAgent  # noqa: E402
from agents.pipeline import Pipeline  # noqa: E402
from agents.types import (  # noqa: E402
    PLATFORM_NAMES,
    STYLE_HINTS,
    Job,
    StageStatus,
)
from tools import build_default_registry  # noqa: E402

load_dotenv()

st.set_page_config(
    page_title="自媒体内容工厂",
    page_icon="✍️",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------------------------------------------------------------------------
# 视觉样式：只做「读得清、看起来不像默认模板」，不引入任何前端框架
# ---------------------------------------------------------------------------

_CSS = """
<style>
:root{
  --ink:#e8eefb; --ink-2:#aab6d0; --ink-3:#74809c;
  --line:#2a3350; --bg:#0e1424; --soft:#141c30;
  --accent:#5eead4; --accent-2:#a78bfa; --accent-soft:#12303a;
  --glow:0 0 0 1px rgba(94,234,212,.18),0 8px 32px rgba(0,0,0,.45);
  --ok:#34d399; --warn:#fbbf24; --err:#fb7185;
}

/* 全局：深色底 + 网格氛围 */
html, body, [class*="css"]{
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC",
              "Hiragino Sans GB","Microsoft YaHei",sans-serif;
}
.block-container{padding-top:2.2rem; padding-bottom:3rem; max-width:1240px;}
#MainMenu, footer{visibility:hidden;}
[data-testid="stAppDeployButton"]{display:none;}
[data-testid="stStatusWidget"]{display:none;}

/* 顶部主标题：一字一顿的渐变发光字 */
h1{
  font-size:2.35rem !important; letter-spacing:-.025em;
  font-weight:850; padding-bottom:.15rem;
  background:linear-gradient(92deg,#5eead4 0%,#7dd3fc 45%,#a78bfa 100%);
  -webkit-background-clip:text; background-clip:text;
  -webkit-text-fill-color:transparent; color:transparent;
}

/* 侧边栏：更深的玻璃面板 */
section[data-testid="stSidebar"]{
  background:linear-gradient(180deg,#101830 0%,#0b1120 100%);
  border-right:1px solid var(--line);
}
section[data-testid="stSidebar"] div[data-testid="stWidgetLabel"]{
  margin-bottom:.3rem;
}
section[data-testid="stSidebar"] div[data-testid="stSelectbox"],
section[data-testid="stSidebar"] div[data-testid="stMultiSelect"]{
  margin-bottom:.55rem;
}
span[data-tag]{
  background:rgba(167,139,250,.14) !important;
  border:1px solid rgba(167,139,250,.4) !important;
  border-radius:999px !important;
  font-weight:650;
}
span[data-tag], span[data-tag] span, span[data-tag] div{ color:#c4b5fd !important; }
span[data-tag] button{ background:transparent !important; }
span[data-tag] button svg{ fill:#c4b5fd !important; }
section[data-testid="stSidebar"] .block-container{padding-top:1.6rem;}
section[data-testid="stSidebar"] h2{
  font-size:.8rem !important; letter-spacing:.12em; text-transform:uppercase;
  color:#7dd3fc; font-weight:750; margin:1.15rem 0 .45rem;
}

/* 表单：玻璃卡 */
div[data-testid="stForm"]{
  border:1px solid var(--line); border-radius:18px; padding:21px 23px 19px;
  background:linear-gradient(145deg,rgba(20,28,48,.9),rgba(14,20,36,.9));
  box-shadow:var(--glow); backdrop-filter:blur(8px);
}

/* 指标卡：顶部一条霓虹描边 */
div[data-testid="stMetric"]{
  position:relative; overflow:hidden;
  background:linear-gradient(150deg,#151e34,#101728);
  border:1px solid var(--line); border-radius:15px;
  padding:15px 17px; box-shadow:var(--glow);
}
div[data-testid="stMetric"]::before{
  content:""; position:absolute; inset:0 0 auto 0; height:2px;
  background:linear-gradient(90deg,var(--accent),var(--accent-2));
  opacity:.85;
}
div[data-testid="stMetricLabel"] p{
  font-size:.76rem !important; color:var(--ink-3) !important;
  letter-spacing:.06em; font-weight:700;
}
div[data-testid="stMetricValue"]{
  font-size:1.65rem !important;
  background:linear-gradient(92deg,#e8eefb,#b9c6e6);
  -webkit-background-clip:text; background-clip:text;
  -webkit-text-fill-color:transparent; font-weight:800;
}

/* 主按钮：青紫渐变 + 发光 */
.stButton>button, .stDownloadButton>button, div[data-testid="stFormSubmitButton"]>button{
  border-radius:12px; font-weight:700; letter-spacing:.02em;
  padding:.58rem 1rem; border:1px solid var(--line);
}
div[data-testid="stFormSubmitButton"]>button{
  background:linear-gradient(96deg,#2dd4bf 0%,#6366f1 55%,#a855f7 100%) !important;
  color:#04121a !important; border:none !important;
  box-shadow:0 6px 22px rgba(94,234,212,.28),0 0 0 1px rgba(167,139,250,.35);
  font-size:1.02rem;
}
div[data-testid="stFormSubmitButton"]>button:hover{
  filter:brightness(1.12); color:#04121a !important;
  box-shadow:0 8px 30px rgba(167,139,250,.45);
}
.stDownloadButton>button{
  background:rgba(94,234,212,.08); border-color:rgba(94,234,212,.35);
  color:var(--accent);
}

/* 页签：选中用霓虹下划线 */
.stTabs [data-baseweb="tab-list"]{gap:4px; border-bottom:1px solid var(--line);}
.stTabs [data-baseweb="tab"]{
  border-radius:10px 10px 0 0; padding:9px 17px; font-weight:650;
  color:var(--ink-2); background:transparent;
}
.stTabs [aria-selected="true"]{
  background:linear-gradient(180deg,rgba(94,234,212,.14),transparent);
  color:var(--accent) !important;
  box-shadow:inset 0 2px 0 var(--accent);
}

/* 数据表 */
div[data-testid="stDataFrame"]{border:1px solid var(--line); border-radius:13px; overflow:hidden;}
[data-testid="stDataFrame"] [role="columnheader"]{background:#182138 !important;}

/* Hero：霓虹网格 + 呼吸光斑 */
.hero{
  position:relative; overflow:hidden;
  border:1px solid rgba(94,234,212,.28); border-radius:18px;
  padding:24px 26px;
  background:
    radial-gradient(700px 200px at 92% -20%,rgba(168,85,247,.22),transparent 62%),
    radial-gradient(560px 180px at 4% 120%,rgba(45,212,191,.18),transparent 60%),
    linear-gradient(120deg,#111a2f 0%,#0d1424 55%,#161a35 100%);
  box-shadow:var(--glow);
  margin:.2rem 0 1.3rem;
}
.hero::after{
  content:""; position:absolute; inset:0; pointer-events:none; opacity:.35;
  background-image:linear-gradient(rgba(125,211,252,.07) 1px,transparent 1px),
                   linear-gradient(90deg,rgba(125,211,252,.07) 1px,transparent 1px);
  background-size:26px 26px;
  -webkit-mask-image:linear-gradient(180deg,#000,transparent 88%);
  mask-image:linear-gradient(180deg,#000,transparent 88%);
}
.hero>*{position:relative; z-index:1;}
.hero p{margin:.4rem 0 0; color:var(--ink-2); font-size:.98rem; line-height:1.7;}
.hero strong{
  background:linear-gradient(92deg,#5eead4,#a78bfa);
  -webkit-background-clip:text; background-clip:text; -webkit-text-fill-color:transparent;
}
.chips{margin-top:.9rem; display:flex; flex-wrap:wrap; gap:.45rem;}
.chip{
  font-size:.76rem; font-weight:650; color:#99f6e4;
  background:rgba(45,212,191,.1); border:1px solid rgba(45,212,191,.3);
  border-radius:999px; padding:.24rem .68rem;
}
.chip.grey{color:var(--ink-2); border-color:var(--line); background:rgba(148,163,184,.08);}

/* 六阶段流水线：答辩时最能说明「流程可控」的一条时间线 */
.pipeline{
  display:flex; align-items:stretch; gap:6px; flex-wrap:wrap;
  margin:1.15rem 0 .2rem;
}
.pipe-step{
  flex:1 1 0; min-width:120px;
  background:linear-gradient(160deg,rgba(167,139,250,.1),rgba(45,212,191,.05));
  border:1px solid rgba(167,139,250,.28);
  border-radius:13px; padding:11px 12px 12px; position:relative;
  box-shadow:inset 0 1px 0 rgba(255,255,255,.03);
}
.pipe-step .pn{
  font-size:.66rem; font-weight:800; letter-spacing:.12em; color:#7dd3fc;
}
.pipe-step .pt{font-size:.92rem; font-weight:750; color:var(--ink); margin:.28rem 0 .18rem;}
.pipe-step .pd{font-size:.72rem; color:var(--ink-3); line-height:1.45;}
.pipe-step::after{
  content:"›"; position:absolute; right:-11px; top:50%; transform:translateY(-50%);
  color:rgba(125,211,252,.55); font-size:1.4rem; font-weight:700; z-index:2;
}
.pipe-step:last-child::after{display:none;}

/* 运行中的六阶段时间线：每完成一步点亮一格 */
.timeline{display:grid; grid-template-columns:repeat(6,minmax(0,1fr)); gap:8px; margin:.6rem 0 1rem;}
.tl-step{
  position:relative; display:flex; flex-direction:column; gap:4px; overflow:hidden;
  padding:10px 12px; border-radius:12px;
  border:1px solid var(--line); background:rgba(148,163,184,.05);
  transition:border-color .3s ease, background .3s ease, box-shadow .3s ease;
}
.tl-step .tl-no{font-size:.66rem; font-weight:800; letter-spacing:.12em; color:var(--ink-3);}
.tl-step .tl-name{font-size:.86rem; font-weight:700; color:var(--ink-3);}
.tl-step .tl-bar{position:absolute; left:0; bottom:0; height:2px; width:0; background:var(--accent); transition:width .35s ease;}
.tl-step.is-running{
  border-color:rgba(94,234,212,.55);
  background:linear-gradient(160deg,rgba(94,234,212,.12),rgba(167,139,250,.06));
  animation:tl-pulse 1.2s ease-in-out infinite;
}
.tl-step.is-running .tl-no,.tl-step.is-running .tl-name{color:var(--accent);}
.tl-step.is-running .tl-bar{width:100%; animation:tl-loading 1.2s ease-in-out infinite;}
.tl-step.is-done{border-color:rgba(52,211,153,.45); background:linear-gradient(160deg,rgba(52,211,153,.12),rgba(20,28,48,.2));}
.tl-step.is-done .tl-no{color:var(--ok);}
.tl-step.is-done .tl-name{color:var(--ink);}
.tl-step.is-done .tl-bar{width:100%; background:var(--ok);}
.tl-step.is-warn{border-color:rgba(251,191,36,.45); background:rgba(251,191,36,.08);}
.tl-step.is-warn .tl-no{color:var(--warn);}
.tl-step.is-warn .tl-name{color:var(--ink);}
.tl-step.is-warn .tl-bar{width:100%; background:var(--warn);}
.tl-step.is-err{border-color:rgba(251,113,133,.45); background:rgba(251,113,133,.08);}
.tl-step.is-err .tl-no{color:var(--err);}
.tl-step.is-err .tl-name{color:var(--ink);}
.tl-step.is-err .tl-bar{width:100%; background:var(--err);}
@keyframes tl-pulse{
  0%,100%{box-shadow:0 0 0 1px rgba(94,234,212,.15),0 0 14px rgba(94,234,212,.14);}
  50%{box-shadow:0 0 0 1px rgba(94,234,212,.42),0 0 26px rgba(94,234,212,.32);}
}
@keyframes tl-loading{0%{opacity:.35;}50%{opacity:1;}100%{opacity:.35;}}

/* 卡片 */
.card{
  position:relative; overflow:hidden;
  border:1px solid var(--line); border-top:2px solid transparent;
  border-radius:15px; padding:15px 17px;
  background:linear-gradient(155deg,#161f36,#101728);
  box-shadow:var(--glow); height:100%;
}
.card::before{
  content:""; position:absolute; inset:0 0 auto 0; height:2px;
  background:linear-gradient(90deg,var(--accent),var(--accent-2));
}
.card .n{
  font-size:.72rem; font-weight:850; color:var(--accent);
  letter-spacing:.12em; text-transform:uppercase;
}
.card h4{margin:.4rem 0 .3rem; font-size:1rem; color:var(--ink); font-weight:750;}
.card p{margin:0; font-size:.85rem; color:var(--ink-2); line-height:1.6;}

/* 状态条 */
.banner{
  border-radius:12px; padding:11px 14px; font-size:.89rem; font-weight:650;
  border:1px solid; margin:.2rem 0 1rem;
}
.banner.ok{background:rgba(52,211,153,.1); border-color:rgba(52,211,153,.4); color:var(--ok);}
.banner.warn{background:rgba(251,191,36,.1); border-color:rgba(251,191,36,.4); color:var(--warn);}
.banner.err{background:rgba(251,113,133,.1); border-color:rgba(251,113,133,.4); color:var(--err);}
.banner .hint{display:inline-block; margin-top:4px; font-size:12px; font-weight:400; opacity:.85;}
.sec{
  font-size:.8rem; font-weight:750; letter-spacing:.08em; color:#7dd3fc;
  text-transform:uppercase; margin:1.4rem 0 .55rem;
  padding-left:12px; border-left:3px solid var(--accent);
}
.hitword{
  background:rgba(94,234,212,.16); color:var(--accent); border-radius:5px;
  padding:0 .24rem; font-weight:750;
}
.foot{color:var(--ink-3); font-size:.78rem; margin-top:1.2rem;}

/* 文本域 / 代码块 / 分隔线 */
textarea{background:#0c1220 !important; color:var(--ink) !important; border-color:var(--line) !important;}
.stCode{background:#0c1220 !important;}
hr{border-color:var(--line) !important;}
</style>
"""
st.markdown(_CSS, unsafe_allow_html=True)

# 状态中文名与图标，界面与导出共用
_STATUS_BADGE = {
    StageStatus.PASSED: "✅ 通过",
    StageStatus.DEGRADED: "⚠️ 降级",
    StageStatus.FAILED: "❌ 失败",
    StageStatus.RUNNING: "⏳ 进行中",
    StageStatus.PENDING: "… 待执行",
}

_BACKENDS = {
    "ms_agent": "ModelScope-Agent（课程要求）",
    "openai_compat": "OpenAI 兼容端点",
    "mock": "离线演示（不耗 token）",
}

_PLATFORM_ICON = {"wechat": "🟢", "xiaohongshu": "🔴", "douyin": "⚫"}

#: 每个真实后端需要哪个包才能跑（mock 不需要）
_BACKEND_MODULE = {"ms_agent": "ms_agent", "openai_compat": "openai"}

#: 运行中六阶段时间线的显示顺序：(阶段代号, 序号, 短名)
_TIMELINE_STAGES = [
    ("outline", "01", "大纲"),
    ("body", "02", "正文"),
    ("quality", "03", "质检"),
    ("title", "04", "标题"),
    ("adapt", "05", "改写"),
    ("compliance", "06", "合规"),
]

_STAGE_SHORT = {key: label for key, _, label in _TIMELINE_STAGES}

#: 阶段状态 → 时间线节点样式
_TIMELINE_CLASS = {
    StageStatus.PENDING: "is-pending",
    StageStatus.RUNNING: "is-running",
    StageStatus.PASSED: "is-done",
    StageStatus.DEGRADED: "is-warn",
    StageStatus.FAILED: "is-err",
}


def _timeline_html(states: dict) -> str:
    """六阶段进度时间线的 HTML。``states`` 为 阶段代号 → StageStatus。"""
    cells = []
    for key, no, name in _TIMELINE_STAGES:
        style = _TIMELINE_CLASS.get(states.get(key, StageStatus.PENDING), "is-pending")
        cells.append(
            f'<div class="tl-step {style}">'
            f'<span class="tl-no">{no} · {key.upper()}</span>'
            f'<span class="tl-name">{name}</span>'
            f'<span class="tl-bar"></span></div>'
        )
    return '<div class="timeline">' + "".join(cells) + "</div>"


def _module_available(name: str) -> bool:
    """判断当前解释器里能不能 import 某个包。

    抽成单独函数是为了可测：测试里换成假数据，不必真的装/卸依赖。
    """
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):  # pragma: no cover - 极端环境
        return False


def _backend_problem(backend: str) -> str:
    """检查所选后端在当前解释器里是否真能用，返回给用户看的原因（空串=可用）。

    为什么要在生成前检查：``ms_agent`` 是懒加载的（第一次 ``chat()`` 才 import），
    所以「装错了 Python」不会在启动时报错，而是在每个阶段里各抛一次
    ``AgentError``，被阶段的容错吞成「失败/降级」——界面上只看到 0 字和
    「区间 -」，看不出真正原因是依赖缺失。实测踩过一次：用系统 Python 起的前端，
    切到 ModelScope-Agent 后六个阶段全空，耗时 0.1 秒。
    """
    if backend == "mock":
        return ""

    module = _BACKEND_MODULE.get(backend, "")
    if module and not _module_available(module):
        return (
            f"当前 Python 没有安装 `{module}`，无法使用「{_BACKENDS[backend]}」后端。"
            f"（解释器：`{sys.executable}`）"
        )

    key = os.getenv("DASHSCOPE_API_KEY", "")
    if not (key.startswith("sk-") and len(key) > 20):
        return "未读到有效的 DASHSCOPE_API_KEY，真实模型后端不可用。"
    return ""


def _launch_hint() -> str:
    """把「用哪个解释器启动」写成人能直接复制的命令。"""
    venv = os.getenv("CONTENT_FACTORY_PYTHON", "")
    if venv and os.path.exists(venv):
        return f'"{venv}" -m streamlit run app.py'
    return "用项目虚拟环境启动：<项目>/.venv/Scripts/python -m streamlit run app.py"


# ---------------------------------------------------------------------------
# 侧边栏：任务参数
# ---------------------------------------------------------------------------


def _sidebar() -> dict:
    """渲染侧边栏，返回本次任务的参数。"""
    with st.sidebar:
        st.markdown("## ① 任务参数")

        default_backend = os.getenv('DEFAULT_BACKEND', 'ms_agent')
        if default_backend not in _BACKENDS:
            default_backend = 'ms_agent'
        backend = st.selectbox(
            "后端",
            list(_BACKENDS),
            index=list(_BACKENDS).index(default_backend),
            format_func=lambda k: _BACKENDS[k],
            help="离线演示：不调用模型、不消耗 token，13 毫秒出结果；"
                 "ModelScope-Agent：课程要求的框架，真实调用模型。",
        )

        platforms = st.multiselect(
            "目标平台",
            list(PLATFORM_NAMES),
            default=list(PLATFORM_NAMES),
            format_func=lambda k: f"{_PLATFORM_ICON.get(k, '•')} {PLATFORM_NAMES[k]}",
            help="每个平台一次改写调用，平台越多耗时越长。",
        )

        style = st.radio(
            "写作风格",
            list(STYLE_HINTS),
            format_func=lambda k: STYLE_HINTS[k].split("：")[0],
            horizontal=True,
        )
        st.caption(STYLE_HINTS[style])

        target_length = st.slider(
            "目标篇幅（字）",
            min_value=600,
            max_value=2000,
            value=1200,
            step=100,
            help="正文按分论点均分到每一段，单段目标 = 篇幅 ÷ 分论点数。",
        )

        st.markdown("## ② 环境自检")
        key = os.getenv("DASHSCOPE_API_KEY", "")
        model = os.getenv('MODEL_NAME', 'qwen-plus')
        if key.startswith("sk-") and len(key) > 20:
            st.success("API Key 已配置")
            st.caption(f"`{key[:6]}…{key[-4:]}` · 模型 `{model}`")
        else:
            st.warning("未读到 DASHSCOPE_API_KEY，可切「离线演示」。")
            st.caption(f"模型 `{model}`")

        # 依赖缺失比 Key 更容易被忽略：切后端才炸，而且报错会被阶段容错吞掉
        problem = _backend_problem(backend)
        if problem:
            st.error(problem)
            st.caption("改用「离线演示」，或按 README 用项目虚拟环境启动。")
        elif backend == "mock":
            st.caption("离线演示：只替换模型回什么，其余全真跑。")
        else:
            st.caption(f"后端依赖 `{_BACKEND_MODULE[backend]}` 就绪 · 一次生成约 8–12 次调用")

        st.markdown("## ③ 工具能力")
        with st.expander("本次会用到 7 个工具", expanded=False):
            for name, desc in _TOOL_DOCS:
                st.markdown(f"**`{name}`** · {desc}")

    return {
        "backend": backend,
        "platforms": platforms,
        "style": style,
        "target_length": target_length,
    }


_TOOL_DOCS = [
    ("topic_hint", "按选题给切入角度"),
    ("word_stat", "字数、句长、段落数"),
    ("title_score", "按规则给标题打分"),
    ("platform_spec", "读平台字数/标签硬规则"),
    ("fact_scan", "标「有数字没出处」"),
    ("compliance_scan", "AC 自动机扫敏感词"),
    ("calculator", "安全求值（链路验证）"),
]


# ---------------------------------------------------------------------------
# 后端与流水线
# ---------------------------------------------------------------------------


def _get_agent(backend: str):
    """按后端类型构造智能体；实例缓存在 session_state 里，避免每次重连。"""
    cache_key = f"_agent_{backend}"
    if cache_key in st.session_state:
        return st.session_state[cache_key]

    if backend == "mock":
        agent = MockAgent()
    else:
        registry = build_default_registry()
        agent = build_agent(backend=backend, registry=registry)

    st.session_state[cache_key] = agent
    return agent


def _run_pipeline(job: Job, backend: str) -> tuple:
    """跑流水线并实时更新六阶段时间线 + 进度条。返回 (结果, 耗时)。"""
    agent = _get_agent(backend)
    registry = build_default_registry()
    pipe = Pipeline(agent, registry)

    total = len(_TIMELINE_STAGES)
    states = {key: StageStatus.PENDING for key, _, _ in _TIMELINE_STAGES}
    timeline = st.empty()
    progress = st.progress(0.0, text="准备中…")
    slot = st.empty()

    def paint_timeline() -> None:
        timeline.markdown(_timeline_html(states), unsafe_allow_html=True)

    paint_timeline()
    done = {"n": 0}

    def on_event(event) -> None:
        label = _STAGE_SHORT.get(event.stage, event.stage)
        if event.status is StageStatus.RUNNING:
            states[event.stage] = StageStatus.RUNNING
            paint_timeline()
            progress.progress(done["n"] / total, text=f"正在执行：{label}")
            return
        if event.status in (StageStatus.PASSED, StageStatus.DEGRADED, StageStatus.FAILED):
            states[event.stage] = event.status
            paint_timeline()
            done["n"] = min(total, done["n"] + 1)
            badge = _STATUS_BADGE.get(event.status, event.status)
            progress.progress(done["n"] / total, text=f"{label} {badge}")
            if event.message:
                slot.caption(event.message)

    started = time.perf_counter()
    result = pipe.run(job, on_event=on_event)
    elapsed = time.perf_counter() - started

    paint_timeline()
    progress.progress(1.0, text=f"完成，用时 {elapsed:.1f}s")
    slot.empty()
    return result, elapsed


# ---------------------------------------------------------------------------
# 结果展示
# ---------------------------------------------------------------------------


def _banner(result) -> None:
    """一句话说清整体状态：通过 / 降级 / 失败。

    失败时不能只报阶段名——用户看到「outline、title 失败」无从判断是选题问题
    还是环境问题。带一条原因（阶段 warnings 的第一条）才能自助定位。
    """
    if result.failed:
        bad = [n for n, o in result.stages.items() if o.status is StageStatus.FAILED]
        reason = next(
            (
                (o.warnings or ["未返回原因"])[0][:160]
                for o in result.stages.values()
                if o.status is StageStatus.FAILED
            ),
            "",
        )
        st.markdown(
            f'<div class="banner err">❌ 有阶段失败：{"、".join(bad)}，结果可能不完整。'
            f'<br><span class="hint">原因：{reason}</span></div>',
            unsafe_allow_html=True,
        )
    elif result.degraded:
        detail = "；".join(
            f"{n}（{'；'.join(o.warnings[:2])}）"
            for n, o in result.stages.items()
            if o.status is StageStatus.DEGRADED
        )
        st.markdown(
            f'<div class="banner warn">⚠️ 有阶段降级，已带着标注继续：{detail}</div>',
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            '<div class="banner ok">✅ 六个阶段全部通过：产出可直接使用，自查报告见 ④。</div>',
            unsafe_allow_html=True,
        )


def _render_versions(result) -> None:
    versions = result.versions
    if not versions:
        st.warning("没有生成平台版本（adapt 阶段失败）。")
        return

    tabs = st.tabs(
        [f"{_PLATFORM_ICON.get(k, '•')} {PLATFORM_NAMES.get(k, k)}" for k in versions]
    )
    for tab, (platform, text) in zip(tabs, versions.items()):
        with tab:
            name = PLATFORM_NAMES.get(platform, platform)
            spec_check = result.stages["adapt"].checks.get(platform, {})
            cols = st.columns(4)
            cols[0].metric("中文字数", spec_check.get("中文字数", 0))
            cols[1].metric("平台区间", spec_check.get("区间", "-"))
            cols[2].metric("是否达标", "是" if spec_check.get("达标") else "否")
            cols[3].metric("段落数", len([p for p in text.split("\n\n") if p.strip()]))

            st.text_area(
                "正文",
                text,
                height=400,
                key=f"ver_{platform}",
                label_visibility="collapsed",
            )
            st.download_button(
                f"⬇️ 下载{name}版",
                data=text,
                file_name=f"{platform}.md",
                mime="text/markdown",
                key=f"dl_{platform}",
            )


def _render_report(result) -> None:
    quality = result.stages["quality"]
    compliance = result.stages["compliance"]

    cols = st.columns(5)
    cols[0].metric("中文字数", quality.checks.get("中文字数", 0))
    cols[1].metric("平均句长", quality.checks.get("平均句长", 0))
    cols[2].metric("段落数", quality.checks.get("段落数", 0))
    cols[3].metric("可疑句数", quality.checks.get("可疑句数", 0))
    cols[4].metric("敏感词命中", compliance.checks.get("总命中数", 0))

    st.markdown('<div class="sec">事实自查 · fact_scan</div>', unsafe_allow_html=True)
    hits = result.fact_report.get("命中", [])
    if hits:
        st.caption(
            f"共 {len(hits)} 句含具体数字却没有交代出处，已在句末标注 `[待核实]`。"
            " 这一步是启发式规则，宁可多标也不漏标，最终由人判断。"
        )
        st.dataframe(
            [
                {
                    "序号": h["sentence_index"] + 1,
                    "句子": h["sentence"],
                    "命中类型": "、".join(h["types"]),
                    "片段": "、".join(h["samples"]),
                }
                for h in hits
            ],
            width="stretch",
            hide_index=True,
        )
    else:
        st.success("没有发现需要核实的事实性表述。")

    st.markdown('<div class="sec">合规自查 · compliance_scan</div>', unsafe_allow_html=True)
    merged = compliance.extra.get("merged_hits", []) if compliance.extra else []
    if merged:
        st.caption("命中的词会给出替换建议；按平台分别扫描，合并去重后如下。")
        st.dataframe(
            [
                {
                    "原词": h["word"],
                    "建议替换": h["suggestion"],
                    "类别": h["category_name"],
                    "出现于": "、".join(
                        "正文" if x == "body" else PLATFORM_NAMES.get(x, x)
                        for x in h["found_in"]
                    ),
                }
                for h in merged
            ],
            width="stretch",
            hide_index=True,
        )
    else:
        st.success("未命中敏感词表。")

    if compliance.checks.get("按类别统计"):
        st.caption(f"按类别统计：{compliance.checks['按类别统计']}")

    with st.expander("带 [待核实] 标注的正文（后续改写以此为源）", expanded=False):
        st.text(result.body)


def _render_outline(result) -> None:
    st.markdown('<div class="sec">分论点大纲</div>', unsafe_allow_html=True)
    points = result.outline
    if points:
        for i, point in enumerate(points, 1):
            st.markdown(f"**{i}.** {point}")
    else:
        st.warning(result.stages["outline"].warnings or "大纲为空")

    st.markdown('<div class="sec">标题候选 · 按规则打分排序</div>', unsafe_allow_html=True)
    ranking = result.titles
    if ranking:
        st.dataframe(
            [
                {
                    "排名": t["rank"],
                    "标题": t["title"],
                    "字数": t["length"],
                    "得分": t["score"],
                    "扣分/提示": "；".join(t["problems"] + t["suggestions"][:2]),
                }
                for t in ranking
            ],
            width="stretch",
            hide_index=True,
        )
        best = ranking[0]
        st.success(f"推荐标题：**{best['title']}**（{best['score']} 分）")
        with st.expander("分项得分明细（第一名）", expanded=False):
            st.json(best["breakdown"])
            st.caption(f"改进建议：{best['suggestions']}")
    else:
        st.warning("标题阶段没有产出可用候选。")


def _render_stage_table(result) -> None:
    """阶段一览：状态、耗时、校验项。答辩时这一块最能说明「流程可控」。"""
    rows = []
    for name, output in result.stages.items():
        rows.append(
            {
                "阶段": name,
                "状态": _STATUS_BADGE.get(output.status, output.status.value),
                "耗时(ms)": output.elapsed_ms,
                "重试": output.attempts,
                "校验项": json.dumps(output.checks, ensure_ascii=False, default=str),
                "提醒": "；".join(output.warnings),
            }
        )
    st.dataframe(rows, width="stretch", hide_index=True)
    st.caption(
        "重试次数 > 1 表示该阶段首次输出未达标、按预算重试过；"
        "「降级」表示预算用尽仍不达标，但已带着标注继续往下走。"
    )


def _export_markdown(job: Job, result, elapsed: float) -> str:
    """把整份结果导出成一个 Markdown 文件，方便存档或交作业。"""
    lines = [
        f"# {job.topic}",
        "",
        f"- 选题：{job.topic}",
        f"- 风格：{STYLE_HINTS.get(job.style, job.style)}",
        f"- 目标篇幅：{job.target_length} 字",
        f"- 平台：{'、'.join(PLATFORM_NAMES.get(p, p) for p in job.platforms)}",
        f"- 总耗时：{elapsed:.1f}s",
        f"- 任务号：`{job.job_id}`",
        "",
        "## 推荐标题",
        "",
    ]
    if result.titles:
        lines += [f"1. {t['title']}（{t['score']} 分）" for t in result.titles]
    else:
        lines.append("（无）")

    lines += ["", "## 正文（含 [待核实] 标注）", "", result.body or "（空）", ""]

    for platform, text in result.versions.items():
        lines += [f"## {PLATFORM_NAMES.get(platform, platform)} 版", "", text, ""]

    lines += ["## 自查报告", ""]
    quality = result.stages["quality"]
    lines.append(
        f"- 中文字数 {quality.checks.get('中文字数', 0)}，"
        f"平均句长 {quality.checks.get('平均句长', 0)}，"
        f"段落数 {quality.checks.get('段落数', 0)}，"
        f"可疑句 {quality.checks.get('可疑句数', 0)}"
    )
    for h in result.fact_report.get("命中", []):
        lines.append(f"- [待核实] {h['sentence']}（{'、'.join(h['types'])}）")

    compliance = result.stages["compliance"]
    merged = compliance.extra.get("merged_hits", []) if compliance.extra else []
    for h in merged:
        lines.append(f"- 敏感词：{h['word']} → 建议改为「{h['suggestion']}」")

    lines += ["", "## 阶段记录", "",
              "| 阶段 | 状态 | 耗时(ms) | 重试 | 提醒 |", "| --- | --- | --- | --- | --- |"]
    for name, output in result.stages.items():
        warn = "；".join(output.warnings).replace("|", "/")
        lines.append(
            f"| {name} | {output.status.value} | {output.elapsed_ms} | "
            f"{output.attempts} | {warn} |"
        )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def _intro() -> None:
    """未提交时的引导：一条六阶段流水线 + 三步卡片。

    流水线是本项目最核心的视觉记忆点，答辩时一眼看清「六道工序」。
    纯展示，数据与判定仍全部发生在 stages/ 与 tools/ 里。
    """
    st.markdown('<div class="sec">六道工序 · Production Pipeline</div>', unsafe_allow_html=True)
    stages = [
        ("01", "大纲", "OUTLINE", "3–5 个分论点，逐条限长"),
        ("02", "正文", "BODY", "逐段扩写，失败自动补位"),
        ("03", "质检", "QUALITY", "字数句长 + [待核实]"),
        ("04", "标题", "TITLE", "5 候选，10 项规则打分"),
        ("05", "改写", "ADAPT", "公众号 / 小红书 / 抖音"),
        ("06", "合规", "COMPLIANCE", "AC 自动机扫敏感词"),
    ]
    cells = "".join(
        f'<div class="pipe-step"><div class="pn">{n} · {en}</div>'
        f'<div class="pt">{cn}</div><div class="pd">{d}</div></div>'
        for n, cn, en, d in stages
    )
    st.markdown(f'<div class="pipeline">{cells}</div>', unsafe_allow_html=True)

    st.markdown('<div class="sec">三步上手 · How It Works</div>', unsafe_allow_html=True)
    steps = [
        ("01", "输入一个选题", "选题 + 目标平台 + 风格 + 篇幅，四个参数就够了"),
        ("02", "六道工序自动跑", "每阶段独立校验、独立重试，失败带标注继续往下走"),
        ("03", "拿到可直接用的成品", "长文 + 三平台版本 + 自查报告，可一键导出 Markdown"),
    ]
    cols = st.columns(3)
    for col, (num, title, desc) in zip(cols, steps):
        with col:
            st.markdown(
                f'<div class="card"><div class="n">STEP {num}</div>'
                f"<h4>{title}</h4><p>{desc}</p></div>",
                unsafe_allow_html=True,
            )


def main() -> None:
    st.title("✍️ 自媒体内容工厂")
    st.markdown(
        '<div class="hero">'
        "<p>输入一个选题，产出<strong>「一篇长文 + 三个平台版本 + 一份自查报告」</strong>。"
        "六个阶段固定编排，每阶段都有独立校验与重试预算——"
        "<strong>生成交给模型，判定交给代码</strong>。</p>"
        '<div class="chips">'
        '<span class="chip">六阶段流水线</span>'
        '<span class="chip">7 个本地工具</span>'
        '<span class="chip">事实自查 · [待核实]</span>'
        '<span class="chip">敏感词 AC 自动机</span>'
        '<span class="chip grey">离线模式不耗 token</span>'
        "</div></div>",
        unsafe_allow_html=True,
    )

    params = _sidebar()

    with st.form("job_form"):
        topic = st.text_input(
            "选题",
            value="自媒体内容创作的效率提升",
            placeholder="例如：小团队如何用 AI 工具提升内容产能",
        )
        submitted = st.form_submit_button("开始生成", type="primary", width="stretch")

    if not submitted:
        _intro()
        st.caption("第一次用建议把后端切到「离线演示」——13 毫秒看到完整结果，不花一分钱。")
        return

    if not topic.strip():
        st.error("选题不能为空。")
        return
    if not params["platforms"]:
        st.error("至少选一个目标平台。")
        return

    # 后端不可用就别跑了：跑一遍只会得到六个空阶段，反而看不出原因
    problem = _backend_problem(params["backend"])
    if problem:
        st.error(problem)
        st.caption(f"修复方式：{_launch_hint()}；或把后端切到「离线演示」先看界面。")
        return

    job = Job(
        topic=topic.strip(),
        platforms=params["platforms"],
        style=params["style"],
        target_length=params["target_length"],
    )

    try:
        result, elapsed = _run_pipeline(job, params["backend"])
    except AgentError as exc:
        st.error(f"智能体初始化或调用失败：{exc}")
        st.caption("检查 .env 里的 DASHSCOPE_API_KEY；或把后端切到「离线演示」先看界面。")
        return
    except Exception as exc:  # noqa: BLE001 - 界面上任何异常都要给用户看得懂的提示
        st.error(f"运行中断：{exc}")
        st.caption("如果是网络或额度问题，切「离线演示」可以继续验证界面与流程。")
        return

    # ---- 概要 ----
    cols = st.columns(4)
    cols[0].metric("总耗时", f"{elapsed:.1f}s")
    cols[1].metric("阶段数", len(result.stages))
    cols[2].metric("平台版本", len(result.versions))
    cols[3].metric(
        "整体状态",
        "❌ 有失败" if result.failed else ("⚠️ 有降级" if result.degraded else "✅ 全部通过"),
    )
    _banner(result)

    tab_versions, tab_report, tab_outline, tab_stages = st.tabs(
        ["🎯 ③ 三平台版本", "🔍 ④ 自查报告", "🧭 ⑤ 大纲与标题", "⏱ ⑥ 阶段记录"]
    )
    with tab_versions:
        _render_versions(result)
    with tab_report:
        _render_report(result)
    with tab_outline:
        _render_outline(result)
    with tab_stages:
        _render_stage_table(result)

    st.divider()
    st.download_button(
        "⬇️ 导出完整结果（Markdown）",
        data=_export_markdown(job, result, elapsed),
        file_name=f"content_factory_{job.job_id[:8]}.md",
        mime="text/markdown",
        type="primary",
        width="stretch",
    )
    st.markdown(
        f'<div class="foot">任务号 <code>{job.job_id}</code> — 复现问题时带上它，日志能对上。</div>',
        unsafe_allow_html=True,
    )


main()
