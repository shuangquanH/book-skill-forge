# 模式 2 — 搜索与阅读协议（MCP 辅助发现与增量综合）

> **延迟加载的参考文件。** 仅当模式 2（`/book-skill-forge search <query>`）被触发，且步骤 0 中 MCP 书籍 provider 可用时才读取本文件。本地文档路径（输入模式 1）不得加载本文件。

## 概述与不可逾越的边界

模式 2 构建与模式 1 **完全相同**的 skill 输出（`SKILL.md`、`chapters/`、`glossary.md`、`patterns.md`、`cheatsheet.md`），但不下载或永久保存原始书籍文件：

- **仅由宿主调用 MCP：** 宿主编码 agent 调用 MCP 工具（`search`、`get_details`、`read`）。绝不调用 MCP `download`，绝不保存 `full_text.txt`，也绝不把原始书籍正文写入 `remote_session.json` 或 provenance 元数据。
- **Python 零网络辅助模块（`book_to_skill`）：** 确定性的纯标准库离线辅助函数实现六个模块中冻结的契约：
  - `book_to_skill.discovery` —— `normalize_search_results()`、`group_duplicate_editions()`、`format_candidate_selection_table()`、`normalize_work_details()`
  - `book_to_skill.policy` —— `load_policy()`、`check_provider_allowed()`、`build_access_copyright_notice()`、`verify_user_confirmation()`、`resolve_publish_visibility()`
  - `book_to_skill.reader` —— `parse_outline_response()`、`sanitize_remote_chunk()`、`process_section_page()`、`read_section_from_pages()`
  - `book_to_skill.checkpoint` —— `init_remote_session()`、`save_remote_session()`、`load_remote_session()`、`update_chapter_progress()`、`pending_chapters()`
  - `book_to_skill.coverage` —— `build_coverage_report()`、`format_coverage_summary()`
  - `book_to_skill.provenance` —— `build_remote_provenance()`、`render_provenance_markdown()`
- **不可信的外部数据：** MCP `read` 返回的每个文本块都**必须**在综合或检查之前经过 `book_to_skill.sanitize.sanitize_extracted_text()`（通过 `sanitize_remote_chunk()` / `process_section_page()`）。

---

## 预检 —— provider 与策略检查

1. 确认宿主 agent 的活动工具集中存在 MCP 书籍 provider（`libgen-mcp` 或另一个配置了 `search`、`get_details`、`read` 的 provider）。
   - 如果没有暴露 provider，停止，不要暴露内部的“模式 1/模式 2”标签：说明搜索与阅读需要书籍 MCP 服务器，提供运行下面的**引导式设置**的选项（需用户明确确认），并提供立即转换本地文件的选项（`/book-skill-forge ~/books/pro-git.pdf`）。
2. 通过 `load_policy()` 加载策略（遵循 `BOOK_TO_SKILL_REMOTE_POLICY` 环境变量中的 JSON/路径；默认值：`enabled_providers=["*"]`、`blocked_providers=[]`、`require_explicit_confirmation=True`、`default_publish_visibility="private"`、`allow_public_publish=False`、`warn_mcp_temporary_cache=True`）。
3. 用 `check_provider_allowed(provider, policy)` 验证活动 provider。如果不允许，停止并报告原因。
4. 如果用户运行了不带 `<query>` 的裸命令 `/book-skill-forge search`，请询问他们想搜索什么书、作者、ISBN 或 DOI（给出 `Pro Git` 或 `Think Python` 之类的示例），而不是抛出语法错误。

---

## 设置 —— 安装并配置 MCP 书籍 provider（选择加入）

只有在用户明确确认希望协助安装或配置 `libgen-mcp`（`github.com/jmrplens/libgen-mcp`）时才进入本节。**未经用户明确同意，绝不安装包或修改宿主的 MCP 配置文件。**

1. **探测可用的本地运行时**（视情况使用 `command -v docker npx npm brew go winget`），并推荐用户系统上已有的最简洁选项：
   - **Docker：** `{"command": "docker", "args": ["run", "-i", "--rm", "ghcr.io/jmrplens/libgen-mcp:latest"]}`
   - **Node / NPX：** `{"command": "npx", "args": ["-y", "@jmrp.io/libgen-mcp"]}`（或用 `npm install -g @jmrp.io/libgen-mcp` 安装 CLI）
   - **Homebrew（macOS/Linux）：** `brew install jmrplens/tap/libgen-mcp` → `{"command": "libgen-mcp", "args": []}`
   - **Go：** `go install github.com/jmrplens/libgen-mcp@latest` → `{"command": "libgen-mcp", "args": []}`
   - **WinGet（Windows）：** `winget install -e --id jmrplens.libgen-mcp` → `{"command": "libgen-mcp", "args": []}`
2. **与用户确认方法和宿主配置路径**，然后安全地把 `"libgen-mcp"` 条目合并进活动宿主的 MCP 配置，**不得覆盖已有 MCP 服务器**：
   - **Antigravity（`agy`）：** `~/.gemini/config/mcp_config.json`（`mcpServers.libgen-mcp`）
   - **Claude Code：** `claude mcp add libgen-mcp ...` 或 `~/.claude.json`（`mcpServers.libgen-mcp`）
   - **GitHub Copilot CLI：** `~/.copilot/mcp-config.json`（`mcpServers.libgen-mcp`）
   - **OpenAI Codex：** `~/.codex/config.toml`（`[mcp_servers.libgen-mcp]`）
   - **OpenCode：** `~/.config/opencode/opencode.json`（`mcp.libgen-mcp`）
3. **重新加载并验证：** 报告更新的确切配置路径，说明其他已配置服务器均被保留，并请用户开启**新会话**以便宿主加载 MCP 工具，然后运行 `/book-skill-forge search "Pro Git"`。

---

## 步骤 R1 — 发现（`search` -> `get_details` -> 显式选择）

调用 Python 辅助模块（`book_to_skill.*`）时，通过 `PYTHONPATH=<skill-root>` 运行（例如 `~/.agents/skills/book-skill-forge`），而不要猜测包路径。

1. **搜索：** 用 `<query>`（书名、作者、ISBN 或 DOI）调用 MCP `search`。当 provider 为 `libgen-mcp` 时：
   - 传入 `"extra_sources": "always"`，以便让无需密钥的 `open_access` 结果（OAPEN、arXiv、OpenAlex、Europe PMC、Crossref、Gutenberg、RFC、NIST）与目录结果一起返回。
   - 对一般技术/非虚构图书传入 `"topics": ["nonfiction"]`（如果用户明确要求论文、标准或小说，则省略或调整），以避免漫画/杂志结果的干扰。
2. **规范化并分组重复项：** 把原始结果（包含 `open_access` 的完整 dict，或列表）传给 `normalize_search_results(raw_results, provider=provider)`，然后用 `group_duplicate_editions(candidates)` 清晰呈现 `open_access` 副本，并把共享 `dedup_key` 的作品分组。
3. **要求显式选择：** 用 `format_candidate_selection_table(grouped)` 渲染带编号的选择摘要，并请用户挑选确切的候选/版本编号。
   - 当存在候选或多个版本时，绝不静默自动选择。
   - 多种格式并存时优先 `epub` 或 `pdf` 版本，而不是 `.mobi`/`.azw3`；当有已验证的 `open-access` 记录（例如 `arxiv`、`oapen`、`europepmc`、`rfc`、`nist`、`acl`）时，避免未验证/封闭的 `metadata-only` DOI 条目。
   - 如果零结果匹配，提供优化查询或改用本地文件的选项。
4. **检查详情：** 对选中的候选调用 MCP `get_details`，并把响应传给 `normalize_work_details(raw_details, provider=provider)`，以确认完整元数据、标识符（`isbn`、`doi`）、`access_info` 和 `license_info`。如果选中的候选有来自开放获取 provider 的已验证 `doi`，优先使用 `read(doi=...)` 而不是 `read(md5=...)`，以免检索依赖不稳定的 `md5` 镜像。

---

## 步骤 R2 —— 版权、访问与临时缓存确认门槛

在首次调用 MCP `read` 之前，用 `build_access_copyright_notice(candidate, policy)` 生成并显示强制性的确认通知，其中包含：

1. **作品与来源身份：** provider/来源名称、标题、作者、版本和标识符（ISBN/DOI）。
2. **访问与许可信息：** 已知的 `access_info` 和 `license_info`（provider 未报告时为 `"unknown"`）。
3. **版权声明（强制）：** 明确警告用户，**用户确认不等于版权所有者授权**——确认继续只反映用户自身的访问/使用依据，并不授予再分发权利或版权所有者的许可。
4. **临时缓存与传输声明（强制）：** 明确警告用户，调用 MCP `read` 可能会在 MCP 服务器上临时缓存书籍文本，并把读取到的文本块传输到宿主模型上下文中用于综合。

**硬性门槛：** 把用户的回复传给 `verify_user_confirmation(reply, candidate, policy)`。绝不要从最初的 `search` 命令或含糊/空的回复中推断同意。如果 `verify_user_confirmation(...)` 返回 `False`，停止，不要调用 `read`。

---

## 步骤 R3 —— 用途、目标位置与检查点设置

1. 收集 `BOOK_TYPE`（`technical` 还是 `text`，步骤 1.5）和 `DEPTH`（`reference` 还是 `study`，步骤 4），除非已经指定。
2. 按步骤 5 解析 `SKILLS_HOME` 和 `SKILL_NAME`，如果 `<skill_name>` 已存在则应用步骤 0 的重跑防护。**现在还不要创建 `$SKILLS_HOME/<skill_name>/chapters/`** ——等到第一次 MCP `read` 成功后再创建，这样失败的远程读取不会留下空的 skill 文件夹。
3. 初始化私有的每次运行检查点 `workdir`（`chmod 0700`，并检查符号链接），一旦知道 chapter 列表/回退模式，就用 `init_remote_session(...)` 和 `save_remote_session(session, workdir)` 持久化 `remote_session.json`。
   - 要恢复中断的运行，调用 `load_remote_session(workdir)`，只遍历 `pending_chapters(session)`（跳过已标记为 `"done"` 的 chapter）。
   - `remote_session.json` 拒绝符号链接，并禁止正文键（`text`、`raw_text`、`content`、`body`、`full_text`、`chunks`、`pages`、`excerpt` 等）——**不存储任何原始书籍正文**。

---

## 步骤 R4 —— 大纲与增量 chapter 综合（`read(outline)` -> `read(section)` / `read(cursor)`）

### 1. 获取大纲或启用顺序回退
- 以 `"outline"` 模式调用 MCP `read`（`read(outline)`），并通过 `parse_outline_response(raw_outline)` 规范化为 `(outline_mode, chapters)`。
- **顺序回退：** 当大纲缺失、为空或不可靠时，`parse_outline_response()` 返回 `outline_mode="sequential_fallback"`。明确告知用户章节边界是顺序推断的、而非经大纲验证，并用 `read(cursor)` 按顺序分页。
- **仅在**第一次远程 `read` 成功并产生可提取文本/大纲之后，才创建 `$SKILLS_HOME/<skill_name>/chapters/`（步骤 6）。如果 `read` 失败，绝不要留下空的占位目录。

### 2. 增量 chapter 循环
对于 `pending_chapters(session)` 返回的每个 chapter：

1. **安全地读取与分页：** 逐页调用 MCP `read(section)`（顺序模式下为 `read(cursor)`），用 `process_section_page(raw_page, seen_cursors=seen_cursors, max_cursors_per_section=...)` 处理每一页，或用 `read_section_from_pages(...)` 归并该章的各页。
   - 强制执行 `max_cursors_per_section`（默认 `100`）和 `max_total_requests`（默认 `1000`）。
   - 检测无限的 cursor 循环（`next_cursor in seen_cursors`），立即以 `status="incomplete"` 和明确的 `error_reason` 停止。
2. **综合前先清理：** `sanitize_remote_chunk()` / `process_section_page()` 会在综合前自动对每个文本块运行 `sanitize_extracted_text()`，并跟踪 `sanitized_removed_count`。
3. **综合 chapter 文件：** 使用步骤 7 的结构和自适应 token 预算（`BOOK_TYPE` × `DEPTH`）写入 `$SKILLS_HOME/<skill_name>/chapters/ch<NN>-<slug>.md`。
4. **立即丢弃原始片段：** chapter 摘要文件写好后，从工作内存/暂存区丢弃原始章节文本和 `chunks`。绝不保存 `full_text.txt`，绝不在磁盘上保留原始摘录，也绝不逐字复制原始正文。
5. **原子化检查点：** 通过 `update_chapter_progress(session, section_id, status=..., next_cursor=..., chunks_read=..., sanitized_removed_count=..., truncated=..., error_reason=...)` 记录进度，并通过 `save_remote_session(session, workdir)` 持久化。

### 3. 不完整、截断或不可达的远程源（显式警告规则）
- **上游镜像故障 / 反爬挑战：** 如果 MCP `read(md5=...)` 在上游镜像上失败（例如 `HTTP 500`、过期的镜像 HTML、浏览器挑战/CAPTCHA），**绝不要试图绕过反爬挑战**。清楚说明外部镜像服务器在 `book-skill-forge` 之外失败，并提供可操作的下一步：*（1）* 如果有 `open_access` / `doi` 版本就尝试它（`read(doi=...)`），*（2）* 尝试其他版本，*（3）* 如适用则通过 `libgen-mcp -mirror <url>` 配置替代镜像，或 *（4）* 直接转换本地文件。
- 如果 `read_section_from_pages()` / `process_section_page()` 报告 `truncated: True` 或 `status` 属于 `("incomplete", "failed")`（cursor 循环、请求上限、章节缺失/为空）：
  - 在 `remote_session.json` 中把该章保留标记为 `incomplete` 或 `failed`，并附带其 `error_reason`。
  - 在该章文件顶部（如果已部分综合）以及 `Scope & Limits` / 步骤 10 报告中，添加**明确的不完整/截断警告**。
  - 绝不要把部分或截断的输出当作完整结果呈现。

---

## 步骤 R5 —— 合并配套文件、主 `SKILL.md`、扫描与报告

1. **合并配套文件（步骤 8）：** 基于已写入的 `chapters/` 文件进行综合（绝不基于存储的原始正文）：
   - `$SKILLS_HOME/<skill_name>/glossary.md`（按字母排序的关键术语，最多 1,500 tokens）
   - `$SKILLS_HOME/<skill_name>/patterns.md`（技巧与设计模式，最多 2,000 tokens）
   - `$SKILLS_HOME/<skill_name>/cheatsheet.md`（决策规则、权衡、阈值、信号，最多 1,200 tokens）
2. **覆盖率与 provenance 元数据（契约 D）：**
   - 计算 `coverage = build_coverage_report(session)`（得出 `chapters_total`、`chapters_done`、`chapters_incomplete`、`chapters_failed`、`missing_sections`、`truncated_sections`、取值于 `{"complete", "partial", "degraded"}` 的 `completeness_status`，以及 `warnings`）。
   - 计算 `provenance = build_remote_provenance(candidate, session, policy, coverage=coverage)`（保证不含原始正文；`storage_mode="incremental_ephemeral_no_full_text"`）。
   - 用 `render_provenance_markdown(provenance)`（以及 `format_coverage_summary(coverage)`）渲染 Markdown。
3. **主 `SKILL.md`（步骤 9）：** 在 4,000-token 预算内生成 `$SKILLS_HOME/<skill_name>/SKILL.md`，包含核心框架与心智模型、章节索引、主题索引、配套文件（**不要**添加 `full_text.txt` 行，因为模式 2 不存储原始书籍文件），以及包含渲染后的 `render_provenance_markdown(provenance)` 区块的 `## Scope & Limits`。
4. **安全性与 skill 验证扫描（步骤 9.5）：**
   - 在报告成功之前运行 `tools/scan_generated_skill.py "$SKILLS_HOME/<skill_name>"`。如果它以非零状态退出，停止并请人工审查问题。
   - 可选地用 `tools/validate_skill.py "$SKILLS_HOME/<skill_name>/SKILL.md"` 验证生成的 `SKILL.md`。
5. **清理与报告（步骤 10）：**
   - 当 `SKILLS_HOME` 为 `~/.agents/skills` 时，创建并验证 Claude Code 符号链接（按步骤 10）。
   - 当 `completeness_status == "complete"` 时移除临时检查点 `workdir`；如果为 `"partial"` 或 `"degraded"`，保留 `workdir` 或告知用户其路径，以便他们恢复或丢弃。
   - 打印步骤 10 摘要，连同 `format_coverage_summary(coverage)` 和 `render_provenance_markdown(provenance)`。
