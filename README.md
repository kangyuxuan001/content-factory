# 自媒体内容工厂 —— 基于 ModelScope-Agent 的多平台内容生产智能体

> 一次输入选题，产出「一篇长文 + 三个平台版本 + 一份自查报告」。
> 大模型应用开发 · 期末大作业 · 609 组
> 仓库：<https://github.com/kangyuxuan001/content-factory>

---

## 一、项目简介

自媒体内容工厂是一个面向内容创作者的写作智能体：输入一个选题，它会先生成文章大纲，再逐段写出正文，然后按要求把同一份内容改写成公众号、小红书、抖音三个平台的版本，最后跑一遍**事实自查**与**合规自查**，把「没有出处却写了具体数字」的句子标上 `[待核实]`，把敏感词连同建议替换一起列出来。

它解决的不是「让模型写一段话」，而是内容生产里真正耗时的三件事：**结构要自己想、同一份稿子要按三个平台的规矩改三遍、发之前还要自己查一遍风险**。

设计上有一个明确主张：**生成交给模型，判定交给代码**。模型负责写，是否达标由工具判定（字数、句长、标题得分、敏感词），所以流程可断言、结果可复现、失败能定位——而不是「让模型自己说写得好不好」。

---

## 二、功能列表

### 必做功能

- [x] **输入选题 → 生成大纲**：3–5 个分论点，每条 ≤24 字，超限判降级并重试（`outline` 阶段）
- [x] **逐段扩写正文**：按分论点分别生成，单段失败用占位段落补位，不中断整篇（`body` 阶段）
- [x] **结构质检 + 事实扫描**：字数、句长、段落数、口语度一次性算清；「带数字没出处」的句子自动标注 `[待核实]`（`quality` 阶段，纯工具、零 token）
- [x] **标题批量生成 + 规则打分**：生成 5 个候选，按 10 项规则打分排序，给出改进建议（`title` 阶段）
- [x] **三平台改写**：公众号 / 小红书 / 抖音各出一版，字数、段落、标签、emoji 规则全部来自 `data/platform_specs.json`（`adapt` 阶段）
- [x] **合规自查**：Aho-Corasick 自动机扫 150 条敏感词，给类别与替换建议，按平台分列（`compliance` 阶段）
- [x] **Web 界面**：Streamlit 三栏界面，进度实时可见，结果分四个 Tab，可导出 Markdown

### 可选 / 加分功能

- [x] **离线演示模式（创新点）**：`MockAgent` 把「模型回什么」换成确定性文本，其余流程一律真实执行——断网、额度用完、答辩现场也能跑完整演示（13ms 出全量结果）
- [x] **双后端可切换**：同一套业务代码，`ms_agent`（课程要求框架）与 `openai_compat`（自管 function calling）都能跑，出问题时可二分定位是框架还是模型
- [x] **阶段级降级与重试预算**：每个阶段独立校验、独立重试预算（大纲 2 次、正文 1 次、标题 1 次、改写 1 次），预算用尽带着标注继续往下走
- [x] **规则即数据**：加一个平台只需改 `platform_specs.json` 一条记录，不改代码；标题评分权重、敏感词表同样在 `data/` 里

> 演示顺序建议：先在侧边栏选「离线演示」跑一遍（13 毫秒看到全部结果）→ 再切 `ms_agent` 真实模型跑单平台（约 1 分钟）→ 最后展示「自查报告」Tab 说明为什么判定交给代码。

---

## 三、技术栈

| 层次 | 选型 | 版本 | 为什么选它 |
|---|---|---|---|
| 模型 | `qwen-plus`（开发）/ `qwen-max`（演示） via DashScope | — | OpenAI 兼容端点，换模型只改一个环境变量；免费额度足够开发 |
| 智能体实现 | ModelScope-Agent（`ms-agent`） | 1.7.0 | 作业要求的框架；`ToolBase` 插件机制能把本地工具直接挂给模型 |
| 备用后端 | `openai` SDK + 自管 function calling | 3.65.0 | 依赖最少、调用链透明，框架层出问题时用来定位 |
| 工具层 | 自研 7 个工具（含 Aho-Corasick 多模式匹配） | — | 判定必须由代码做，不能由模型自评；纯本地、零网络、可单测 |
| 前端 | Streamlit | 1.68.0 | 一个脚本出界面，进度条与 Tab 都够用，不写前端也能答辩 |
| 配置 | OmegaConf + python-dotenv | — | `ms-agent` 要求 `DictConfig`；Key 走 `.env`，不入库 |
| 测试 | pytest（62 用例）+ Streamlit `AppTest` | 9.x | 工具/阶段/流水线/界面四层都能离线测，不需要 Key |

---

## 四、环境准备与运行（**最重要的一节**）

### 4.1 环境要求

| 项目 | 要求 |
|---|---|
| Python | 3.10+（本项目实测 3.13.14） |
| 系统 | Windows / macOS / Linux 均可（开发环境 Windows 11，无 GPU 依赖） |
| 网络 | 真实模型需能访问 `dashscope.aliyuncs.com`；**离线演示模式不需要联网** |
| 其他 | 无需数据库、无需 GPU、无需 Docker |

### 4.2 安装

```bash
git clone https://github.com/kangyuxuan001/content-factory.git
cd content-factory

python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

pip install -r requirements.txt
```

> 国内网络装不动时用镜像：`pip install -r requirements.txt -i https://mirrors.aliyun.com/pypi/simple/`

### 4.3 配置

```bash
cp .env.example .env
```

编辑 `.env`，至少填 Key：

```dotenv
DASHSCOPE_API_KEY=sk-你的key
MODEL_NAME=qwen-plus
```

> ⚠️ **不要把真实 key 提交到仓库**。`.env` 已在 `.gitignore` 里，仓库只有 `.env.example`。
> 已经有 Key 可以跳过这一步——**没有 Key 也能跑离线演示**。

### 4.4 运行

**Web 界面（主要入口）**

```bash
streamlit run app.py
```

浏览器自动打开 `http://localhost:8501`。侧边栏「后端」有三档：

| 后端 | 说明 | 需要 Key |
|---|---|---|
| `ModelScope-Agent 框架` | 课程要求的框架，默认 | 需要 |
| `OpenAI 兼容端点` | 自管 function calling，排障用 | 需要 |
| `离线演示` | 不调用模型、不消耗 token | **不需要** |

**命令行跑一遍（不装前端也能验证）**

```bash
python scripts/offline_demo.py                       # 离线，秒级
python scripts/smoke_test.py ms_agent                # 真实模型 + 工具调用链路
```

### 4.5 验证是否跑通

第一步，离线跑通全流程（**不需要 Key**）：

```bash
$ python scripts/offline_demo.py
========================================================================
选题：自媒体内容创作的效率提升
平台：公众号、小红书、抖音　风格：dry　目标：1200 字
========================================================================

【阶段执行】
阶段          状态         耗时  校验
outline     通过        0ms  分论点数=4；最长分论点字数=12；要求=≥3 条，每条 ≤24 字
body        通过        1ms  分段数=4；失败段数=0；单段目标字数=300
quality     通过        0ms  中文字数=1299；句数=68；平均句长=21.1；段落数=4；可疑句数=5
              ! 发现 5 处含具体数字但未交代出处的表述，已标注 [待核实]
title       通过        0ms  候选数=5；最高分=55；推荐标题=从选题到三平台改写，我总结了5个步骤
adapt       通过        3ms  公众号=1547字/达标；小红书=749字/达标；抖音口播=461字/达标
compliance  通过        2ms  总命中数=1；涉及版本数=4
              ! 共发现 1 处敏感词或违规表述，已标注替换建议

【自查报告】
  中文字数 1299　平均句长 21.1　可疑句 5
  敏感词：保证有效 → 建议改为「预期有效」（绝对化承诺）

结果：完成　总耗时 9ms　事件数 12
```

第二步，确认真实模型与工具链路通（**需要 Key**）：

```bash
$ python scripts/smoke_test.py ms_agent
后端      : ms_agent
模型      : qwen-plus
可用工具  : ['topic_hint', 'word_stat', 'title_score', 'platform_spec',
             'fact_scan', 'compliance_scan', 'calculator']

提问: 用 calculator 工具计算 (128*3)/4，只回答结果数字，不要解释。
回答: 96

[OK] 冒烟测试通过：模型成功调用本地工具并返回正确结果
```

日志里能看到完整调用链：模型返回 `tool_name: content_factory---calculator` → 工具回 `{"result": 96.0}` → 模型最终答 `96`。**这一步通了，说明 ms-agent 的插件挂载、工具 schema、Key、端点四件事全对。**

---

## 五、目录结构

```
content-factory/
├── app.py                    # Streamlit 入口：侧边栏参数 + 四 Tab 结果区
├── agents/
│   ├── core.py               # 两个后端实现同一接口（chat / ask_with_tools / available_tools）
│   ├── compat.py             # httpx 与 httpx2 类型不兼容的兼容层（见 6.3）
│   ├── pipeline.py           # 六阶段状态机：重试预算、降级、事件回调
│   ├── types.py              # Job / StageOutput / JobResult / PipelineContext
│   ├── prompts.py            # 提示词模板加载与 {{变量}} 渲染
│   ├── mock.py               # 离线演示用 MockAgent（确定性输出）
│   ├── agent.yaml            # ms-agent 配置（local_dir / tools.plugins / service）
│   └── stages/               # 六个阶段，一个阶段一个文件
│       ├── outline.py  body.py  quality.py  title.py  adapt.py  compliance.py
├── tools/
│   ├── __init__.py           # ToolRegistry + 7 个工具的注册与 schema
│   ├── custom_tool.py        # ToolBase 插件：把 ToolRegistry 挂给 ms-agent
│   ├── writing.py            # word_stat / title_score / fact_scan
│   ├── compliance.py         # Aho-Corasick 自动机 + 敏感词扫描 + 平台规则读取
│   ├── topic.py              # topic_hint / platform_spec
│   └── paths.py              # 项目根目录与 data 目录定位
├── data/
│   ├── platform_specs.json   # 三平台的字数/段落/标签/emoji 硬规则
│   ├── title_rules.json      # 标题评分权重与词表
│   ├── sensitive_words.txt   # 150 条敏感词（原词|建议替换|类别）
│   ├── topics.json           # 10 个内容分类的角度库
│   └── prompts/*.md          # 4 个提示词模板（大纲/正文/标题/改写）
├── scripts/
│   ├── offline_demo.py       # 离线跑全流程并打印各阶段细节
│   └── smoke_test.py         # 真实模型冒烟测试（两种后端都可测）
├── tests/
│   ├── test_tools.py         # 工具层：判定逻辑、AC 自动机、区间去重
│   ├── test_stages.py        # 阶段层：解析兜底、降级、跨平台串味回归
│   ├── test_pipeline.py      # 流水线：重试预算、失败传播、回调安全
│   └── test_app.py           # 界面：AppTest 真跑一遍提交与结果渲染
├── docs/
│   ├── 架构设计.md            # 提交物 2（五层架构、10 步调用链、8 个异常场景）
│   ├── 立项提案.md            # 提交物 1
│   └── AI协作披露.md          # 提交物 5
├── .streamlit/
│   └── config.toml         # 界面主题（主色、字体、侧边栏底色）
├── .env.example
├── requirements.txt
└── README.md
```

---

## 六、使用指南（给用户看）

### 6.1 怎么用

1. 打开界面，在左侧栏选**后端**（第一次用建议先「离线演示」）、**目标平台**、**写作风格**、**目标篇幅**；
2. 在主区输入选题（例如「小团队如何用 AI 工具提升内容产能」），点「开始生成」；
3. 进度条会逐个阶段推进，每完成一个阶段显示状态（通过 / 降级 / 失败）；
4. 结果分四个 Tab：
   - **三平台版本**：每版单独展示，附字数与「是否落在平台区间」的判定；
   - **自查报告**：事实核查（`[待核实]` 句子清单）+ 合规命中（原词、建议替换、类别、出现在哪些版本）；
   - **大纲与标题**：分论点列表 + 标题候选打分表 + 推荐标题；
   - **阶段记录**：每个阶段的状态、耗时、重试次数、校验项与提醒——答辩时这一页最能说明「流程可控」；
5. 底部「导出完整结果（Markdown）」把全部内容存成一个 `.md`。

### 6.2 输入输出示例

| 输入 | 输出 | 备注 |
|---|---|---|
| 选题「自媒体内容创作的效率提升」，三平台，干货型，1200 字 | 4 条分论点 + 1299 字正文 + 3 个平台版本（1547 / 749 / 461 字）+ 5 条标题候选 + 1 处敏感词提示 | 离线模式，总耗时 9ms |
| 同一选题，真实模型 `ms_agent`，三平台 | 完整长文 + 三版改写 + 自查报告 | 实测 213.6s（约 3.5 分钟），约 12 次模型调用 |
| 只选「抖音」，250–600 字 | 一版口播稿（短句、无标题符号、无标签） | 单平台演示约 1 分钟，答辩推荐 |

### 6.3 已知限制

如实写清楚，避免答辩时被问住：

1. **单轮生成，不做多轮改稿**：每次提交是一次独立任务，不能在已有稿件上追问「第二段再短一点」。多轮会话需要引入历史压缩，当前版本没做。
2. **事实自查是启发式规则，不是事实核验**：只判断「句子里有具体数字、且没写来源」，不判断数字对不对。必然有误报（如「半小时」被标）和漏报（陈述性错误数字不会被发现）。设计上宁可多标，交由人判断。
3. **合规词表 150 条，只覆盖文本**：依据公开广告法与平台社区规范整理，**不构成法律意见**；不检查图片、视频、封面文案。
4. **选题角度来自静态库**：`data/topics.json` 是人工整理的角度，不接实时热点榜单；未命中分类时回退到通用角度。
5. **真实模型较慢**：三平台 + 1200 字约 3.5 分钟（12 次调用）。5 分钟答辩预算下，建议单平台或提前录屏；离线模式 13ms。
6. **改写质量取决于模型**：字数偶尔超出平台区间会被判「降级」并在界面上明确标出，不会悄悄放过。
7. **不发布到平台**：只产出文本，没有对接公众号/小红书/抖音的发布接口（也不打算做，涉及账号授权与平台合规）。

---

## 七、二次开发指南

### 7.1 加一个新工具

1. 在 `tools/` 下的模块里写函数，第一个参数固定为 `args: dict`：

```python
def readability(args: Dict[str, Any]) -> Dict[str, Any]:
    """估算文本的阅读难度。

    当需要判断文案是否过于书面化时调用。
    参数：text（字符串，必填）
    """
    ...
```

2. 在 `tools/__init__.py` 的 `build_default_registry()` 里注册：

```python
registry.register(
    readability,
    name="readability",
    description="估算文本阅读难度。当需要判断文案是否过于书面化时调用。",
    parameters={
        "type": "object",
        "properties": {"text": {"type": "string", "description": "要分析的正文"}},
        "required": ["text"],
    },
)
```

3. 重启应用即生效——`ms_agent` 与 `openai_compat` 都从同一个注册表取 schema，不用改两处。

> `description` 决定模型**什么时候**调用它。写清触发条件比写实现更重要，这是工具调不稳时的第一排查点。

### 7.2 加一个新平台

只改数据，不改代码：

1. 在 `data/platform_specs.json` 加一条（`min_len` / `max_len` / `min_paragraphs` / `tag_count` / `allow_emoji` / `sentence_max` / `style` / `structure`）；
2. 在 `agents/types.py` 的 `PLATFORM_NAMES` 加中文名；
3. 前端「目标平台」多选项自动出现，`platform_spec` 工具自动能查，`adapt` 阶段自动多一版。

### 7.3 换智能体后端

侧边栏切换即可，业务代码零改动：

- `ms_agent`：`ModelScope-Agent` 框架，工具通过 `tools/custom_tool.py` 的 `ToolBase` 插件挂载，配置在 `agents/agent.yaml`；
- `openai_compat`：`openai` SDK 直连 OpenAI 兼容端点，自己维护 function calling 循环；
- `mock`：`MockAgent`，只替换「模型回什么」，其余全真跑。

### 7.4 关键配置项

| 配置项 | 说明 | 默认值 |
|---|---|---|
| `DASHSCOPE_API_KEY` | 模型 API Key（真实模型必填） | 无 |
| `MODEL_NAME` | 模型名 | `qwen-plus` |
| `DASHSCOPE_BASE_URL` | OpenAI 兼容端点 | `https://dashscope.aliyuncs.com/compatible-mode/v1` |
| `TEMPERATURE` | 生成温度 | `0.3` |
| `MAX_TOOL_ROUNDS` | 单次问答最多工具轮数 | `6` |
| `MS_AGENT_CONFIG` | `ms-agent` 的 YAML 路径 | `./agents/agent.yaml` |
| `SYSTEM_PROMPT` | 系统提示词（留空则用内置默认） | 空 |
| `DEFAULT_BACKEND` | 界面默认后端：`ms_agent` / `openai_compat` / `mock` | `ms_agent` |

**`agents/agent.yaml` 有四件事必须同时对**，否则工具会静默不加载（这是本项目踩得最深的坑）：

```yaml
local_dir: .
trust_remote_code: true
tools:
  plugins: [tools/custom_tool]
  custom_tool:
    mcp: false
    include: []          # 留空 = 加载插件里所有工具
```

---

## 八、测试

```bash
pytest -v            # 62 个用例，全部离线，不需要 Key
pytest tests/test_app.py -v      # 只跑界面测试（AppTest 真渲染）
```

实测结果：

```
$ pytest tests -q
..............................................................  [100%]
62 passed in 9.13s
```

覆盖范围（每个用例都由一次真实踩坑换来）：

| 文件 | 覆盖什么 |
|---|---|
| `tests/test_tools.py` | 字数口径只算汉字；超长句识别；标题打分（理想长度、平台上限、标题党扣分）；`fact_scan` 标注不破坏段落结构；AC 自动机与朴素匹配交叉验证；「稳赚不赔」区间去重；平台规则读取与未知平台报错 |
| `tests/test_stages.py` | 大纲解析三层兜底（编号行 → 短行 → 空）；标题解析不吃掉开头数字；短文判降级；`[待核实]` 进入下游正文；**改写提示词不出现其它平台名**（跨平台串味回归）；三版本互不相同 |
| `tests/test_pipeline.py` | 六阶段全绿；事件流覆盖每个阶段；回调抛异常不中断生成；阶段失败记 `FAILED` 且主链路继续；正文逐段容错用占位补位；重试预算用尽即停（3 次）；首轮失败次轮成功可恢复；非法输入在构造时拒绝 |
| `tests/test_app.py` | 无 Key 也能打开页面；默认选全三平台；提交后 6 阶段 / 3 版本 / 4 个 Tab 都在；离线模式 5 秒内完成；单平台选择生效；空选题给错误提示而非崩溃 |

---

## 九、AI 协作披露（摘要）

完整版见 [`docs/AI协作披露.md`](docs/AI协作披露.md)，这里只给结论：

- **AI 参与了哪些部分**：项目骨架梳理、六阶段状态机的代码实现与重构、提示词初稿、单元测试用例、部分文档初稿。
- **人做了什么决定**：选题方向、五个交付物的取舍、「流水线而非自主规划」这个核心架构选择、平台规则与敏感词表的整理、所有涉及课程要求与评分点的判断。
- **AI 出过错、怎么发现的**：至少三次真实故障——`httpx` 与 `httpx2` 类型不兼容导致工具完全无法调用；跨平台改写因模板写死平台名导致三版内容串味；`fact_scan` 标注时重建句子把段落换行吃掉。三次都是靠「写测试断言具体行为」发现并修掉的，细节与修复过程记在披露文档里。
- **没有 AI 代劳的部分**：现场演示与答辩、评分点对齐的最终取舍、真实 Key 的申请与额度管理。

---

## 十、参考与致谢

| 来源 | 用途 | 许可证 / 出处 |
|---|---|---|
| ModelScope-Agent (`ms-agent`) | 智能体框架与工具插件机制 | Apache-2.0，阿里云 ModelScope |
| 阿里云 DashScope（百炼） | 模型服务（OpenAI 兼容端点） | 商业 API，按量计费 |
| Aho, A. V. & Corasick, M. J. (1975). *Efficient string matching* | 敏感词多模式匹配算法 | Communications of the ACM, 18(6) |
| 《中华人民共和国广告法》第九条等 | 极限词与绝对化承诺的判定依据 | 公开法律文本 |
| 公众号 / 小红书 / 抖音社区规范 | 平台字数、标签、emoji 等硬规则整理 | 各平台公开文档 |
| Streamlit | Web 界面 | Apache-2.0 |

> 本项目未直接复制他人项目代码；工具层、流水线、阶段实现均为自写，框架只用了 `ms-agent` 的插件接口。

---

**项目成员**：组长 吴良爽（202408384138）、组员 康玉轩（202408384117）、袁伟杰（202408384144）、朱泽宇（202408384155）　**班级**：24 大数据 1 班
**版本**：v1.0　**更新日期**：2026-12-08
