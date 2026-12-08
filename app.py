"""自媒体内容工厂 · 前端界面

一行切题 → 六个阶段 → 一份长文 + 三个平台版本 + 一份自查报告。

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
)

# 状态中文名与图标，界面与导出共用
_STATUS_BADGE = {
    StageStatus.PASSED: "✅ 通过",
    StageStatus.DEGRADED: "⚠️ 降级",
    StageStatus.FAILED: "❌ 失败",
    StageStatus.RUNNING: "⏳ 进行中",
    StageStatus.PENDING: "… 待执行",
}

_BACKENDS = {
    "ms_agent": "ModelScope-Agent 框架（课程要求，默认）",
    "openai_compat": "OpenAI 兼容端点（自管 function calling，排障用）",
    "mock": "离线演示（不调用模型、不消耗 token）",
}


# ---------------------------------------------------------------------------
# 侧边栏：任务参数
# ---------------------------------------------------------------------------


def _sidebar() -> dict:
    """渲染侧边栏，返回本次任务的参数。"""
    with st.sidebar:
        st.header("① 任务参数")

        backend = st.selectbox(
            "后端",
            list(_BACKENDS),
            format_func=lambda k: _BACKENDS[k],
            help="答辩现场建议先用「离线演示」跑一遍确认界面，再切真实模型看效果。",
        )

        platforms = st.multiselect(
            "目标平台",
            list(PLATFORM_NAMES),
            default=list(PLATFORM_NAMES),
            format_func=lambda k: PLATFORM_NAMES[k],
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
            help="正文按分论点均分到每一段，单段目标 = 篇幅 / 分论点数。",
        )

        st.divider()
        st.header("② 环境自检")
        key = os.getenv("DASHSCOPE_API_KEY", "")
        if key.startswith("sk-") and len(key) > 20:
            st.success(f"API Key 已配置（{key[:6]}…{key[-4:]}）")
        else:
            st.warning("未读到 DASHSCOPE_API_KEY，真实模型不可用，可切「离线演示」。")
        st.caption(f"模型：`{os.getenv('MODEL_NAME', 'qwen-plus')}`")

        if backend != "mock":
            st.info(
                "真实模型一次完整生成约 8–12 次调用。"
                "若只做界面演示，请切到「离线演示」。"
            )

        st.divider()
        st.header("③ 工具能力")
        with st.expander("本次会用到 7 个工具", expanded=False):
            for name, desc in _TOOL_DOCS:
                st.markdown(f"- **`{name}`** — {desc}")

    return {
        "backend": backend,
        "platforms": platforms,
        "style": style,
        "target_length": target_length,
    }


_TOOL_DOCS = [
    ("topic_hint", "按选题给出切入角度（查 topics.json）"),
    ("word_stat", "字数、句长、段落数、口语度"),
    ("title_score", "按 title_rules.json 给标题打分排序"),
    ("platform_spec", "读取平台的字数/段落/标签硬规则"),
    ("fact_scan", "扫「带数字没出处」的句子并标注 [待核实]"),
    ("compliance_scan", "AC 自动机扫敏感词，给替换建议"),
    ("calculator", "安全表达式求值（框架能力验证用）"),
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
    st.dataframe(rows, width='stretch', hide_index=True)


def _render_versions(result) -> None:
    versions = result.versions
    if not versions:
        st.warning("没有生成平台版本（adapt 阶段失败）。")
        return

    tabs = st.tabs([PLATFORM_NAMES.get(k, k) for k in versions])
    for tab, (platform, text) in zip(tabs, versions.items()):
        with tab:
            spec_check = result.stages["adapt"].checks.get(
                PLATFORM_NAMES.get(platform, platform), {}
            )
            cols = st.columns(4)
            cols[0].metric("中文字数", spec_check.get("中文字数", 0))
            cols[1].metric("区间", spec_check.get("区间", "-"))
            cols[2].metric("达标", "是" if spec_check.get("达标") else "否")
            cols[3].metric("段落数", len([p for p in text.split("\n\n") if p.strip()]))
            st.text_area(
                "正文",
                text,
                height=420,
                key=f"ver_{platform}",
                label_visibility="collapsed",
            )
            st.download_button(
                f"下载 {PLATFORM_NAMES.get(platform, platform)} 版",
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

    st.subheader("事实自查（fact_scan）")
    hits = result.fact_report.get("命中", [])
    if hits:
        st.caption(
            f"共 {len(hits)} 句包含具体数字但没有交代出处，已在句末标注 `[待核实]`。"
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
            width='stretch',
            hide_index=True,
        )
    else:
        st.success("没有发现需要核实的事实性表述。")

    st.subheader("合规自查（compliance_scan）")
    merged = compliance.extra.get("merged_hits", []) if compliance.extra else []
    if merged:
        st.caption("命中的词会给出替换建议；按平台分别统计，合并去重后如下。")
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
            width='stretch',
            hide_index=True,
        )
    else:
        st.success("未命中敏感词表。")

    if compliance.checks.get("按类别统计"):
        st.caption(f"按类别统计：{compliance.checks['按类别统计']}")

    with st.expander("带 [待核实] 标注的正文（后续改写以此为源）", expanded=False):
        st.text(result.body)


def _render_outline(result) -> None:
    st.subheader("分论点大纲")
    points = result.outline
    for i, point in enumerate(points, 1):
        st.markdown(f"**{i}.** {point}")
    if not points:
        st.warning(result.stages["outline"].warnings or "大纲为空")

    st.subheader("标题候选（按规则打分排序）")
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
            width='stretch',
            hide_index=True,
        )
        best = ranking[0]
        st.success(f"推荐标题：**{best['title']}**（{best['score']} 分）")
    else:
        st.warning("标题阶段没有产出可用候选。")

    with st.expander("分项得分明细（第一名）", expanded=False):
        if ranking:
            st.json(ranking[0]["breakdown"])
            st.caption(f"改进建议：{ranking[0]['suggestions']}")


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

    lines += ["", "## 阶段记录", "", "| 阶段 | 状态 | 耗时(ms) | 重试 | 提醒 |", "| --- | --- | --- | --- | --- |"]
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


def main() -> None:
    st.title("✍️ 自媒体内容工厂")
    st.caption(
        "一次输入选题，产出「一份长文 + 三个平台版本 + 一份自查报告」。"
        "六个阶段固定编排，每阶段都有独立校验与重试预算——生成交给模型，判定交给代码。"
    )

    params = _sidebar()

    with st.form("job_form"):
        topic = st.text_input(
            "选题",
            value="自媒体内容创作的效率提升",
            placeholder="例如：小团队如何用 AI 工具提升内容产能",
        )
        submitted = st.form_submit_button("开始生成", type="primary", width='stretch')

    if not submitted:
        st.info(
            "填好选题后点「开始生成」。"
            "第一次用建议把后端切到「离线演示」——13 毫秒就能看到完整结果，不花一分钱。"
        )
        return

    if not topic.strip():
        st.error("选题不能为空。")
        return
    if not params["platforms"]:
        st.error("至少选一个目标平台。")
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

    if result.failed:
        bad = [n for n, o in result.stages.items() if o.status is StageStatus.FAILED]
        st.error(f"有阶段失败：{'、'.join(bad)}。结果可能不完整。")
    elif result.degraded:
        st.warning(
            "有阶段降级："
            + "；".join(
                f"{n}（{'；'.join(o.warnings[:2])}）"
                for n, o in result.stages.items()
                if o.status is StageStatus.DEGRADED
            )
        )

    tab_versions, tab_report, tab_outline, tab_stages = st.tabs(
        ["③ 三平台版本", "④ 自查报告", "⑤ 大纲与标题", "⑥ 阶段记录"]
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
    )
    st.caption(f"任务号 `{job.job_id}` —— 复现问题时带上它，日志能对上。")


main()
