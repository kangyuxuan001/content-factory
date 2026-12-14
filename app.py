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
  --ink:#1b2130; --ink-2:#5b6478; --ink-3:#8a93a6;
  --line:#e8eaf0; --bg:#ffffff; --soft:#f7f8fa;
  --accent:#c8492a; --accent-soft:#fdf0ec;
  --ok:#1a7f5a; --warn:#9a6700; --err:#b42318;
}

/* 正文字体与行高：中文优先系统字体，避免默认字体偏细 */
html, body, [class*="css"]{
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC",
              "Hiragino Sans GB","Microsoft YaHei",sans-serif;
}
.block-container{padding-top:2.2rem; padding-bottom:3rem; max-width:1180px;}
#MainMenu, footer{visibility:hidden;}   /* 去掉无关的默认脚注 */
[data-testid="stAppDeployButton"]{display:none;}  /* 演示时不显示 Deploy */
[data-testid="stStatusWidget"]{display:none;}     /* 隐藏右下角运行状态圆点 */

/* 顶部主标题：加大字号与字重，去掉默认的弱化色 */
h1{
  font-size:2.05rem !important; letter-spacing:-.02em;
  color:var(--ink); font-weight:800; padding-bottom:.1rem;
}

/* 侧边栏：浅灰底 + 细分隔线，和主区拉开层次 */
section[data-testid="stSidebar"]{
  background:var(--soft); border-right:1px solid var(--line);
}
/* 标签与控件之间留出呼吸，默认贴得太紧 */
section[data-testid="stSidebar"] div[data-testid="stWidgetLabel"]{
  margin-bottom:.3rem;
}
section[data-testid="stSidebar"] div[data-testid="stSelectbox"],
section[data-testid="stSidebar"] div[data-testid="stMultiSelect"]{
  margin-bottom:.55rem;
}
/* 多选标签改成浅底描边，避免三块实心红压过主按钮。
   Streamlit 1.68 的标签元素是 span[data-tag]（老的 data-baseweb="tag" 已不生效）。 */
span[data-tag]{
  background:var(--accent-soft) !important;
  border:1px solid #f0d9d1 !important;
  border-radius:999px !important;
  font-weight:600;
}
span[data-tag], span[data-tag] span, span[data-tag] div{ color:var(--accent) !important; }
span[data-tag] button{ background:transparent !important; }
span[data-tag] button svg{ fill:var(--accent) !important; }
section[data-testid="stSidebar"] .block-container{padding-top:1.6rem;}
section[data-testid="stSidebar"] h2{
  font-size:.82rem !important; letter-spacing:.08em; text-transform:uppercase;
  color:var(--ink-3); font-weight:700; margin:1.1rem 0 .4rem;
}

/* 表单做成一张卡 */
div[data-testid="stForm"]{
  border:1px solid var(--line); border-radius:16px; padding:20px 22px 18px;
  background:var(--bg); box-shadow:0 1px 2px rgba(16,24,40,.04);
}

/* 指标卡 */
div[data-testid="stMetric"]{
  background:var(--bg); border:1px solid var(--line); border-radius:14px;
  padding:14px 16px; box-shadow:0 1px 2px rgba(16,24,40,.04);
}
div[data-testid="stMetricLabel"] p{
  font-size:.78rem !important; color:var(--ink-3) !important;
  letter-spacing:.04em; font-weight:600;
}
div[data-testid="stMetricValue"]{
  font-size:1.5rem !important; color:var(--ink) !important; font-weight:750;
}

/* 主按钮：圆角 + 主色，宽度撑满 */
.stButton>button, .stDownloadButton>button, div[data-testid="stFormSubmitButton"]>button{
  border-radius:11px; font-weight:650; letter-spacing:.01em;
  padding:.55rem 1rem; border:1px solid var(--line);
}
div[data-testid="stFormSubmitButton"]>button{
  background:var(--accent); color:#fff; border:none; box-shadow:0 2px 8px rgba(200,73,42,.22);
}
div[data-testid="stFormSubmitButton"]>button:hover{
  background:#b13f22; color:#fff;
}

/* 页签：胶囊态，选中用浅主色底 */
.stTabs [data-baseweb="tab-list"]{gap:6px; border-bottom:1px solid var(--line);}
.stTabs [data-baseweb="tab"]{
  border-radius:10px 10px 0 0; padding:8px 16px; font-weight:600;
  color:var(--ink-2); background:transparent;
}
.stTabs [aria-selected="true"]{
  background:var(--accent-soft); color:var(--accent) !important;
}

/* 数据表：去重边框，表头浅底 */
div[data-testid="stDataFrame"]{border:1px solid var(--line); border-radius:12px;}

/* 自定义块：hero / chip / card / 状态条 */
.hero{
  border:1px solid var(--line); border-left:4px solid var(--accent);
  border-radius:14px; padding:18px 22px;
  background:linear-gradient(135deg,#fdf7f4 0%,#fbfbfd 55%,#f4f7fb 100%);
  margin:.2rem 0 1.1rem;
}
.hero p{margin:.35rem 0 0; color:var(--ink-2); font-size:.95rem; line-height:1.65;}
.chips{margin-top:.75rem; display:flex; flex-wrap:wrap; gap:.4rem;}
.chip{
  font-size:.76rem; font-weight:600; color:#7a3b28; background:#fff;
  border:1px solid #f0d9d1; border-radius:999px; padding:.22rem .62rem;
}
.chip.grey{color:var(--ink-2); border-color:var(--line);}
.card{
  border:1px solid var(--line); border-top:3px solid #f0d9d1;
  border-radius:14px; padding:14px 16px;
  background:var(--bg); height:100%;
}
.card .n{
  font-size:.72rem; font-weight:800; color:var(--accent);
  letter-spacing:.1em; text-transform:uppercase;
}
.card h4{margin:.35rem 0 .3rem; font-size:.98rem; color:var(--ink); font-weight:700;}
.card p{margin:0; font-size:.84rem; color:var(--ink-2); line-height:1.6;}
.banner{
  border-radius:12px; padding:11px 14px; font-size:.88rem; font-weight:600;
  border:1px solid; margin:.2rem 0 1rem;
}
.banner.ok{background:#f2faf6; border-color:#bfe6d4; color:var(--ok);}
.banner.warn{background:#fffaf0; border-color:#f2e0b8; color:var(--warn);}
.banner.err{background:#fef3f2; border-color:#f5c9c4; color:var(--err);}
.banner .hint{display:inline-block; margin-top:4px; font-size:12px; font-weight:400; opacity:.85;}
.sec{
  font-size:.78rem; font-weight:700; letter-spacing:.06em; color:var(--ink-3);
  text-transform:uppercase; margin:1.4rem 0 .55rem;
}
.hitword{
  background:var(--accent-soft); color:var(--accent); border-radius:5px;
  padding:0 .22rem; font-weight:700;
}
.foot{color:var(--ink-3); font-size:.78rem; margin-top:1.2rem;}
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
    """跑流水线并实时更新进度条。返回 (结果, 耗时)。"""
    agent = _get_agent(backend)
    registry = build_default_registry()
    pipe = Pipeline(agent, registry)

    total = 6
    progress = st.progress(0.0, text="准备中…")
    slot = st.empty()

    done = {"n": 0}

    def on_event(event) -> None:
        label = event.stage
        if event.status is StageStatus.RUNNING:
            progress.progress(done["n"] / total, text=f"正在执行：{label}")
            return
        if event.status in (StageStatus.PASSED, StageStatus.DEGRADED, StageStatus.FAILED):
            done["n"] = min(total, done["n"] + 1)
            badge = _STATUS_BADGE.get(event.status, event.status)
            progress.progress(done["n"] / total, text=f"{label} {badge}")
            if event.message:
                slot.caption(event.message)

    started = time.perf_counter()
    result = pipe.run(job, on_event=on_event)
    elapsed = time.perf_counter() - started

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
    """未提交时的引导：三步流程卡片，比一段说明文字更好读。"""
    steps = [
        ("01", "输入一个选题", "选题 + 目标平台 + 风格 + 篇幅，四个参数就够了"),
        ("02", "六个阶段自动跑", "大纲 → 正文 → 质检 → 标题 → 改写 → 合规，每步独立校验"),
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
