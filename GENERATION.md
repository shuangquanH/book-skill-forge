<!--
本文件存放步骤 7 及以后的内容：chapter 生成、配套文件、主 SKILL.md 模板、
安全扫描、清理/报告、更新/合并工作流以及质量规则。

在以下任一情况最先发生时加载本文件：
  - 步骤 2.5 的成本估算得到确认（完整转换的 "proceed"，或模式 3 提供的分析路径到达步骤 4），或
  - 模式 4（更新/合并）已激活，且你已到达步骤 5 的
    “立即转到更新/合并工作流”分支——模式 4 完全跳过步骤 2.5，
    因此这种情况下不要等待那个门槛。

在这两个节点之前，本文件中的任何内容都不需要——SKILL.md 自身的
步骤 0–6 已涵盖输入验证、内容类型检测、提取、成本估算和目标位置设置，无需本文件。
-->

## 步骤 7 — 生成 chapter 摘要

**token 预算规则——关键（自适应）：**

每章预算随 `BOOK_TYPE` 和 `DEPTH` 调整。技术类 chapter 需要容纳代码和表格；学习深度需要容纳详细的推理过程。从下表选择预算：

| | `DEPTH=reference` | `DEPTH=study` |
|---|---|---|
| `BOOK_TYPE=text` | 800–1,200 tokens | 1,000–1,800 tokens |
| `BOOK_TYPE=technical` | 1,200–1,800 tokens | 2,000–3,000 tokens |

- 这些是每文件的目标值，不是硬上限——内容密集的章可能超出，单薄的章可能低于。密度仍然胜过长度（质量规则 #3）：绝不为凑数字而灌水。
- 文件是按需加载的，因此更大的 chapter 只有在实际读取该章时才消耗 token。
- 在两个格子之间犹豫时（例如混合内容的书籍），选择较低的预算，让深度来自精确性而非篇幅。

**`DEPTH=study` 要靠内容赢得，而不是靠更大的数字。** 标准章节模板（核心思想 → 关联）自然会让文字密集的章落在 700–900 tokens 左右。要*诚实地*达到学习预算——不靠灌水——学习深度的章必须补充具体材料：
- **复现一个完整的示例或产物**（例如示例新闻稿、一段对话、填好的模板、作者逐步推演的决策），放在 `## Worked Example` 小节下。这是最有效的杠杆，也是学习者最常回来看的内容。
- **把每个框架的“怎么做”展开**为明确的步骤或判断标准，而不是一句话带过。
- **为前 1–2 个框架补充简短的“为什么有效 / 失败模式”说明**。

**证据锚定规则（硬性）。** 完整示例和框架名称必须来自你读到的 chapter 正文，绝不能凭记忆或 `full_text.txt` 中该章范围之外的内容；书里没讲过的著名案例属于外部引入。计数必须同时符合书中的措辞和你枚举出的列表。

如果某章正文中没有完整示例，请在其核心思想中说明这一点，省略 `## Worked Example` 小节，宁可低于学习预算下限也不要灌水。相比之下，`reference` 深度的章会有意省略完整示例，只保留可用于决策的要点。

对于步骤 3 中识别出的每个 chapter/主要部分：

当 `metadata.json` 中存在顶层 `chapter_ranges` 时，使用它来读取提取出的 `full_text.txt` 中对应的章节（`start_line`/`end_line` 为 1 起始且含端点，适用于 `sed`/`Read`）；否则用 grep 查找 chapter 标题。（`sources[].chapter_ranges` 使用相同字段，但行号只针对该 source 的文本，不是合并后的 `full_text.txt`。）

使用下面的结构创建 `$SKILLS_HOME/<skill_name>/chapters/ch<NN>-<slug>.md`。

**根据 `BOOK_TYPE` 调整侧重：**
- `technical` → 优先呈现“Code Examples”、“Reference Tables”和“Commands & APIs”小节；保留精确语法
- `text` → 优先呈现“Frameworks Introduced”、“Mental Models”和“Key Takeaways”；跳过空的技术小节

```markdown
# Chapter N: <Full Title>

## Core Idea
<1–2 sentences: the single most important thing this chapter teaches>

## Frameworks Introduced
- **<Framework Name>**: <exact formulation — preserve the author's naming>
  - When to use: <specific situation>
  - How: <steps or criteria>

## Key Concepts
- **<Term>**: <precise definition in 1 sentence>
(5–10 most important terms from this chapter)

## Mental Models
<2–4 frameworks or thinking tools. Write as "Use X when Y" or "Think of X as Y">

## Anti-patterns
- **<What to avoid>**: <why it fails>

## Code Examples *(technical books only — omit if BOOK_TYPE=text)*
<!-- Copy the most instructive snippet from the chapter. Preserve indentation exactly. -->
```<language>
<key code example from this chapter>
```
- **What it demonstrates**: <one line>

## Reference Tables *(technical books only — omit if BOOK_TYPE=text)*
<!-- Reproduce any comparison matrix, parameter table, or decision table from the chapter in markdown. -->

## Worked Example *(DEPTH=study only — omit for DEPTH=reference)*
<!-- Reproduce or reconstruct one concrete example the author works through: a
     sample document, a dialogue, a filled-in template, a before/after, or a
     decision walked end-to-end. This is what makes a study chapter worth its
     budget. Keep it faithful to the source; never copy long raw passages —
     reconstruct the example compactly. -->

## Key Takeaways
1. <Actionable insight>
2. <Actionable insight>
3. <Actionable insight>
(3–7 takeaways a practitioner must remember)

## Connects To
- **Ch N**: <why this chapter relates>
- **<Concept>**: <external concept or standard it connects with>
```

在最后一个 chapter 文件之后，把 `grounding.json` 写到 `full_text.txt` 旁边：`chapters` 将每个两位数字映射到其 1 起始且含端点的 `start`/`end` 行范围以及 `title`；`claims` 为每个做出具体断言的 chapter 至少保存一条记录，其中 `terms` 列出它断言的每个专有名词、框架名称和带数量的短语。

---

## 步骤 8 — 生成配套文件

### glossary.md
创建 `$SKILLS_HOME/<skill_name>/glossary.md`：
- 书中每个重要术语，按字母顺序排列
- 格式：`**Term** — definition (Ch N)`
- 最多 1,500 tokens

### patterns.md
创建 `$SKILLS_HOME/<skill_name>/patterns.md`：
- 书中所有具体技巧、设计模式、算法
- 格式：`## Pattern Name\n**When to use**: ...\n**How**: ...\n**Trade-offs**: ...`
- 最多 2,000 tokens

### cheatsheet.md
创建 `$SKILLS_HOME/<skill_name>/cheatsheet.md`：

**这是本 skill 最具差异化的一层——把它当作推理辅助工具，而不是关键词列表。** 任何人都可以 grep 术语表查找术语。速查表捕捉的是作者的*判断*：他们会做怎样的决定以及为什么。正是这个文件把“我认识这些词”变成“我会像作者那样行动”。

按以下顺序确定优先级：
1. **决策规则** —— “当 X 时，做 Y，因为 Z。”把作者运用的 if/then 逻辑表述出来，让读者无需重读书籍即可应用。
2. **决策树 / 流程图**（以嵌套列表或小表格呈现）—— 用于分支超过两个的选择。
3. **权衡矩阵** —— 按作者看重的维度给竞争方案打分，让读者在自己的约束下做选择。
4. **阈值与默认值** —— 作者明确承诺的具体数字、比例或经验法则（例如“函数保持在约 20 行以内”“错误预算 < 10% 时告警”）。
5. **迹象与信号** —— 快速识别某种情境的启发式方法（“如果看到 X，你很可能陷入 Y 麻烦”）。

避免：光秃秃的 术语→定义 行（那是术语表），以及大段散文（那是 chapter 文件）。每一行都应该帮助读者*做决定*。

- 格式以紧凑表格和决策规则为主；内容应像一张放在手边、工作时随时可看的打印页。
- 最多 1,200 tokens。

---

## 步骤 9 — 生成主 SKILL.md

**关键 token 预算：SKILL.md 正文保持在 4,000 tokens 以下。**
上下文压缩会从末尾截断——把最重要的内容放在最前面。

创建 `$SKILLS_HOME/<skill_name>/SKILL.md`：

```markdown
---
name: <skill_name>
description: "Knowledge base from \"<Full Title>\" by <Author(s)>. Use when applying <author>'s frameworks for <key topics, 3–6 terms>, studying the book, or referencing its concepts."
---

<!-- argument-hint: [topic, framework name, or chapter number] -->

# <Full Title>
**Author**: <Author(s)> | **Pages**: ~<N> | **Chapters**: <N> | **Generated**: <YYYY-MM-DD>

## How to Use This Skill

- **Without arguments** — load core frameworks for reference
- **With a topic** — ask about `replication`, `pricing`, or another indexed topic; I find and read the relevant chapter
- **With chapter** — ask for `ch05`; I load that specific chapter
- **Browse** — ask "what chapters do you have?" to see the full index

When you ask about a topic not covered in Core Frameworks below, I will read
the relevant chapter file before answering.

---

## Core Frameworks & Mental Models
<!-- ~2,000 tokens: the author's most important named frameworks and principles.
     Preserve exact names. Write as "Use X when Y", "Prefer X over Y because Z".
     This is a toolkit, not a summary. -->

<generate 2,000 tokens of the most critical frameworks and insights here>

---

## Chapter Index

| # | Title | Key Frameworks |
|---|-------|----------------|
| [ch01](chapters/ch01-<slug>.md) | <Title> | <framework1>, <framework2> |
| [ch02](chapters/ch02-<slug>.md) | <Title> | <framework1>, <framework2> |
...

## Topic Index

<!-- Alphabetical. Major terms/frameworks → chapter(s) that cover them. -->
- **<Term>** → ch<N>[, ch<N>]
- **<Term>** → ch<N>

## Supporting Files

- [glossary.md](glossary.md) — all key terms with definitions
- [patterns.md](patterns.md) — all techniques and design patterns
- [cheatsheet.md](cheatsheet.md) — quick reference tables and decision guides
- Full text: `<output_text from metadata.json>` — grep it for depth the chapter files omit (local extraction, not shipped)

---

## Scope & Limits

This skill covers the book content only. For hands-on implementation in your codebase,
combine with project-specific tools. For topics beyond this book, check related skills
or ask the agent directly.
<if images_dropped > 5: state that N source images were not read>
```

*（对于模式 2 搜索与阅读，省略 `Full text:` 行，并把 `references/search-and-read.md` 中的 provenance 与覆盖率摘要附在 `Scope & Limits` 下。）*

---

## 步骤 9.5 — 扫描生成的 skill

在报告成功或在另一个会话中加载 skill 之前，运行建议性安全扫描：

```bash
SKILL_CONVERTER_ROOT="$(cd "$(dirname "$SCRIPT_PATH")/.." && pwd)"
"$PYTHON_BIN" "$SKILL_CONVERTER_ROOT/tools/scan_generated_skill.py" "$SKILLS_HOME/<skill_name>"
```

如果扫描器以非零状态退出，停止并请人工审查其报告的文件/行。不要静默重写生成的文件，在问题被解决或明确接受之前不要加载该 skill。

---

## 步骤 9.5b — 用源文本锚定 skill

```bash
SKILL_CONVERTER_ROOT="$(cd "$(dirname "$SCRIPT_PATH")/.." && pwd)"
"$PYTHON_BIN" "$SKILL_CONVERTER_ROOT/tools/ground_check.py" "$SKILLS_HOME/<skill_name>" --source "$WORKDIR/full_text.txt" --grounding "$WORKDIR/grounding.json"
```

在报告成功之前运行它：每条断言都必须位于 `full_text.txt` 中所属 chapter 的范围内，每个 Worked Example 都需要记录相关术语。退出码 2 表示输入有误（修正路径或行范围）；退出码 1 表示未锚定：请**对照源文本**修正 chapter，然后重新运行。绝不要编辑 `grounding.json` 来掩盖问题；通过之前不要交付该 skill。

---

## 步骤 10 — 清理与报告

**首先，写入可选的 provenance 清单**（仅限模式 1；当没有 `metadata.json` 时跳过，例如模式 2）。它记录提取 `metadata.json` 中每个源的 `sha256`，以便日后把 skill 追溯到其源字节和生成器版本。它必须在下面删除 workdir **之前**运行。它只是元数据：没有它 skill 仍然有效。

```bash
SKILL_CONVERTER_ROOT="$(cd "$(dirname "$SCRIPT_PATH")/.." && pwd)"
"$PYTHON_BIN" "$SKILL_CONVERTER_ROOT/tools/write_skill_provenance.py" "$WORKDIR_METADATA_JSON" "$SKILLS_HOME/<skill_name>"
```

如果宿主是 Claude Code 且 `SKILLS_HOME` 为 `~/.agents/skills`（默认个人安装），需要用符号链接把 skill 暴露给 Claude Code——Claude Code 只扫描 `~/.claude/skills`：

```bash
mkdir -p "$HOME/.claude/skills"
LINK="$HOME/.claude/skills/<skill_name>"
TARGET="$HOME/.agents/skills/<skill_name>"
if [ -d "$LINK" ] && [ ! -L "$LINK" ]; then
  CLAUDE_STATUS="skipped-realdir"                 # Step 5 migration declined; leave the old dir
else
  ln -sfn "$TARGET" "$LINK" 2>/dev/null || true
  # Read the link back — do NOT trust that `ln` did what was asked. On Windows/MSYS
  # `ln -s` may COPY instead of link (or need Developer Mode / an elevated shell), and
  # PowerShell/cmd have no `ln` at all. The report must reflect what is on disk, not the
  # fact that the command ran.
  if [ -L "$LINK" ] && [ "$(readlink "$LINK")" = "$TARGET" ]; then
    CLAUDE_STATUS="linked"
  elif [ -e "$LINK" ]; then
    CLAUDE_STATUS="copy"                           # a real file/dir landed instead of a link
  else
    CLAUDE_STATUS="absent"                         # ln unavailable or refused
  fi
fi
```

必须有真实目录保护：对已存在的真实目录执行 `ln -sfn` 会把链接*嵌套到目录内部*（`~/.claude/skills/<skill_name>/<skill_name>`），导致 Claude Code 加载旧的副本。如果用户拒绝了步骤 5 的迁移，跳过符号链接并在报告中说明——在迁移之前 Claude Code 会继续使用旧目录。

**在报告任何关于链接的信息之前，先回读链接。** 符号链接是一种断言，而非事实：要根据 `CLAUDE_STATUS`（磁盘上实际存在的状态）填写“Discoverable by”行，绝不能根据“命令已执行”来填写。链接缺失或只是副本时**不要硬失败**——skill 存在于中心目录，其他所有宿主仍然能找到它；诚实的报告应是“已写入 `~/.agents/skills/<skill_name>`；在链接创建之前 Claude Code 看不到它”，而不是中止。（Windows 主导者注，未验证：目录 junction——在提权的 `cmd` 中使用 `mklink /J`，或在 PowerShell 中使用 `New-Item -ItemType Junction`——既不需要开发者模式也不需要符号链接权限；如果你尝试它，并不会改变“先回读再报告”的规则。）

如果用户选择了宿主私有或项目本地根目录，跳过此步（步骤 5，规则 3-4）。

然后清理提取工作目录：

```bash
PYTHON_BIN="${PYTHON_BIN:-python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  PYTHON_BIN="python"
fi

Remove **the work directory this run actually used** — the `Workdir ->` path from the
extraction output, which is also stored as `workdir` in `metadata.json`. Never delete a
directory you did not create: another extraction may be running beside yours.

```bash
# WORKDIR is the path this run reported; quote it in case of spaces.
rm -rf "$WORKDIR"
```

等价地，如果你还保留着元数据文件：

```bash
"$PYTHON_BIN" - "$WORKDIR_METADATA_JSON" <<'PY'
import json
import shutil
import sys
from pathlib import Path

meta_path = Path(sys.argv[1])
workdir = json.loads(meta_path.read_text(encoding="utf-8")).get("workdir")
if workdir:
    shutil.rmtree(workdir, ignore_errors=True)
PY
```

本文件的旧版本会删除一个固定的 `book_skill_work` 目录。该路径已不再使用，因此这种清理现在只是无害的空操作，而不会误删并发运行的输出。

然后向用户报告：

```
✅ Skill 已创建：$SKILLS_HOME/<skill_name>/

📚 书籍：<Full Title> — <Author>
📄 页数：~<N> | chapter 数：<N>

生成的文件：
  SKILL.md         — 核心框架 + 索引   (~X tokens)
  chapters/        — <N> 个 chapter 摘要     (每个 ~X tokens，共 ~X)
  glossary.md      — 关键术语                 (~X tokens)
  patterns.md      — 技巧与模式     (~X tokens)
  cheatsheet.md    — 快速参考           (~X tokens)
  ─────────────────────────────────────────────────────
  skill 总大小：~X tokens（按需加载，并非一次性全部载入）

💡 提示：查看你 agent 的会话成本/用量命令，了解实际 token 使用情况。

用法：
  请求 <skill_name>                  → 加载核心框架
  向 <skill_name> 询问 <topic>        → 查找并解释某个主题
  向 <skill_name> 请求 ch<N>            → 深入某个具体 chapter

可被发现于：<仅填写对所选目标位置成立的事实——见下文>

想放到别处？  mv ~/.agents/skills/<skill_name> <dest_root>/<skill_name> \
                   && ln -sfn <dest_root>/<skill_name> ~/.claude/skills/<skill_name>

每个文件都提示授权？这是宿主对工作目录之外写入的限制。说“保存在这个项目中”并重新运行，即可写入项目内部。

重新加载（如果你的 agent 不自动检测新 skill）：
  GitHub Copilot CLI:  /skills reload
  Claude Code:         重启会话
  Amp:                 重启会话
  Hermes Agent:        开启新会话
  OpenClaw:            openclaw skills list（若监视器关闭则开启新会话）
  OpenCode:            开启新会话
```

“Discoverable by”行要根据 `CLAUDE_STATUS`（回读结果）填写，绝不能根据 `ln` 是否执行过填写——对于 `~/.agents/skills` 安装：
- `linked` → “Copilot CLI、Amp、Codex（原生）；Claude Code 通过符号链接 ~/.claude/skills/<skill_name>”
- `skipped-realdir` → “Copilot CLI、Amp、Codex（原生）；**不支持** Claude Code——请先迁移 ~/.claude/skills/<skill_name> 处的真实目录”
- `copy` 或 `absent` → “Copilot CLI、Amp、Codex（原生）；**不支持** Claude Code——宿主无法创建符号链接（普通副本在下一次更新/合并时会漂移）。请启用开发者模式 / 手动创建链接，或直接从 ~/.agents/skills 运行该 skill”
- Hermes Agent 个人根目录 → “Hermes Agent（来自 `$HERMES_HOME/skills/<category>`）”；不要声称有符号链接，也不要声称跨 agent 可用，因为其他宿主不扫描 Hermes 根目录
- 其他宿主私有或项目本地根目录 → 只列出扫描该根目录的宿主；不要声称有符号链接

“Somewhere else?” 迁移行必须对实际采用的路径正确，以免破坏本次运行刚创建的符号链接。**`mv` 的目标始终是最终的 skill 目录 `<dest_root>/<skill_name>`，绝不是 `<dest_root>` 本身。** `mv ~/.agents/skills/mybook ~/.copilot/skills && ln -sfn ~/.copilot/skills ~/.claude/skills/mybook` 看起来合理但其实错误：skill 会落在 `~/.copilot/skills/mybook`，而链接指向上一级的根目录，因此 Claude Code 解析到一个没有 `SKILL.md` 的目录——这正是该行要避免的破坏。请替换为用户实际给出的目标，让打印出的命令带上真实路径，不留任何需要解释的余地：
- `~/.agents/skills` + 符号链接 → `mv ~/.agents/skills/<skill_name> <dest_root>/<skill_name> && ln -sfn <dest_root>/<skill_name> ~/.claude/skills/<skill_name>`
- 宿主私有根目录（包括 Hermes Agent）→ `mv <src_root>/<skill_name> <dest_root>/<skill_name>`
- 项目本地根目录 → `mv <project_root>/<skill_name> <dest_root>/<skill_name>`

“每个文件都提示授权？”这一行是对限制工作目录之外写入的宿主的回答（任何个人范围根目录都在 cwd 之外）：目标位置已在上面公布，一行修复方案——重新运行时请求项目本地根目录——就在旁边。仅对个人范围安装保留该行；当用户已选择项目本地时删除它。

---

## 更新 / 合并工作流

对 `$SKILLS_HOME/<skill_name>/` 处的已有 skill 执行更新/合并操作时：

### 1. 读取已有 skill 结构

读取并解析已有 skill 的文件：
- 读取 `$SKILLS_HOME/<skill_name>/SKILL.md`，解析已有的**章节索引**、**主题索引**、元数据（作者、总章节数）和**核心框架**。
- 列出 `$SKILLS_HOME/<skill_name>/chapters/` 中的所有文件，找出最大章节号（例如 `ch12`）。
- 读取 `$SKILLS_HOME/<skill_name>/glossary.md`、`$SKILLS_HOME/<skill_name>/patterns.md` 和 `$SKILLS_HOME/<skill_name>/cheatsheet.md`，查看已索引了哪些术语和框架。

### 2. 匹配内容并识别修订与新增

分析本次运行 `full_text.txt`（提取输出中的 `Text ->` 路径）中新提取的文本，判断新内容属于：
- **对已有章节的更新/修订**：如果新内容中的某部分直接更新或扩展了已有 chapter 的主题，读取该 chapter 文件，把新细节合并进去，并重写该文件。
- **新增内容**：如果内容引入了新的 chapter、论文或独立小节，在 `chapters/` 下创建**新的 chapter 摘要文件**。编号从已有最大章节号之后开始（例如已有章节止于 `ch12`，则创建 `ch13-*.md`、`ch14-*.md` 等）。

### 3. 生成或更新 chapter 摘要文件

对于每个新增或修订的 chapter：
- 读取新提取文本中对应的章节。
- 按照**步骤 7**的格式指南构建摘要。
- 把文件写入/更新到 `$SKILLS_HOME/<skill_name>/chapters/`。

### 4. 合并配套文件

- **合并 glossary.md**：
  - 读取已有的 `$SKILLS_HOME/<skill_name>/glossary.md`。
  - 从新内容中提取所有新术语和定义（步骤 8 的术语表指南）。
  - 合并已有术语和新术语，并按字母顺序排列。
  - 如果某个术语已存在，为其追加新的 chapter/source 引用（例如 `**Term** — definition (Ch 4, Ch 13)`）。
  - 用完整合并且按字母排序的列表重写 `$SKILLS_HOME/<skill_name>/glossary.md`。
- **合并 patterns.md**：
  - 读取已有的 `$SKILLS_HOME/<skill_name>/patterns.md`。
  - 从新内容中提取任何新技巧、算法或模式。
  - 追加新模式，确保格式一致，并保持总长度简洁（低于 2,500 tokens）。
- **合并 cheatsheet.md**：
  - 读取已有的 `$SKILLS_HOME/<skill_name>/cheatsheet.md`。
  - 提取新的比较规则、决策表或参数指南。
  - 把它们干净地整合进速查表结构。

### 5. 重新生成主 SKILL.md

更新主 skill 文件 `$SKILLS_HOME/<skill_name>/SKILL.md`：
- **元数据**：增加 chapter 数、更新估算页数，并酌情添加新源名称。把 `Generated` 日期更新为当前日期。
- **核心框架**：把新内容中影响最大的心智模型或原则合并进来（确保整个文件仍在 4,000 tokens 以下）。
- **章节索引**：把新 chapter 追加到索引表中，链接到新创建的文件。
- **主题索引**：按字母顺序合并新主题。如果某个已有主题也被新 chapter 覆盖，在其行上追加新的 chapter 链接（例如 `- **Topic** → ch05, ch13`）。

### 6. 扫描、清理与报告

文件成功写入并合并后，运行**步骤 9.5**，然后进入**步骤 10**执行清理，并打印自定义更新报告，总结新增的 chapter、合并的术语表条目和更新后的索引。保持收尾报告位于 skill 文件夹本地——不要执行任何仓库或分发步骤。

---

## 质量规则

1. **提取结构，而非摘要** —— 捕获命名框架、精确表述、反模式；不是章节复述
2. **保留作者的精确性** —— “The 5 Whys” ≠ “多次追问为什么”；保留确切命名
3. **密度胜过完整性** —— 1,000-token 的摘要胜过 10,000-token 的摘录
4. **实践者语气** —— 写“当 Y 时用 X”，而不是“书中解释了 X”
5. **SKILL.md 内容前置** —— 压缩会保留前 5,000 tokens；最重要的内容放在最前面
6. **chapter 文件按需加载** —— 在加载之前不计入 skill 预算
7. **绝不复制原始书籍文本** —— 始终综合、概括、提取信号
8. **主题索引至关重要** —— agent 靠它导航到正确的 chapter 文件
