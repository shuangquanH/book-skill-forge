---
name: book-skill-forge
display_name: 书籍转技能
display_name_en: Book to Skill Forge
description: 将书籍与文档转换为结构化 agent skill；支持本地 PDF/EPUB/DOCX/HTML/TXT/RTF/MOBI 文件以及远程 MCP 书搜，提取框架、心智模型、原则、技巧与反模式。当用户想把书籍或文档转成可供 agent 按需加载的技能时使用。
description_zh: 将书籍与文档转换为结构化 agent skill；支持本地 PDF/EPUB/DOCX/HTML/TXT/RTF/MOBI 文件以及远程 MCP 书搜，提取框架、心智模型、原则、技巧与反模式。当用户想把书籍或文档转成可供 agent 按需加载的技能时使用。
description_en: Converts books and documents into structured agent skills from local files (PDF, EPUB, DOCX, HTML, TXT, RTF, MOBI) and remote MCP book search, extracting frameworks, mental models, principles, techniques, and anti-patterns. Use when turning a book or document into an on-demand skill for an agent.
version: 1.0.1
author: shuangquanH
---

<!--
跨 agent 说明（仅作信息参考，宿主 agent 会忽略）：
  - 有意省略 `allowed-tools`，以保持 agent 中立：Copilot CLI 使用
    `shell`/MCP 服务器名称，Claude 使用 `Bash`/`Read`/`Write`/`Glob`/`Grep`，Amp
    增加 `shell_command`。本 skill 需要 shell（用于运行 extract.py）以及文件
    读写权限——各宿主会在首次使用时请求这些权限。
  - 参数提示：<path-to-document-folder-or-glob>... [skill-name-slug] | search <query>
-->

# 书籍转技能转换器

通过提取结构——而非生成摘要——把书面知识转化为可操作的 agent skill。

## 理念

书籍中凝结着多年积累的专业知识：框架、原则与技巧。本 skill 把这些知识提取为一种格式，供 GitHub Copilot CLI、Amp、Claude Code、Hermes Agent、OpenCode、OpenClaw 或其他兼容 agent 反复利用。
**提取结构，而非摘要。** skill 不是读书报告，而是一套工具箱，包含：
- 命名框架（有明确应用场景的心智模型）
- 可操作原则（指导决策的规则）
- 技巧（分步方法）
- 反模式（应当避免的做法及其原因）
- 语气校准（作者如何思考与表达）

**保留作者的精确表述。** 框架往往有特定名称，这自有原因。“The 5 Whys”不能与“多次追问为什么”互换。要捕获确切的表述形式。

**分层控制深度。** 简单的书 → 简单的 skill。包含 10 个以上框架的复杂书籍 → 带参考文件和按需 chapter 的 skill。

---

## 运行模式

本地路径（输入模式 1，默认——无需 MCP）与远程搜索（输入模式 2，MCP 辅助）。根据用户请求路由：

### 1. 完整转换（默认）
**触发条件：** 用户提供一个或多个文档/目录/glob 路径，且无特殊指令
**动作：** 执行以下所有步骤（步骤 0–9）
**输出：** 完整 skill，包含 SKILL.md、chapters/、术语表、模式清单、速查表

### 2. 仅分析
**触发条件：** 用户说“分析”“只提取”或“我想先看一下再生成”
**动作：** 执行步骤 0–3，然后生成结构化提取报告（找到的框架、原则、技巧）。到此停止——不要生成 skill 文件。
**输出：** 供用户审阅的分析报告

### 3. 基于已有分析生成
**触发条件：** 用户已有分析笔记，或此前运行过“仅分析”
**动作：** 跳过步骤 0–3，以提供的分析作为输入，执行步骤 4–9
**输出：** 由提供的分析生成的 skill 文件

### 4. 更新 / 合并（已有 skill）
**触发条件：** 用户提供新的源路径，并表示希望更新已有 skill（可以指向已有 skill 目录、提供 `SKILLS_HOME` 中已存在的 skill slug，或明确要求更新）。
**动作：** 执行步骤 0（范围外检查）、步骤 1（校验输入）、步骤 1.5（识别书籍类型）和步骤 2（提取新文件）。然后跳到步骤 5（识别/检测已有 skill 路径），运行**更新 / 合并工作流**，把新内容合并进已有 skill 文件。
**输出：** 更新后的已有 skill，包含新增/修订的 chapter 摘要以及合并后的索引/术语表。

### 5. 搜索与阅读（输入模式 2 — MCP）
**触发条件：** `/book-skill-forge search <query>`（或当 MCP provider 可用时，用户要求远程搜索/查找书籍）
**动作：** 在步骤 0 检查 MCP 可用性，然后仅在触发模式 2 搜索与阅读时读取 `references/search-and-read.md`，并遵循其中的增量 MCP 工作流（MCP 发现、确认、增量 chapter 综合、步骤 8–10）。
**输出：** 同样的 skill 布局（`SKILL.md`、`chapters/`、`glossary.md`、`patterns.md`、`cheatsheet.md`），但不保存完整的原始书籍文件。

---

## Skill 存放位置

本转换器可在多种 skill 系统中运行。查找本转换器的辅助脚本或写入生成的书籍 skill 时，请按以下顺序优先选择位置：

1. GitHub Copilot CLI 个人 skills：`~/.copilot/skills/`
2. 跨 agent 个人 skills（Copilot、Amp、Codex；OpenClaw 使用默认状态时）：`~/.agents/skills/`
3. Claude Code 个人 skills：`~/.claude/skills/`
4. 项目本地 Copilot skills：`.github/skills/`
5. 项目本地 Claude skills：`.claude/skills/`
6. 项目本地 Amp / Copilot / OpenClaw skills：`.agents/skills/`
7. Amp 全局 skills：`~/.config/agents/skills/`
8. Amp 旧版全局 skills：`~/.config/amp/skills/`
9. Hermes Agent 个人 skills：`$HERMES_HOME/skills/`（默认为 `~/.hermes/skills/`）
10. Hermes Agent 项目 skills：`.hermes/skills/` 或 `.agents/skills/`
11. OpenClaw 个人 skills：`${OPENCLAW_STATE_DIR:-~/.openclaw}/skills/`（活动状态；`~/.agents/skills/` 仅在默认状态下共享）
12. OpenClaw 项目 skills：`.agents/skills/` 或 `skills/`
11. OpenCode 个人 skills：`~/.config/opencode/skills/` 或 `~/.agents/skills/`
12. OpenCode 项目 skills：`.opencode/skills/` 或 `.agents/skills/`

对于**生成的**书籍 skill，优先使用用户级跨 agent 根目录 `~/.agents/skills/`——一份实体副本即可服务各跨 agent 宿主以及使用默认状态的 OpenClaw。Copilot CLI 与 Amp 原生发现该目录；Claude Code 需要一个从 `~/.claude/skills/<skill_name>` 指向它的符号链接（在步骤 10 创建，规则见步骤 5）。仅当用户明确要求时，才选择宿主私有或项目本地根目录。`BOOK_TO_SKILL_SCOPE=project` 或 `personal` 可以让自动化脚本明确该选择；不要仅仅因为两种范围都可用就强制询问范围问题。

---

## 步骤 0 — 范围外检查

如果没有提供参数（或提供 `help`），请清晰地呈现两条路径（面向用户的回复中避免使用内部的“模式 1/模式 2”标签），并询问要转换什么：
> “请选择开始方式：
> 1. **本地书籍或文件夹** *（现在即可使用——PDF、EPUB、DOCX、TXT、MD、HTML、RTF、MOBI/AZW）*：`/book-skill-forge ~/books/pro-git.pdf`
> 2. **通过 MCP 搜索与阅读** *（状态：`<connected: provider | not configured — run search to set up or query>`）*：`/book-skill-forge search "Pro Git"`
>
> 请回复文件路径、搜索关键词，或 `install mcp` 以配置搜索与阅读。”

在整个工作流中：
- **模式 2（搜索与阅读）路由：** 如果请求了 `search`（无论是否带 `<query>`）、`install mcp`，或在没有本地路径的情况下要求远程查书，请检查宿主 agent 的工具集中是否暴露了书籍 MCP provider（`libgen-mcp` 或某个配置了书籍搜索与阅读工具的 provider）：
  - **MCP 不可用（或请求了 `install mcp`）：** 停止，不要打印一个空洞的错误；说明搜索与阅读需要书籍 MCP 服务器（`libgen-mcp` 或类似服务），并给出两个清晰选项：*（1）* **现在设置 `libgen-mcp`** ——请求用户明确确认，确认后读取 `references/search-and-read.md` 的 `## Setup` 章节，为当前宿主安全地安装/注册它（不得覆盖已有 MCP 服务器，也不得未经同意就继续），或者 *（2）* **现在转换本地文件**（模式 1：`/book-skill-forge ~/books/pro-git.pdf`）。
  - **MCP 可用但缺少关键词：** 询问 `"What book, author, ISBN, or DOI should I search for? (e.g. Pro Git or Think Python)"`——不要把裸的 `/book-skill-forge search` 当作错误。
  - **MCP 可用且带关键词：** 仅在触发模式 2 搜索与阅读时读取 `references/search-and-read.md`，并遵循它，而不是执行本地步骤 1–3。
- **先解析目标根目录。** 在查找已有 skill 之前，先确定本次运行会写到哪里：按照步骤 5 的表格与选择规则，确定用户宿主对应的个人根目录或项目本地根目录——项目本地请求使用其项目本地根目录，绝不使用个人根目录。下文中的“已解析根目录”即指该目标位置。
- 识别输入路径以及可选的 skill slug。
- 如果最后一个参数不是存在或能匹配到文件的文件、文件夹或 glob，且看起来像 skill slug（例如小写连字符、字母数字组合），则将其视为 `SKILL_NAME`。
- 将所有其他参数视为 `INPUT_PATHS` 列表。
- 如果任一输入路径是已有 skill 目录（包含 `SKILL.md` 和 `chapters/` 子文件夹），或 `SKILL_NAME` 与已解析根目录中某个已有 skill slug 匹配，则将本次运行标记为**更新/合并**操作（模式 4）。
- **重跑防护。** 在开始完整转换的提取之前，按步骤 5 的命名规则推导拟用的 skill slug——作者-概念形式、按书名形式，以及用户给出的任何 `SKILL_NAME`——并在已解析根目录中检查是否存在匹配项。若匹配，停止并询问用户：“`<skill-name>` 已存在。请选择：(1) 更新/合并（模式 4），(2) 确认已有 skill 完整后停止，或 (3) 强制完整重新生成。”在用户选择之前不要重新提取。若是在中断运行（网络中断、重放或继续的对话）后恢复上下文，则复用该运行报告的提取工作目录（其输出中的 `Workdir ->`，或你在 `BOOK_SKILL_WORKDIR` 中设置的路径），**但前提是**它仍然完好且仍与当前输入和选项匹配——目录存在、`metadata.json` 可读、其中列出的 `sources` 与当前待转换文件在**文件名和内容指纹**上一一对应（提取器会在 `metadata.json` 中为每个 source 记录 `sha256`；需重新计算每个文件当前的指纹并要求完全匹配——`book_to_skill/utils.py` 中的 `reuse_is_safe()` 是该检查的可执行形式），且其中记录的 `extraction_mode` 与本次运行使用的模式一致（步骤 2 的“确认提取的是你要的文档”规则）。如果目录缺失（临时清理）、`metadata.json` 丢失、source 不再匹配（文件名不同或内容指纹改变）、记录的元数据中某个 source 没有 `sha256`（在指纹机制出现之前记录，无法确认新鲜度），或模式不同，请如实说明并重新开始提取，而不是续跑。有疑问时，先询问用户再丢弃或续跑。

---

## 步骤 1 — 校验输入

确认 `INPUT_PATHS` 中至少有一个受支持的文件、目录或 glob 模式。
对于目录和 glob，展开它们以查找匹配的受支持文件（`.pdf`、`.epub`、`.docx`、`.txt`、`.md`、`.markdown`、`.rst`、`.adoc`、`.html`、`.htm`、`.rtf`、`.mobi`、`.azw`、`.azw3`）。

如果找不到受支持的文件，请带上清晰的错误信息停止。

---

## 步骤 1.5 — 识别内容类型

在提取之前，询问用户：

> “这些源文件内容属于哪种类型？这有助于我选择最佳的提取方法。
>
> 1. **技术类** —— 包含代码块、表格、公式、图示（例如编程书籍、学术论文、架构指南）
> 2. **文字密集型** —— 主要是散文，表格/代码很少或没有（例如管理、效率提升、叙事类非虚构作品）
> 3. **不确定** —— 我会使用快速方法，并在质量似乎受限时提醒你”

将答案保存为 `BOOK_TYPE`：
- 选项 1 → `BOOK_TYPE=technical`
- 选项 2 → `BOOK_TYPE=text`
- 选项 3 → `BOOK_TYPE=text`

**如果 `BOOK_TYPE=technical`**，在继续之前告知用户：
> “📐 已选择技术模式——PDF 会尝试使用 Docling 进行布局感知提取。EPUB 和其他格式使用现有的文本提取器；代码、表格和公式可能会丢失结构。请查看 metadata.json 中每个 source 的 `extraction_method` 和 `fallback_reason`，了解实际采用的提取路径。”

**如果 `BOOK_TYPE=text`**，告知：
> “📄 已选择文字模式——为每种文件类型使用最快的合适提取器。纯文本/Markdown/HTML 通常几秒内即可就绪；PDF 在可用时使用 pdftotext。”

---

## 步骤 2 — 从源文档提取文本

运行提取脚本，并传入输入路径：

```bash
SCRIPT_PATH=""
HERMES_HOME_RESOLVED="${HERMES_HOME:-$HOME/.hermes}"
OPENCLAW_STATE_DIR_RESOLVED="${OPENCLAW_STATE_DIR:-$HOME/.openclaw}"
PROJECT_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || true)"
HERMES_PROJECT_TRUSTED=false
if [ -n "$PROJECT_ROOT" ] && [ "${HERMES_AGENT:-}" = true ] && \
  command -v hermes >/dev/null 2>&1 && \
  command -v python3 >/dev/null 2>&1 && \
  hermes config get skills.trusted_project_dirs --json 2>/dev/null | PROJECT_ROOT="$PROJECT_ROOT" python3 -c 'import json, os, pathlib, sys; root=pathlib.Path(os.environ["PROJECT_ROOT"]).resolve(); sys.exit(not any(pathlib.Path(p).expanduser().resolve() == root for p in json.load(sys.stdin)))' 2>/dev/null
then
  HERMES_PROJECT_TRUSTED=true
fi

CANDIDATES=(
  "$HOME/.copilot/skills/book-skill-forge/scripts/extract.py"
  "$HOME/.agents/skills/book-skill-forge/scripts/extract.py"
  "$HOME/.claude/skills/book-skill-forge/scripts/extract.py"
  "${OPENCLAW_STATE_DIR_RESOLVED}/skills/book-skill-forge/scripts/extract.py"
  "${OPENCLAW_STATE_DIR_RESOLVED}/skills"/*/book-skill-forge/scripts/extract.py
  "${OPENCLAW_STATE_DIR_RESOLVED}/skills"/*/*/book-skill-forge/scripts/extract.py
  "${OPENCLAW_STATE_DIR_RESOLVED}/skills"/*/*/*/book-skill-forge/scripts/extract.py
  "${OPENCLAW_STATE_DIR_RESOLVED}/skills"/*/*/*/*/book-skill-forge/scripts/extract.py
  "${OPENCLAW_STATE_DIR_RESOLVED}/skills"/*/*/*/*/*/book-skill-forge/scripts/extract.py
  "${OPENCLAW_STATE_DIR_RESOLVED}/skills"/*/*/*/*/*/*/book-skill-forge/scripts/extract.py
  "$HOME/.config/opencode/skills/book-skill-forge/scripts/extract.py"
  "$HERMES_HOME_RESOLVED/skills/book-skill-forge/scripts/extract.py"
  "$HERMES_HOME_RESOLVED"/skills/*/book-skill-forge/scripts/extract.py
)
if [ "${HERMES_AGENT:-}" != true ]; then
  # Project-local roots are resolved against the git worktree, not the current
  # directory: an agent can be invoked from anywhere inside the project (e.g.
  # `src/nested`) and these roots still have to be found — that is how OpenCode
  # and the other hosts discover project skills. The CWD-relative forms are kept
  # so the probe also works outside a git repository.
  if [ -n "$PROJECT_ROOT" ]; then
    CANDIDATES+=(
      "$PROJECT_ROOT/.github/skills/book-skill-forge/scripts/extract.py"
      "$PROJECT_ROOT/.claude/skills/book-skill-forge/scripts/extract.py"
      "$PROJECT_ROOT/.agents/skills/book-skill-forge/scripts/extract.py"
      "$PROJECT_ROOT/.opencode/skills/book-skill-forge/scripts/extract.py"
    )
  fi
  CANDIDATES+=(
    ".github/skills/book-skill-forge/scripts/extract.py"
    ".claude/skills/book-skill-forge/scripts/extract.py"
    ".agents/skills/book-skill-forge/scripts/extract.py"
    "skills/book-skill-forge/scripts/extract.py"
    "skills"/*/book-skill-forge/scripts/extract.py
    "skills"/*/*/book-skill-forge/scripts/extract.py
    "skills"/*/*/*/book-skill-forge/scripts/extract.py
    "skills"/*/*/*/*/book-skill-forge/scripts/extract.py
    "skills"/*/*/*/*/*/book-skill-forge/scripts/extract.py
    "skills"/*/*/*/*/*/*/book-skill-forge/scripts/extract.py
    ".opencode/skills/book-skill-forge/scripts/extract.py"
  )
  if [ -n "$PROJECT_ROOT" ]; then
    CANDIDATES+=(
      "$PROJECT_ROOT/skills/book-skill-forge/scripts/extract.py"
      "$PROJECT_ROOT/skills"/*/book-skill-forge/scripts/extract.py
      "$PROJECT_ROOT/skills"/*/*/book-skill-forge/scripts/extract.py
      "$PROJECT_ROOT/skills"/*/*/*/book-skill-forge/scripts/extract.py
      "$PROJECT_ROOT/skills"/*/*/*/*/book-skill-forge/scripts/extract.py
      "$PROJECT_ROOT/skills"/*/*/*/*/*/book-skill-forge/scripts/extract.py
      "$PROJECT_ROOT/skills"/*/*/*/*/*/*/book-skill-forge/scripts/extract.py
    )
  fi
fi
CANDIDATES+=(
  "$HOME/.config/agents/skills/book-skill-forge/scripts/extract.py"
  "$HOME/.config/amp/skills/book-skill-forge/scripts/extract.py"
)
if [ "$HERMES_PROJECT_TRUSTED" = true ]; then
  CANDIDATES=(
    "$PROJECT_ROOT/.hermes/skills/book-skill-forge/scripts/extract.py"
    "$PROJECT_ROOT/.hermes/skills"/*/book-skill-forge/scripts/extract.py
    "$PROJECT_ROOT/.agents/skills/book-skill-forge/scripts/extract.py"
    "$PROJECT_ROOT/.agents/skills"/*/book-skill-forge/scripts/extract.py
    "${CANDIDATES[@]}"
  )
fi
for candidate in "${CANDIDATES[@]}"
do
  if [ -f "$candidate" ]; then
    SCRIPT_PATH="$candidate"
    break
  fi
done

if [ -z "$SCRIPT_PATH" ]; then
  echo "Could not find scripts/extract.py for book-skill-forge" >&2
  exit 1
fi

PYTHON_BIN="${PYTHON_BIN:-python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  PYTHON_BIN="python"
fi

"$PYTHON_BIN" "$SCRIPT_PATH" $INPUT_PATHS --mode <BOOK_TYPE> --install-missing ask
```

提取之前，脚本会检查检测到的格式所需的可选 Python 包。如果缺少更好的提取器，它会向用户提示可用的回退方案。非交互会话默认使用回退方案，除非明确将安装模式设为 `yes`。

**提示——预检环境：** 运行 `"$PYTHON_BIN" "$SCRIPT_PATH" --check` 可以打印每种格式已安装提取器的报告以及安装所缺依赖的确切命令，而不会处理任何文件。当用户报告配置或质量问题时很有用。

这会创建一个**每次运行独立**的工作目录——默认为 `<tempdir>/book_skill_work-<pid>/`，或完全是你在 `BOOK_SKILL_WORKDIR` 中设置的路径——其中包含：
- `full_text.txt` —— 所有源的合并提取文本，带有清晰的视觉分隔边界。
- `metadata.json` —— 总体合并大小、词数、页数、token 数、丢弃的 EPUB 和 PDF 图片数、解析出的 `workdir`，以及每个已处理 `sources` 的详细列表。

运行完成时会打印全部三个路径（`Workdir ->`、`Text ->`、`Meta ->`）。**请从该输出（或 `metadata.json` 自身的 `workdir` 字段）获取路径，不要假设固定位置**——目录名每次运行都不同，这样同一台机器上的并发提取才不会互相覆盖结果。

读取该次运行的 `metadata.json` 以检查结果。

在生成任何内容之前，**务必确认提取出的就是你想要的文档**：检查 `metadata.json` 中的 `filename` / `source_file`，或 `full_text.txt` 首行的 `SOURCE:` 头。如果你在等待后台运行，请等待*它自己*的工作目录——轮询一个共享路径可能会拿到另一次运行的输出。

---

## 步骤 2.5 — 预检成本估算

读取本次运行的 `metadata.json`（提取输出中的 `Meta ->` 路径），并在**进行任何生成之前**向用户呈现估算：

```
📖 检测到的源：<total_sources> 个源
<从 sources 元数据列表中逐项列出每个源的文件名和格式>
<如果 images_dropped > 5：警告有 N 张源图片未被读取>
📄 合并页数/章节数：~<N> | 词数：~<N> | token 总数：~<N>K

💰 预计 token 成本（完整转换 / 更新）：
   输入（读取 + 提示词）：~<N>K tokens
   输出（生成/更新的 skill 文件）：~<N>K tokens
   总计：~<N>K tokens

   成本：将上面的 token 数乘以你当前模型每 1M token 的输入/输出费率（价格和模型名称经常变化——不要硬编码；引用当天费率并标注为估算）。

   ⏱ 预计时间：~<N> 分钟

📁 将要生成/更新的文件：
   SKILL.md + chapter 文件 + 术语表 + 模式清单 + 速查表

➡ 是否继续完整转换 / 更新？（或输入 "analyze only" 先预览）
```

**估算方法：**
- 输入 token ≈ metadata 中的 `estimated_tokens` × 1.3（每轮 chapter 的提示词开销）
- 输出 token ≈ chapter 数 × 每章预算 + 4,000（SKILL.md）+ 4,500（术语表 + 模式清单 + 速查表）
  - 每章预算按 `BOOK_TYPE` 取中值（`DEPTH` 在步骤 4 才决定，届时可能上调）：`text` ≈ 1,000，`technical` ≈ 1,800。如果用户已指明是仅参考还是深入学习，请使用步骤 7 矩阵中对应的行。
- 成本：报告 token 数，并乘以用户当前每 1M token 的输入/输出费率。不要硬编码美元金额——模型名称和价格会变；如果要展示，请标注为估算并注明日期。

在继续之前等待用户确认。如果用户说“analyze only”，切换到模式 2。

---

## 步骤 2.6 — 针对大书的 REPL 式访问（> 50k tokens）

借鉴递归语言模型（RLM）范式：把 `full_text.txt` 当作可查询的语料库，而不是一次读完的文件。把整个文件加载进上下文会烧掉你后面生成时需要的预算。

对于超过约 50k tokens 的书籍，优先使用程序化探针，而不是无边界的 `Read(full_text.txt)`：

```bash
# Size check before any Read
wc -w "$FULL_TEXT_PATH"

# Find chapter offsets without loading the whole file
grep -n -E "^\s*(Chapter|CHAPTER)\s+[0-9]+" "$FULL_TEXT_PATH" | head -40

# Pull only the chapter you need (lines start..end inclusive)
sed -n '<start>,<end>p' "$FULL_TEXT_PATH"

# Verify a framework is actually mentioned before claiming it in SKILL.md
grep -c -i "westrum\|dora" "$FULL_TEXT_PATH"

# Targeted Read with offset/limit avoids dumping the full file
# Read(file_path=full_text.txt, offset=<line>, limit=<lines>)
```

在步骤 3（结构分析）、步骤 7（逐章摘要）和步骤 8（术语表 / 模式提取）中使用这种方法。对于低于 50k tokens 的书籍，单次 `Read` 即可。

为什么重要：一本 200 页的书约有 75k tokens。每章重读一次（28 轮）会花费约 2M 输入 token；用 grep + sed 只拉取相关片段，可让生成成本与输出量成正比，而不是与源文本量成正比。

---

## 步骤 3 — 分析书籍结构

读取提取出的 `full_text.txt` 的前 8,000 个字符，以识别：
- 书的**标题**和**作者**
- **chapter 结构**（寻找“Chapter N”、“PART I”、编号标题、目录）
- **核心主题**和学科领域
- chapter 的大致数量

然后如果存在目录章节，读取它来映射所有 chapter。

**如果模式是“仅分析”：** 现在生成提取报告并停止。结构如下：
```
## 提取报告 — <Title>

### 作者的核心框架
- **<Framework Name>**：<它是什么以及何时使用>

### 关键原则
- <Principle>：<可操作的规则>

### 技巧与方法
- <Technique>：<分步做法或操作指南>

### 反模式
- <What to avoid>：<原因>

### 建议的 skill 名称
`{author-lastname}-{core-concept}` ——例如 `cialdini-influence`

### 检测到的 chapter
| # | 标题 | 主要框架 |
```

---

## 步骤 4 — 询问用途（仅限完整转换）

在生成之前，询问用户：

> “你希望这个 skill 帮你做什么？（可多选）
> 1. 在工作时应用作者的框架
> 2. 用作者的心智模型思考
> 3. 查阅特定 chapter 和概念
> 4. 以上全部”

用答案来决定 SKILL.md 核心部分突出哪些内容。

**从答案推导 `DEPTH`（无需额外提问）：**
- 答案**仅有**选项 3（参考）→ `DEPTH=reference` —— 精简、便于快速查找的 chapter。
- 答案包含选项 1、2 或 4 → `DEPTH=study` —— 更深入的 chapter，包含更多细节、示例和推理过程。

`DEPTH` 与 `BOOK_TYPE` 共同决定步骤 7 中每章的 token 预算。不要单独再问“学习还是参考”的问题——这里会推断出来。（在模式 2/3 中，步骤 4 被跳过，默认 `DEPTH=study`。）

---

## 步骤 5 — 确定 skill 名称

如果提供了 `SKILL_NAME`，将其用作 skill slug。
否则，提出两个选项让用户选择：
- **按作者-概念**：`{author-lastname}-{core-concept}`（例如 `cialdini-influence`、`meadows-systems`）
- **按书名**：书名的小写连字符形式（例如 `designing-data-intensive-apps`）

如果这本书有强烈的方法论特征，默认采用作者-概念形式。

选择目标 skill 根目录（`SKILLS_HOME`）。先从用户的显式请求或 `BOOK_TO_SKILL_SCOPE` 解析**范围**，再探测**宿主**。请求项目本地/项目输出时选择项目本地行；请求个人/全局输出时选择个人行。如果两者都未请求，保留既有的个人默认值（非 Hermes 宿主为 `~/.agents/skills`）。不要仅因为存在项目本地根目录就强制询问范围问题。所选根目录在写入前仍可能需要宿主批准。

| 宿主 agent | 个人 skill 根目录 | 项目本地根目录 |
|---|---|---|
| **GitHub Copilot CLI** | `~/.agents/skills`（原生发现） | `.github/skills` → `.claude/skills` → `.agents/skills` |
| **Amp** | `~/.agents/skills`（原生发现） | `.agents/skills` |
| **OpenAI Codex** | `~/.agents/skills`（原生发现；跟随符号链接） | `.agents/skills` |
| **Hermes Agent** | `$HERMES_HOME/skills/<category>`（默认为 `~/.hermes/skills/<category>`） | `.hermes/skills/<category>` → `.agents/skills` |
| **Claude Code** | `~/.agents/skills` + 来自 `~/.claude/skills/<skill_name>` 的符号链接 | `.claude/skills` |
| **OpenClaw** | `${OPENCLAW_STATE_DIR:-~/.openclaw}/skills`（活动状态；`~/.agents/skills` 仅在默认状态下可用） | `.agents/skills` → `skills/` |
| **OpenCode** | `~/.agents/skills`（原生发现；`~/.config/opencode/skills` 和 `~/.claude/skills` 也会被读取） | `.opencode/skills` → `.agents/skills` → `.claude/skills` |

Hermes Agent 是唯一保留自己个人根目录的宿主：它按类别划分个人 skill，且不扫描跨 agent 根目录。使用活动 profile 的 `HERMES_HOME`，并选择与生成 skill 主题匹配的类别。不要手动构造 profile 路径。如果用户选择了项目本地 Hermes 根目录，在生成后运行 `hermes skills trust <project-root>`，并用 `hermes skills list` 验证是否可发现；在项目被信任之前，项目 skill 不可用。

对于 OpenClaw，使用活动状态目录的 `skills/` 根目录：`${OPENCLAW_STATE_DIR:-~/.openclaw}/skills/`。共享的 `~/.agents/skills` 兼容根目录仅在 `OPENCLAW_STATE_DIR` 未设置或为默认 `~/.openclaw` 时才可被发现；使用非默认状态时，不要声称 OpenClaw 能看到共享根目录的安装。生成后用 `openclaw skills list` 验证可发现性。

OpenCode 原生扫描跨 agent 根目录 `~/.agents/skills`，因此上面的生成 skill 默认位置已经适用于它——无需符号链接，也无需信任步骤。它还会读取自己管理的 `~/.config/opencode/skills` 根目录以及 Claude 兼容根目录 `~/.claude/skills`；仅在用户要求时才使用 OpenCode 管理的根目录。项目 skill 的发现方式是从工作目录向上遍历到 git worktree，因此如果生成后 skill 没有出现，请开启新会话。（`~/.cache/opencode/skills` 是来自 `skills.urls` 的远程 skill 下载缓存，不是创作根目录——绝不要在那里写入生成的 skill。）

选择规则：
1. 个人安装：将 `SKILLS_HOME` 设为 `~/.agents/skills`（若目录不存在则创建）。有一个例外，以免默认设置替别人凭空发明约定：如果 `~/.agents/skills` 不存在**且**宿主的私有根目录已包含 skills，则改用该私有根目录，并在报告中说明原因。
2. **Claude Code 不扫描 `~/.agents/skills`** —— 生成完成后，步骤 10 用 `ln -sfn "$HOME/.agents/skills/<skill_name>" "$HOME/.claude/skills/<skill_name>"` 链接该 skill。
3. **Hermes Agent 的个人安装使用上表中的 Hermes 行**，而不是跨 agent 根目录，也不需要符号链接。
4. 如果用户明确要求宿主私有根目录（`~/.copilot/skills`、`~/.claude/skills`、`~/.config/agents/skills`、`~/.config/amp/skills`），请照办并跳过符号链接。
5. 如果用户明确要求项目本地输出，请使用其宿主对应的项目本地行。
6. 如果选择需要知道宿主（项目本地输出、Hermes 个人根目录、OpenClaw 状态根目录或 Claude Code 符号链接）而你无法识别它，请询问：“你正在哪个 agent 中运行——OpenCode、OpenClaw、Hermes Agent、GitHub Copilot CLI、Amp、Codex 还是 Claude Code？”
7. 对于 OpenClaw 个人输出，使用 `${OPENCLAW_STATE_DIR:-$HOME/.openclaw}/skills`。共享的 `~/.agents/skills` 根目录只有在 `OPENCLAW_STATE_DIR` 未设置或等于默认 `$HOME/.openclaw` 时才是有效的 OpenClaw 目标；否则使用活动状态根目录或项目/附加目录。
8. 如果用户明确要求 OpenClaw 管理的个人根目录，请使用活动状态根目录，并用 `openclaw skills list` 验证可发现性。

将 `SKILLS_HOME` 设为所选根目录，并检查 `$SKILLS_HOME/<skill_name>/` 是否已存在。在 Claude Code 上，还要检查 `~/.claude/skills/<skill_name>` 是否作为**真实目录**（而非符号链接）存在——之前的安装可能在那里；如果是，在继续之前提供迁移方案（把目录移入 `~/.agents/skills/`，并用符号链接替换原路径）。

如果 skill 已存在，提示用户选择：
1. **更新 / 合并**（模式 4）—— 把新文件/内容整合进已有 skill 组件。
2. **覆盖** —— 删除并从头重新生成 skill。
3. **重命名** —— 追加 `-2` 或使用其他自定义 slug。

如果用户选择 **更新 / 合并**，立即转到 [GENERATION.md](GENERATION.md) 中的**更新 / 合并工作流**章节（跳过步骤 3、4、6、7、8、9）——现在就加载该文件，因为模式 4 不会经过步骤 2.5。

---

## 步骤 6 — 创建 skill 目录结构

```bash
mkdir -p "$SKILLS_HOME/<skill_name>/chapters"
```

---

## 步骤 7 及以后 — 生成与更新/合并

chapter 生成、配套文件、主 SKILL.md 模板、安全扫描、清理/报告、更新/合并工作流以及质量规则，全部位于 **[GENERATION.md](GENERATION.md)**
——直到你真正准备生成时才需要。

在以下任一情况最先发生时加载 `GENERATION.md`：
- 步骤 2.5 的成本估算得到确认（“proceed”），或
- 模式 4（更新/合并）已激活，且你已到达步骤 5 的“立即转到更新/合并工作流”分支——模式 4 跳过步骤 2.5，因此这种情况下不要等待那个门槛（见上面的步骤 5）。
- 模式 3（基于已有分析生成）已激活，且你已到达步骤 6——模式 3 跳过步骤 0–3 和步骤 2.5，因此在步骤 7 之前加载它。

如果运行在以上任一节点之前中止（输入错误、用户拒绝、仅分析模式），则永远不会加载 `GENERATION.md`。
