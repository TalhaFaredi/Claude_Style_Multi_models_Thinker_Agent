# 08. Tools, sandbox and MCP

The assistant must do what Claude does: write and run code, read and create files, search the web, use connectors, and show results. This file defines every tool, the safe sandbox, and the MCP client.

## 1. Tool contract (`tools/schemas.py`)

```python
class ToolSpec(BaseModel):
    name: str                    # snake_case, unique; MCP tools are "mcp__{server}__{tool}"
    description: str             # what it does + when to use it + limits (model-facing)
    input_schema: dict           # JSON Schema draft 2020-12, additionalProperties: false
    output_kind: Literal["text","json","file","mixed"]
    effect: Literal["read","write_workspace","external_read","external_write","dangerous"]
    permission: Literal["auto","ask","deny"]          # default; user and org settings can tighten
    timeout_s: int = 60
    max_output_tokens: int = 2000                     # larger outputs are offloaded to files (06 section 7)
    cacheable: bool = False                           # deterministic read-only tools
    cost_hint_usd: float = 0.0
    idempotent: bool = True
```

Execution path (`tools/executor.py`): validate arguments against schema -> check the run's allow-list (tool must be offered in this run; fixes audit L4) -> permission check (auto, ask via `permission.request` event, deny) -> cache lookup -> run with timeout -> truncate or offload -> append peer notes (07 method A) -> emit `agent.tool_result` -> ledger for paid tools.

## 2. Built-in tools

| Tool | Effect | Permission | What it does |
|---|---|---|---|
| `web_search` | external_read | auto | Search the web (provider adapter: Exa, Brave, Tavily or OpenRouter web plugin). Returns titles, URLs, snippets, dates |
| `web_fetch` | external_read | auto | Fetch a URL server-side, convert to clean Markdown, respect robots and size limits |
| `browser` | external_read | ask | Headless Chromium in the sandbox (Playwright): open, click, type, screenshot, extract. For pages that need JavaScript or login the user provides |
| `code_exec` | write_workspace | auto | Run Python 3.12, Node 22 or Bash in the sandbox; returns stdout, stderr, created files |
| `file_read` | read | auto | Read workspace or uploaded file, with line or page ranges |
| `file_write` | write_workspace | auto | Create or overwrite a workspace file |
| `file_edit` | write_workspace | auto | Exact string replace in a workspace file (old_string must be unique) |
| `file_list` | read | auto | List workspace files with sizes |
| `file_search` | read | auto | Hybrid search over the chat's documents (10 section 5) with page citations |
| `doc_ask` | read | auto | Ask a question about one document using CAG or RAG automatically |
| `artifact_create` | write_workspace | auto | Create an artifact (type, title, content or file) for the right panel |
| `artifact_update` | write_workspace | auto | Patch an artifact (string replace or full replace) creating a new version |
| `artifact_render_check` | read | auto | Render an artifact in the sandbox, return errors, page count, screenshot path |
| `chart_render` | write_workspace | auto | Vega-Lite spec or matplotlib code to PNG/SVG |
| `diagram_render` | write_workspace | auto | Mermaid or Graphviz to SVG/PNG |
| `convert_file` | write_workspace | auto | LibreOffice/pandoc conversions (docx<->pdf, pptx->pdf, md->docx, html->pdf) |
| `todo_write` | write_workspace | auto | Write or update the run's visible to-do list (plan widget) |
| `share_insight` | write_workspace | auto | Publish a Thought Bus note (07) |
| `checkpoint` | read | auto | Publish a progress summary and receive peer notes (07) |
| `consult_hive` | read | auto | Send a hard sub-question to a T3 ensemble; returns answer, P, evidence |
| `load_skill` | read | auto | Load a skill's SKILL.md body (09) |
| `search_skills` | read | auto | Search the skill library by query |
| `skill_resource` | read | auto | Read a file inside a skill folder (references, templates) |
| `memory_search` | read | auto | Search the user's saved facts and past chats (if memory is on) |
| `memory_write` | write_workspace | auto | Save a durable user fact (only when the user asks or clearly states a preference) |
| `ask_user` | read | auto | Ask one clarifying question with up to 4 options (pauses the run) |
| `calculator` | read | auto | Safe arithmetic and unit conversion without the sandbox |
| `image_view` | read | auto | Load an image into the model's context (vision models only) |
| `transcribe` | external_read | auto | Audio to text via a provider model |
| `schedule_task` | external_write | ask | Create a scheduled run (later or recurring) |
| `send_email`, `create_calendar_event` | external_write | ask | Only through connected MCP servers; always require approval |

Prompting rule (in `core_system.md`): use the fewest tools that answer well; prefer one `code_exec` over many small tool calls; read before you write; never claim a tool ran when it did not.

## 3. Permission model (`tools/permissions.py`)

| Effect | Default | Notes |
|---|---|---|
| read | auto | |
| write_workspace | auto | Workspace is per chat and isolated |
| external_read | auto | Rate limited; domains in a deny-list are blocked |
| external_write | ask | Sends, posts, purchases, calendar changes, emails |
| dangerous | deny | Unless an admin enables it for an org |

The user can set "Always allow" per tool per chat. A permission card shows exactly what will happen (tool, arguments summary, target). Answers are written to `ctl:{run_id}`.

## 4. Sandbox (`sandbox/`)

Adapters implement one interface:

```python
class Sandbox(Protocol):
    async def create(self, workspace_id: str, template: str = "hive-default") -> SandboxHandle: ...
    async def exec(self, h: SandboxHandle, cmd: list[str] | str, *, stdin: str | None = None,
                   timeout_s: int = 60, env: dict[str, str] | None = None) -> ExecResult: ...
    async def put_file(self, h, path: str, data: bytes) -> None: ...
    async def get_file(self, h, path: str) -> bytes: ...
    async def list_files(self, h, path: str = "/workspace") -> list[FileInfo]: ...
    async def pause(self, h) -> None: ...      # keep state between turns cheaply
    async def resume(self, h) -> None: ...
    async def destroy(self, h) -> None: ...
```

| Adapter | Isolation | Use |
|---|---|---|
| `E2BSandbox` | Firecracker microVM per sandbox | Default managed production option |
| `DaytonaSandbox` | Container with snapshots, self-hostable | Self-hosted production option |
| `DockerGvisorSandbox` | Docker with gVisor (`runsc`) | Local development and CI |

Template `hive-default` (built from `infra/sandbox/Dockerfile`): Ubuntu 24.04, Python 3.12 with numpy, pandas, scipy, sympy, matplotlib, seaborn, plotly, kaleido, openpyxl, xlsxwriter, python-docx, python-pptx, reportlab, weasyprint, pypdf, pdfplumber, pypdfium2, pillow, opencv-python-headless, scikit-learn, statsmodels, networkx, pint, ruff, mypy, pytest; Node 22 with typescript, tsx, eslint, vite, react, playwright; LibreOffice headless, pandoc, typst, graphviz, mermaid-cli (with bundled Chromium), ffmpeg, git, jq, ripgrep.

Limits per exec: 2 vCPU, 4 GB RAM, 120 s default (max 900 s for builds), 1 GB workspace, 50 MB per output file. Network egress: package registries only (pypi, npm) unless the run has `web` permission, in which case outbound HTTP goes through the server's fetch proxy with the same deny-list. No access to cloud metadata IPs. No host mounts.

Workspace persistence: `/workspace` is synced to object storage at the end of each turn (`workspaces/{chat_id}/...`), restored on the next turn. Files the user should see become artifacts.

## 5. MCP client (`mcp/`)

Target protocol: **MCP specification 2026-07-28** (stateless core). Key points to implement:

1. Every request is self-contained: send `MCP-Protocol-Version: 2026-07-28`, `Mcp-Method`, `Mcp-Name` headers, and client capabilities and protocol version in `_meta` (`io.modelcontextprotocol/protocolVersion`, `io.modelcontextprotocol/clientCapabilities`).
2. Results carry `resultType`: `complete` or `input_required` (multi round-trip requests). On `input_required`, show the elicitation to the user (form or URL), then retry the original request with the returned state.
3. **Tasks extension** (`io.modelcontextprotocol/tasks`) for long operations: when a tool call returns a task handle, poll `tasks/get` with backoff and stream progress to the UI; send input with `tasks/update` when asked.
4. **MCP Apps extension:** when a server returns a server-rendered UI resource, render it in the artifact panel inside a sandboxed iframe (11 section 5).
5. Auth: OAuth 2.1 with PKCE; client registration via Client ID Metadata Documents (CIMD); Dynamic Client Registration only as a deprecated fallback; validate the `iss` parameter in authorization responses (mix-up attack defense). Tokens encrypted at rest (17 section 5).
6. Local stdio servers are not run on our servers by default. Users may run them through a desktop bridge later; v4 supports remote (HTTP) servers and our own hosted servers.

Manager responsibilities (`mcp/manager.py`):

- Connect, list tools (respect `ttlMs` caching of `tools/list`), namespace tools as `mcp__{server}__{tool}`.
- **Pin tool descriptions:** store a hash of each tool's name, description and schema on first approval; if it changes, disable the tool and ask the user to re-approve (defends against "rug pull" description changes).
- Per-server rate limits and timeouts; per-tool permission defaults by declared effect (read vs write); unknown means `ask`.
- Treat all MCP results as untrusted data (17).
- Expose only the servers the user enabled for this chat (keeps the tool list short; long tool lists lower accuracy and cost tokens).

### 5.1 Connector catalog (first wave)

| Server | Typical tools | Default permission |
|---|---|---|
| GitHub | search code, read files, issues, PRs, create PR | read auto, write ask |
| Google Drive, Docs, Sheets | search, read, create, update | read auto, write ask |
| Gmail | search, read, draft | read auto, send ask |
| Google Calendar | list events, find free time, create event | read auto, write ask |
| Slack | search, read channels, post | read auto, post ask |
| Notion | search, read pages, create, update | read auto, write ask |
| Linear, Jira | issues read and write | read auto, write ask |
| Postgres (read-only) | run SELECT on user databases | auto with row limits |
| Figma | read files and frames | auto |
| Sentry | issues, events | auto |
| Stripe | read payments, customers | read auto, write deny by default |
| Exa or Brave search | search | auto |
| Context7-style docs servers | library docs lookup | auto |

Beyond this first wave, users can add any remote MCP server by URL (with the same pinning and permission rules), and admins can curate a larger catalog from the official MCP Registry.

### 5.2 Our own MCP server (optional, later)

Expose HIVE itself as an MCP server (`hive.solve`, `hive.consult`, `hive.ingest_file`) so other agents (Claude Code, Cursor, Codex) can call the ensemble. Good for adoption and for the paper's reproducibility.

## 6. Coverage check against "do what Claude does"

| Capability | Covered by |
|---|---|
| Write and run code, show output | `code_exec`, artifacts |
| Create documents (PDF, Word, PowerPoint, Excel), HTML pages, React apps | artifact builders (10 section 7), `artifact_*` tools |
| Read uploaded PDFs, images, Office files, CSV | ingest pipeline (10), `doc_ask`, `file_search`, `image_view` |
| Web search with citations | `web_search`, `web_fetch`, citation verifier |
| Use connectors | MCP client |
| Plans and to-dos visible to the user | planner, `todo_write` |
| Memory across chats | `memory_search`, `memory_write` |
| Ask clarifying questions | `ask_user` |
| Scheduled tasks | `schedule_task` |
| Skills | `load_skill`, `search_skills`, `skill_resource` |
