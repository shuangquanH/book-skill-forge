<p align="center">
<strong>书籍转技能 · book-skill-forge</strong>
</p>

<h1 align="center">book-skill-forge</h1>

<p align="center">
  <strong>语言：简体中文</strong>
</p>

<p align="center">
<strong>把任意技术书籍、文档文件夹或一批源文件转换成统一的 agent skill——可随时学习、查阅，并在 GitHub Copilot CLI、Amp、Claude Code、Codex、Hermes Agent、OpenCode 或 OpenClaw 中直接使用。</strong></p>

<p align="center">
  <a href="SKILL.md">核心说明</a> ·
  <a href="GENERATION.md">生成流程</a> ·
  <a href="references/search-and-read.md">搜索与阅读协议</a> ·
  <a href="scripts/extract.py">提取脚本</a> ·
  <a href="LICENSE.md">许可</a>
</p>

<p align="center">
  <strong>把书籍和文档编译成结构化、按需加载的 agent skill。</strong>
</p>

**三步了解工作原理：**

1. **指定路径或搜索** —— 给它一个本地文件/文件夹（`/book-skill-forge ./my-book.pdf`），**或者**通过 MCP 远程搜索（`/book-skill-forge search "Pro Git"`）。
2. **它进行提炼** —— 把书籍转成一个 skill：框架、决策规则、反模式以及逐 chapter 的文件。提取的是结构，不是摘要。
3. **你的 agent 按需加载** —— 询问 `/my-book replication`，它会读取正确的 chapter，并根据加载到的章节文本作答。答案准确率尚未测量。

---

## 为什么需要它

你买了一本很棒的技术书，读了一遍。三个月后，你连第 7 章存在过都想不起来。

常见的替代办法都帮不上忙：
- 📄 “我直接搜 PDF 吧” → 你得到的是页码列表，而不是答案
- 🧠 “我问问 agent 这本书” → 它要么胡编，要么说没有这本书的内容
- 📝 “我边读边记笔记” → 最后得到一份 200 行的文档，再也没打开过

**book-skill-forge 的做法是把书变成你的 agent 按需加载的结构化 skill。**

放置好之后，你只需输入 `/your-book-slug replication`，agent 就会读取正确的 chapter 并基于章节文本作答。不用再翻 PDF。书变成了你工作流的一部分。

它适用于任何支持开放式 [Agent Skills](https://github.com/agentskills/agentskills) 标准的宿主——GitHub Copilot CLI、Amp、Claude Code、Codex、Hermes Agent、OpenCode 和 OpenClaw 都读取相同的 `SKILL.md` 格式。

---

## 它会生成什么

运行 `/book-skill-forge your-book.pdf`（或文件夹、glob、文件列表）会在用户级跨 agent skills 目录 `~/.agents/skills/<slug>/` 下创建一个完整 skill——一份副本即可被 Copilot CLI、Amp、Codex、OpenCode 和 OpenClaw 原生发现（OpenCode 还会读取自己管理的根目录 `~/.config/opencode/skills/<slug>/`；OpenClaw 在使用默认状态目录时也能发现它，若 `OPENCLAW_STATE_DIR` 为非默认值，请改用活动状态的 `skills/` 根目录）。在 Claude Code 下运行时，转换器还会尝试创建经过验证的符号链接 `~/.claude/skills/<slug>/`——回读确认链接有效后 Claude Code 即可看到该 skill，否则运行报告会如实说明。Hermes Agent 按类别划分个人 skill，不扫描跨 agent 根目录，因此 Hermes 安装会落到 `/skills/<category>/<slug>/`。OpenClaw 管理、OpenCode 管理以及项目本地目标位置仍然可用，只需显式指定：

| 文件 | 用途 |
|------|------|
| `SKILL.md` | 核心心智模型 + 章节索引 |
| `chapters/ch01-*.md` … | 每章一个文件，按需加载 |
| `glossary.md` | 所有关键术语，按字母顺序排列并附章节引用 |
| `patterns.md` | 所有技巧、算法与设计模式 |
| `cheatsheet.md` | 决策表与快速参考规则 |

**chapter 文件按需加载** —— 在你询问某个主题之前，它们不计入 skill 预算。

---

## 不止于书籍

名字里有“书”，但输入其实是任何结构化的散文。同样的提取方法适用于你自己拥有、且经常重读的知识：

- **内部文档** —— 架构决策记录、运维手册、新人入职指南。把整个文档文件夹合并成一个 skill，写代码时随时提问。
- **品牌与设计系统** —— 语音指南、语气文档、组件原则。把品牌手册变成一个供团队查询的 skill，而不用翻 60 页 PDF。
- **研究资料簇** —— 一堆论文加上你自己的笔记，合并成统一 skill，并在新材料到来时更新（见 GENERATION.md 中的更新 / 合并工作流）。
- **规范与标准** —— RFC、API 契约、合规文档，你需要引用但从不会背下来。

如果一份文档你反复打开，以至于希望自己早就背下来了，那它就是候选对象。

---

## 发现循环的成本税

一个会读 PDF 的 agent 不只是在读——它在*导航*：每一轮都重新抓取目录、回溯并重复处理全部内容。book-skill-forge 在转换时**一次性**支付这部分结构化成本，因此查询成本与答案长度成正比——比把整本书塞进上下文的每个查询 token 数更少。 dumped 一侧的数字是用 tiktoken 在两本真实书籍上测得的；book-skill-forge 一侧按约 5,000 tokens 估算，未实测，因此比率只是估计值（相关估算方法见 SKILL.md 步骤 2.5 与 GENERATION.md）。

📊 **完整的口径、数字与逐书表格 → 见 SKILL.md 的步骤 2.5 与 GENERATION.md 的 token 预算规则**

---

## 工作原理

两个半部分：确定性的 Python **提取器**（文档 → 干净文本 + 元数据）和由规范驱动的**生成器**（你的 agent 遵循 `SKILL.md` 把它变成结构化 skill）。按需加载的 chapter 文件让已加载的 skill 保持小巧。

🔧 **完整流程（步骤 0–10、提取模式、token 预算）→ [SKILL.md](SKILL.md) 与 [GENERATION.md](GENERATION.md)**

---

## 使用方法

两个入口——按你手头现有的东西选择：

```text
/book-skill-forge <path|folder|glob> [skill-name]   # convert local files (PDF, EPUB, DOCX, MD…)
/book-skill-forge search "<title, author, ISBN, or DOI>"  # discover & read incrementally via MCP
```

此外还有仅分析、基于分析生成以及更新/合并工作流。

▶️ **所有模式与示例 → [SKILL.md](SKILL.md) 与 [GENERATION.md](GENERATION.md)**

💬 **实际案例 → 本地文档与配套 skill 示例中可见；本副本不包含外部案例索引。**

---

## 搜索与阅读（MCP）

手边没有书籍文件？当宿主 agent 中配置了 MCP 书籍 provider（例如 `libgen-mcp`）时，**搜索与阅读**让你可以按书名、作者、ISBN 或 DOI 搜索，挑选确切版本，并逐章转换成相同的结构化 skill 布局——**无需在磁盘上永久保存副本**：

```text
/book-skill-forge search "Pro Git"
```

- **需要时引导设置：** 在没有活动 MCP provider 的情况下运行 `/book-skill-forge` 或 `/book-skill-forge search`，skill 会引导你为宿主安装和配置 `libgen-mcp`（或立即转换本地文件）。
- **核心零网络与短暂综合：** 宿主 agent 调用 MCP `search`、`get_details` 和 `read`，每章综合后丢弃原始片段；`book_to_skill/` 从不发起对外网络请求，也不写入 `full_text.txt`（见 [references/search-and-read.md](references/search-and-read.md)）。
- **可配置策略（`BOOK_TO_SKILL_REMOTE_POLICY`）：** 限制或允许 provider（`enabled_providers`、`blocked_providers`），并要求在读取前显式确认。
- **访问与临时缓存提示：** 读取前确认**不**等于版权所有者授权，MCP `read` 可能在 MCP 服务器上临时缓存源文件，并把读取文本发送给你的模型。见下面的版权与合理使用，以及宿主/MCP provider 自身的安全策略说明。

---

## 放置与安装

把本 skill 目录放到宿主支持的 skills 根目录即可，例如 `~/.agents/skills/book-skill-forge/`。Claude Code 用户需要创建从 `~/.claude/skills/book-skill-forge` 指向该目录的符号链接；Hermes Agent 使用 `${HERMES_HOME:-$HOME/.hermes}/skills/<category>/`；OpenClaw 使用 `${OPENCLAW_STATE_DIR:-$HOME/.openclaw}/skills/`；OpenCode 使用 `~/.agents/skills/`（也会读取 `~/.config/opencode/skills/`）。详见 [SKILL.md](SKILL.md) 的“Skill 存放位置”。

提取器的环境预检与依赖安装说明见 [scripts/extract.py](scripts/extract.py) 以及下方“要求”部分。本副本不包含任何从包管理器安装 skill 的步骤。

---

## 常见问题

常见问题 —— “为什么不直接把 PDF 倒进去？”、成本、隐私、非书籍输入、多文件书籍。

❓ **答案 → 见 [SKILL.md](SKILL.md) 的步骤 2.5（成本估算）与 [GENERATION.md](GENERATION.md) 的质量规则**

---

<details>
<summary>🔧 <strong>要求</strong></summary>


提取器按格式依次尝试工具，并使用第一个可用的工具。如果什么都没装，它会告诉你要运行哪条命令。纯文本、Markdown、reStructuredText 和 AsciiDoc 不需要额外依赖。

> **一条命令检查你的配置：** `python3 scripts/extract.py --check` 会打印每种格式已安装的提取器以及安装所缺依赖的确切命令——不需要任何文件。

**PDF —— 按书籍类型选择：**

| 书籍类型 | 工具 | 安装 | 速度 |
|-----------|------|------|------|
| 文字密集型（散文，表格很少） | `pdftotext`（poppler） | `sudo apt install poppler-utils` | ⚡ 即时 |
| 文字密集型回退 | `pypdf` | `pip3 install pypdf` | ⚡ 即时 |
| 文字密集型回退 | `pdfminer.six` | `pip3 install pdfminer.six` | ⚡ 即时 |
| **技术类（代码、表格、公式）** | **`docling`** | `pip3 install docling` | 约 1.5 秒/页 |

> 提取开始前，skill 会询问你的书是**技术类**还是**文字密集型**，并自动选择合适的工具。Docling 会保留 Markdown 表格和代码块；对纯散文书籍，pdftotext 更快。

> **扫描版 PDF 需要先做 OCR。** 如果 PDF 每页都是图片而没有文本层——拍照或扫描得到的书——这些工具没有可提取的内容。提取器会检查前几页并立即停止并给出说明，而不是处理整本书最后产出一个空 skill。请自行运行 OCR，然后转换结果：
>
> ```bash
> ocrmypdf input.pdf output.pdf
> ```

**EPUB：**

| 工具 | 安装 | 质量 |
|------|------|------|
| `ebooklib` + `beautifulsoup4` | `pip3 install ebooklib beautifulsoup4` | ⭐⭐⭐ 最佳 |
| 标准库 `zipfile` | 内置——无需安装 | ⭐⭐ 始终可用 |

**其他格式：**

| 格式 | 工具 | 安装 |
|------|------|------|
| DOCX | `python-docx`（回退：标准库 ZIP/XML） | `pip3 install python-docx` |
| HTML | `beautifulsoup4`（回退：标准库 `html.parser`） | `pip3 install beautifulsoup4` |
| RTF | `striprtf`（回退：正则） | `pip3 install striprtf` |
| MOBI / AZW / AZW3 | Calibre `ebook-convert`（外部应用，非 pip） | https://calibre-ebook.com/download |
| TXT / Markdown / reStructuredText / AsciiDoc | 内置 | — |

---


</details>

<details>
<summary>📁 <strong>仓库结构</strong></summary>


```
book-skill-forge/
├── SKILL.md                     # 技能定义 + 步骤 0-6（输入、提取、成本估算、目标位置）
├── GENERATION.md                # 步骤 7-10 + 更新/合并工作流 + 质量规则——按需加载
├── README.md                    # 本文件
├── LICENSE.md                   # MIT 许可原文
├── references/
│   └── search-and-read.md       # 模式 2 的 MCP 搜索与阅读协议 + 设置（延迟加载）
├── scripts/
│   └── extract.py               # 轻量 CLI 入口
├── book_to_skill/               # 零网络 Python 包（模块已扁平化）
│   ├── cli.py / config.py / dependencies.py / sanitize.py / utils.py
│   ├── pdf.py / epub.py / docx.py / html.py / rtf.py / text.py / calibre.py
│   └── discovery.py / policy.py / reader.py / checkpoint.py / coverage.py / provenance.py
├── tools/
│   ├── ground_check.py          # 证据锚定门禁：断言落在章节内且计数匹配
│   ├── scan_generated_skill.py  # 生成 skill 的提示词注入与安全扫描
│   └── write_skill_provenance.py # 写入 provenance 清单
└── pyproject.toml               # 项目配置
```

---


</details>

---
## 版权与合理使用

book-skill-forge **不附带任何书籍内容**——连一页都没有。它是一个转换器，你把它指向自己已拥有的文件（或通过你配置的 MCP provider 查询）。

- **处理是本地的（文件）和短暂的（搜索与阅读）。** 本地提取和分析在你的机器上运行，从不上传文件。在搜索与阅读中，`book_to_skill/` 仍然不发起任何网络调用，也不写入永久的 `full_text.txt`；你的宿主 agent 调用你配置的 MCP 服务器（`read`），它可能在服务器上临时缓存完整文件，并在这些 provider 的数据条款下把读取片段传输给你的模型。
- **你使用自己的副本，并自行负责访问权限。** 带上你买的书、公司拥有的文档或你有权阅读的论文。在搜索与阅读中，读取前的显式确认记录的是你同意继续，它**不**等于版权所有者授权。
- **输出是你的笔记。** 生成的 skill 是结构化的综合性衍生物——框架名称、定义、要点——而不是文本的复制品。该 skill 明确绝不复制原始段落（见质量规则 #7）。把它当作手写的学习笔记：属于你，供个人使用。
- **不要再分发。** 发布或分享受版权保护作品的生成 skill 可能侵犯权利人。第三方书籍的 skill 请保持私有（搜索与阅读默认强制 `--private`）。内部文档、你自己的写作和开放许可材料可以在其许可范围内分享。

有疑问时，遵循源文档的许可或条款。本项目只是一个工具；如何使用由你负责。

---

## 许可

MIT —— 适用于本仓库中的转换器（代码 + skill 定义），**不**适用于你用它处理的任何书籍或文档。原文见 [LICENSE.md](LICENSE.md)。
