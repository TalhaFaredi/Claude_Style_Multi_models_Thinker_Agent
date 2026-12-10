# 11. Artifacts and the right-side panel

Like Claude: when the assistant makes something the user will keep (a document, slides, a web page, a chart, code), it appears in a panel on the right side of the screen. The user can view it, switch versions, edit, download, and close the panel.

## 1. Artifact model (`artifacts/types.py`)

| Type | Stored content | Viewer | Export |
|---|---|---|---|
| `markdown` | Markdown text | Rendered Markdown (serif reading style) | .md, .pdf, .docx |
| `code` | Source file(s) + language | CodeMirror (read and edit) | file or .zip |
| `html` | Single HTML file | Sandboxed iframe | .html, .pdf (print) |
| `react` | One TSX entry + optional files | Built with Vite in sandbox, served in iframe | .zip |
| `svg` | SVG text | Sanitized inline image | .svg, .png |
| `mermaid` | Mermaid text | Rendered SVG | .svg, .png |
| `chart` | Vega-Lite JSON spec + data | vega-embed in iframe | .png, .svg, .csv |
| `pdf` | PDF file | pdf.js | .pdf |
| `docx` | DOCX file + PDF preview | PDF preview (pdf.js) with "open as text" | .docx, .pdf |
| `pptx` | PPTX file + per-slide PNG previews | Slide viewer (thumbnails + main slide) | .pptx, .pdf |
| `xlsx` | XLSX file + JSON grid preview (first 1,000 rows per sheet) | Grid viewer with sheet tabs | .xlsx, .csv |
| `image` | PNG, JPG, WEBP | Image viewer with zoom | original |
| `mcp_app` | MCP Apps UI resource (HTML) | Sandboxed iframe with postMessage bridge | none |

Every artifact has: `id`, `chat_id`, `run_id`, `title`, `type`, `current_version`, `created_by` (model or user), `visibility` (private, shared link), timestamps. Every version has: `version` (1, 2, 3...), `storage_path` (content), `preview_path`, `size_bytes`, `sha256`, `source` (`create`, `patch`, `user_edit`, `regenerate`), `parent_version`, `checks` (render result JSON).

## 2. Lifecycle

1. The model calls `artifact_create` (or a builder creates one).
2. Engine emits `artifact.created` (id, title, type, version 1, preview status `pending`).
3. For streamed text artifacts (markdown, code, html), the engine emits `artifact.delta` chunks so the panel renders while the model writes.
4. The `render` verifier builds it in the sandbox; result emitted as `artifact.checked` (pass or fail with errors). On failure, the agent gets the errors and may fix them with `artifact_update` (max 2 automatic fix attempts).
5. User edits in the panel create a new version (`source = user_edit`) and the next model turn sees the latest version.
6. `artifact_update` takes either `{"mode": "replace", "content": ...}` or `{"mode": "patch", "edits": [{"old": "...", "new": "..."}]}`. Each `old` must occur exactly once; otherwise the update fails with a clear error (no silent guessing).

## 3. Panel behavior (frontend)

- Opens automatically when the first artifact of a run is created; does not auto-open again if the user closed it in this chat (a small "Artifact ready" chip appears in the message instead).
- Header: type icon, title (click to rename), version selector ("v3 of 3", arrow buttons), toggle **Preview / Code** (for code-backed types), copy, download (menu of export formats), open in new tab, close.
- Body: the viewer for the type.
- Footer status line: check result ("Rendered, 10 slides, no errors" or the error summary), size.
- Resizable splitter between chat and panel; width saved per user.
- Keyboard: `Cmd/Ctrl + \` toggles the panel; `[` and `]` switch versions when the panel has focus.
- Under 1024 px viewport width, the panel opens as a full-screen sheet with a back button.
- Multiple artifacts in a chat: a list button in the header shows all artifacts of the chat.

## 4. Live preview while generating

- Markdown and code render progressively (debounced every 120 ms).
- HTML renders after the closing `</html>` or every 2 seconds of stable content, whichever comes first, into a fresh iframe (never inject partial scripts into a running page).
- React builds run after generation finishes (build in sandbox, 1 to 5 s), with a "Building..." state.
- Office files show a skeleton until the builder finishes and previews are ready.

## 5. Security of rendered content

1. All HTML, React, SVG-with-script, MCP Apps run in an iframe on a **separate origin** (`https://usercontent.<domain>`), with `sandbox="allow-scripts allow-forms allow-popups-to-escape-sandbox"` (no `allow-same-origin`).
2. Content Security Policy on the usercontent origin: `default-src 'none'; script-src 'unsafe-inline' https://cdn.jsdelivr.net https://cdnjs.cloudflare.com; style-src 'unsafe-inline' https:; img-src data: blob: https:; font-src https: data:; connect-src 'none'; frame-ancestors https://<app-domain>`.
3. `connect-src 'none'` by default: artifacts cannot call the network. MCP Apps get a narrow `postMessage` bridge that the host validates (allowed message types only, origin checked).
4. SVG is sanitized (DOMPurify with SVG profile) before inline display.
5. Downloads are served with `Content-Disposition: attachment` and the correct MIME type; never rendered on the main origin.

## 6. Sharing

A user can create a share link for an artifact or a whole chat: `POST /v1/artifacts/{id}/share` returns a signed, revocable URL (`/s/{token}`), read-only, with optional expiry. Shared pages render on the usercontent origin.
