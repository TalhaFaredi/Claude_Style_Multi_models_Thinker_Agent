# 16. Frontend design system and screens

Every visual detail the coding agent needs: fonts, sizes, colors, spacing, every component with its states, and every screen. The look follows the current app (warm neutral background, green accent, Inter for UI, Source Serif 4 for reading) and Claude's layout (sidebar, chat column, artifact panel on the right).

Stack: Next.js 16, React 19, TypeScript, Zustand, Radix UI primitives (Dialog, Popover, DropdownMenu, Tooltip, Tabs, Switch, ScrollArea, Toast), CSS variables in `styles/tokens.css`, CSS modules per component. Icons: Lucide (`lucide-react`), 16 px default, stroke width 1.75.

## 1. Typography

Fonts are self-hosted (no runtime font downloads), `font-display: swap`, subset Latin plus Latin Extended:

| Token | Family | Use |
|---|---|---|
| `--font-ui` | Inter (variable), fallback `system-ui, -apple-system, "Segoe UI", sans-serif` | All UI text |
| `--font-serif` | Source Serif 4 (variable), fallback `Georgia, serif` | Assistant answers (prose), empty-state greeting, document previews |
| `--font-mono` | JetBrains Mono (OFL), fallback `ui-monospace, SFMono-Regular, Menlo, monospace` | Code, numbers in tables of costs, keyboard hints |

Type scale (size / line height / weight / letter spacing):

| Token | Size | Line height | Weight | Tracking | Used for |
|---|---|---|---|---|---|
| `--t-caption` | 12 px | 16 px | 400 | 0.01em | Meta lines, timestamps, token counts |
| `--t-small` | 13 px | 18 px | 400 / 500 | 0 | Secondary UI, chips, sidebar items |
| `--t-ui` | 14 px | 20 px | 400 / 500 | 0 | Default UI, buttons (md), inputs |
| `--t-ui-lg` | 15 px | 22 px | 500 | 0 | Large buttons, dialog body |
| `--t-body` | 16 px | 26 px | 400 | 0 | Assistant prose (serif), user messages (UI font), composer text |
| `--t-h4` | 17 px | 26 px | 600 | 0 | Prose h4 |
| `--t-h3` | 19 px | 28 px | 600 | -0.005em | Prose h3, dialog titles |
| `--t-h2` | 22 px | 30 px | 600 | -0.01em | Prose h2, settings page titles |
| `--t-h1` | 28 px | 36 px | 600 | -0.015em | Prose h1 |
| `--t-display` | 32 px | 40 px | 400 (serif) | -0.02em | Empty-state greeting |
| `--t-code` | 13 px | 20 px | 400 | 0 | Code blocks, inline code (0.92em of parent) |

Rules: numbers in cost and token displays use `font-variant-numeric: tabular-nums`. Never use font sizes below 12 px. The composer and inputs use 16 px on touch devices (prevents iOS zoom).

## 2. Color tokens

Light theme (existing values kept, semantic names added):

| Token | Light | Dark | Use |
|---|---|---|---|
| `--ground` | `#faf9f5` | `#1f1e1d` | App background |
| `--side` | `#f2f0e8` | `#262624` | Sidebar background |
| `--surface` | `#ffffff` | `#2b2a27` | Cards, composer, dialogs, panel |
| `--surface-2` | `#f6f5f0` | `#33322f` | Code blocks, hover rows, table header |
| `--ink` | `#141413` | `#f4f3ee` | Main text |
| `--ink-soft` | `#3d3d3a` | `#d6d4cc` | Secondary text |
| `--muted` | `#5e5d59` | `#a3a097` | Meta text (4.5:1 on ground in both themes) |
| `--line` | `#e2dfd4` | `#3d3c38` | Borders |
| `--line-soft` | `#efece3` | `#34332f` | Dividers |
| `--line-strong` | `#d9d5c8` | `#4a4843` | Input borders |
| `--hover` | `#e9e6dc` | `#3a3935` | Hover background |
| `--accent` | `#1f6b4a` | `#2f7d58` | Primary buttons, links, focus |
| `--accent-hover` | `#13573a` | `#38906a` | Primary hover |
| `--accent-fg` | `#ffffff` | `#ffffff` | Text on accent (6.4:1 light, 5.0:1 dark) |
| `--accent-wash` | `#e3efe7` | `#1f3a2e` | Selected chips, success backgrounds |
| `--focus` | `#1f6b4a` | `#5fbf92` | Focus ring color |
| `--warning` | `#b7791f` | `#e0a64b` | Warnings, budget 70% |
| `--warning-wash` | `#fcefd6` | `#3a2e17` | Warning backgrounds |
| `--danger` | `#8e2f20` | `#e06b54` | Errors, stop button, destructive |
| `--danger-wash` | `#fbe9e5` | `#3b201b` | Error backgrounds |
| `--info` | `#2f5f9e` | `#7fa8e0` | Info notes |
| `--overlay` | `rgba(20,20,19,0.40)` | `rgba(0,0,0,0.55)` | Dialog backdrop |

Agent lane colors (categorical, used only for 8 px dots and 3 px left borders, never for text):
`--lane-1 #3b6fd8`, `--lane-2 #7a5af5`, `--lane-3 #138a8a`, `--lane-4 #b7791f`, `--lane-5 #c2416c`, `--lane-6 #6b7d2a`, `--lane-7 #5b6b7f`, `--lane-8 #c4622d`. Lanes are assigned in order of appearance in a run, not by vendor (no brand colors).

Theme switching: `data-theme="light|dark"` on `<html>`, default from `prefers-color-scheme`, user override in settings. Transition of colors 120 ms, disabled under reduced motion.

## 3. Spacing, radius, elevation, motion, layers

Spacing scale (4 px base): `--s-1 4`, `--s-2 8`, `--s-3 12`, `--s-4 16`, `--s-5 20`, `--s-6 24`, `--s-8 32`, `--s-10 40`, `--s-12 48`, `--s-16 64` (px).

Radius: `--radius-s 8px` (chips, small buttons), `--radius-m 10px` (buttons, inputs), `--radius-l 14px` (cards, code blocks), `--radius-xl 18px` (composer, dialogs), `--radius-full 999px` (pills, avatars).

Elevation:

| Token | Light | Dark |
|---|---|---|
| `--shadow-1` | `0 1px 2px rgba(20,20,19,.06), 0 1px 1px rgba(20,20,19,.04)` | `0 1px 2px rgba(0,0,0,.4)` |
| `--shadow-2` | `0 4px 12px rgba(20,20,19,.08), 0 1px 3px rgba(20,20,19,.06)` | `0 4px 14px rgba(0,0,0,.45)` |
| `--shadow-3` | `0 12px 32px rgba(20,20,19,.12), 0 2px 6px rgba(20,20,19,.08)` | `0 12px 36px rgba(0,0,0,.55)` |

Motion: `--dur-press 80ms`, `--dur-fast 120ms` (hover, color), `--dur-base 180ms` (popovers, tooltips), `--dur-panel 240ms` (panel and sidebar), `--dur-dialog 260ms`. Easing: `--ease-standard cubic-bezier(.2,0,0,1)`, `--ease-exit cubic-bezier(.4,0,1,1)`. With `prefers-reduced-motion: reduce`, all movement becomes 0 ms; only opacity fades of 80 ms remain.

Layers (z-index): content 0, sticky headers 10, sidebar 20, artifact panel 30, dropdown and popover 40, tooltip 50, overlay 60, dialog 70, toast 80.

Breakpoints: `sm 480`, `md 768`, `lg 1024`, `xl 1280`, `2xl 1536` (min-width).

## 4. Layout

```text
+------------+---------------------------------------+---------------------------+
| Sidebar    | Top bar (52 px)                       | Artifact panel header     |
| 272 px     |---------------------------------------|---------------------------|
| (rail 56)  | Chat column (max 760 px, centered)    | Viewer                    |
|            |   messages...                         |                           |
|            |                                       |                           |
|            | Composer (sticky bottom, max 760 px)  | Status footer (32 px)     |
+------------+---------------------------------------+---------------------------+
```

| Element | Size and rules |
|---|---|
| Sidebar | 272 px expanded; 56 px icon rail collapsed; collapse with `Cmd/Ctrl + .`; on < 1024 px it becomes an off-canvas drawer (width 300 px, overlay) |
| Top bar | 52 px, `--ground` background, bottom border `--line-soft` only after scrolling; left: chat title (click to rename, 15 px, 500); right: project chip, share button, more menu |
| Chat column | max-width 760 px; side padding 24 px (lg+), 16 px (below); message gap 24 px |
| Composer area | sticky bottom; 16 px bottom padding; gradient fade from transparent to `--ground` 24 px above |
| Artifact panel | default width 46% of the space right of the sidebar; min 420 px, max 72%; user width saved; splitter is a 1 px `--line` with an 8 px invisible hit area, cursor `col-resize`, double click resets width |
| Below 1024 px | artifact panel opens as a full-screen sheet sliding from the right (240 ms) with a back button |

## 5. Core components

### 5.1 Button (`components/ui/Button.tsx`)

Props: `variant: "primary" | "secondary" | "ghost" | "danger" | "link"`, `size: "sm" | "md" | "lg"`, `leadingIcon`, `trailingIcon`, `loading`, `disabled`, `fullWidth`, `type`.

| Size | Height | Padding x | Font | Icon | Gap |
|---|---|---|---|---|---|
| sm | 32 px | 10 px | Inter 13/18, 500 | 14 px | 6 px |
| md (default) | 36 px | 14 px | Inter 14/20, 500 | 16 px | 8 px |
| lg | 40 px | 18 px | Inter 15/22, 500 | 18 px | 8 px |

On touch devices (`pointer: coarse`) every button has a minimum 40 x 40 px hit area (padding or `::after` extension).

| Variant | Background | Text | Border | Hover | Active (pressed) |
|---|---|---|---|---|---|
| primary | `--accent` | `--accent-fg` | none | `--accent-hover` | scale 0.98, 80 ms |
| secondary | `--surface` | `--ink` | 1 px `--line-strong` | background `--hover` | scale 0.98 |
| ghost | transparent | `--ink-soft` | none | background `--hover`, text `--ink` | scale 0.98 |
| danger | `--danger` | `#fff` | none | 8% darker | scale 0.98 |
| link | transparent | `--accent` | none | underline 1 px, offset 3 px | none |

States: focus-visible ring `outline: 2px solid var(--focus); outline-offset: 2px` (never removed); disabled opacity 0.45, `cursor: not-allowed`, no hover change, `aria-disabled="true"`; loading replaces the leading icon with a 16 px spinner, keeps the label and width (no layout shift), sets `aria-busy="true"`, ignores clicks. Radius `--radius-m`. Transition `background-color, color, border-color 120ms var(--ease-standard)`. Label text is sentence case, max 3 words when possible.

### 5.2 IconButton

Square, sizes 28 / 32 / 36 px, icon 16 px (18 px at 36), variants ghost (default) and secondary. Must have `aria-label` and a tooltip with the same text (and the shortcut if any). Hover background `--hover`, radius `--radius-s`.

### 5.3 Inputs

Text input: height 36 px, padding 0 12 px, Inter 14/20 (16 px on touch), background `--surface`, border 1 px `--line-strong`, radius `--radius-m`; hover border `--line-hover` (`#b9b4a5`); focus border `--accent` plus ring 3 px `--accent-wash`; error border `--danger` with message below in 12/16 `--danger` and `aria-describedby`; placeholder `--muted`. Labels above, 13/18 500, gap 6 px.

Switch (Radix): track 32 x 18 px, thumb 14 px, on color `--accent`. Segmented control: height 32 px, container `--surface-2` radius 10 px padding 2 px, selected segment `--surface` with `--shadow-1`, text 13 px 500.

### 5.4 Composer (`components/composer/Composer.tsx`)

- Card: `--surface`, border 1 px `--line`, radius `--radius-xl`, `--shadow-2`, padding 12 px 12 px 8 px.
- Textarea: auto-grows from 1 line (26 px) to 12 lines, then scrolls; Inter 16/26; placeholder "Ask anything, or drop files" (`--muted`).
- Bottom row (height 36 px): left: attach IconButton (paperclip), mode selector (segmented: Auto, Fast, Think, Deep, Agent; tooltip explains each in one line), tools menu (web, code, connectors); right: cost estimate pill (appears after 600 ms of no typing, shows "about $0.004", click opens estimate details), model chip (only when a model is pinned), send button.
- Send button: 36 px circle, primary; icon arrow-up 18 px; disabled when text is empty and no files; during a run it becomes a **Stop** button (square icon, `--ink` background, white icon) with `aria-label="Stop"`.
- Keys: Enter sends; Shift+Enter new line; Cmd/Ctrl+Enter sends even in multi-line IME mode; Esc while running asks "Stop this answer?" only if the run is longer than 10 s, otherwise stops directly.
- Attachments: file chips above the textarea (section 5.9); paste of images or files adds them; drag-and-drop shows a full-window overlay "Drop files to add them" (`--overlay` + dashed 2 px `--accent` border box, radius 18 px).

### 5.5 Messages

- **User message:** right-aligned bubble, max-width 85% of the column, background `--surface-2`, radius 18 px (bottom-right 6 px), padding 10 px 14 px, Inter 16/26 `--ink`. Hover actions below (copy, edit): IconButtons 28 px, appear on hover and focus-within.
- **Assistant message:** no bubble; full column width; Source Serif 4 16/26 `--ink`; paragraphs 12 px apart. Above it: the Thinking panel (section 7). Below it: action row (copy, retry with mode menu, thumbs up, thumbs down, share), and a meta line in 12 px `--muted`: "Think · 3 models · 14 s · $0.0061". The meta line is hidden if the user turns off costs.

### 5.6 Markdown typography (assistant prose)

| Element | Style |
|---|---|
| h1 / h2 / h3 / h4 | Inter (not serif) 28/22/19/17 px, weight 600, margin top 24/20/16/14 px, bottom 8 px |
| p | serif 16/26, margin 0 0 12 px |
| lists | 24 px indent; item spacing 4 px; nested lists 2 px top margin |
| inline code | mono 0.92em, background `--surface-2`, padding 1 px 5 px, radius 6 px |
| blockquote | 3 px left border `--line-strong`, padding-left 14 px, `--ink-soft` |
| table | Inter 14/20; header background `--surface-2`, 600; cell padding 8 px 12 px; border 1 px `--line`; horizontal scroll inside a wrapper on overflow; numeric columns right-aligned with tabular numbers |
| link | `--accent`, underline on hover; external links get a 12 px external icon |
| math | KaTeX, display math centered with 12 px vertical margin; horizontal scroll if wide |
| hr | 1 px `--line-soft`, 24 px margin |

### 5.7 Code block

Container `--surface-2`, radius `--radius-l`, border 1 px `--line-soft`. Header 36 px: language label (12 px 500 `--muted`), right side: "Copy" ghost sm button (shows "Copied" with check icon for 1.5 s), "Open in panel" for blocks over 30 lines. Body: mono 13/20, padding 12 px 16 px, Shiki highlighting (theme `github-light` / `github-dark-dimmed`), max height 480 px with "Show all N lines" button; horizontal scroll, no wrapping by default (toggle wrap in header menu).

### 5.8 Citation chip

Inline after the sentence: pill, height 20 px, padding 0 6 px, 12 px 500, background `--surface-2`, border 1 px `--line`, radius full. Content: "[1]" for web, "p.14" for files. Hover or focus opens a popover (max width 360 px): title, quoted passage (serif 14/22, max 4 lines), source line with domain or file name; click opens the URL in a new tab or the PDF viewer at that page with the passage highlighted.

### 5.9 File chip

Height 40 px, max width 260 px, radius `--radius-m`, border 1 px `--line`, background `--surface`. Left: 28 px file-type icon tile (PDF red-orange, DOC blue, XLS green, PPT orange, image thumbnail when available). Middle: name (13 px 500, middle truncation keeps extension) and status line (12 px `--muted`): "Reading... 34%", "Ready · 52 pages", "Scanned: 3 weak pages". Right: remove IconButton 24 px. While processing, a 2 px progress bar along the bottom edge in `--accent`.

### 5.10 Dialog, popover, menu, tooltip, toast

- Dialog: width 480 px (sm), 640 px (md), 880 px (lg, model picker); radius `--radius-xl`; padding 24 px; title `--t-h3`; footer buttons right-aligned (secondary then primary); backdrop `--overlay`; enters with opacity and translateY(8 px) 260 ms; Esc and backdrop click close (except during a destructive confirmation); focus trapped; returns focus to the trigger.
- Popover and dropdown menu: `--surface`, border 1 px `--line`, `--shadow-3`, radius 12 px, padding 4 px; menu items 32 px tall, 13 px, radius 8 px, hover `--hover`; destructive items `--danger`.
- Tooltip: `--ink` background, `--ground` text, 12/16, padding 4 px 8 px, radius 6 px, delay 400 ms open, 0 ms close, max width 260 px.
- Toast: bottom-left (desktop) or top (mobile); width 360 px; `--surface`, `--shadow-3`, radius 12 px; icon + title (14 px 600) + text (13 px); auto-dismiss 5 s (errors stay until closed); max 3 stacked.

## 6. Sidebar (`components/layout/Sidebar.tsx`)

- Top: product mark (24 px) + name; collapse IconButton.
- "New chat" button (secondary md, full width, plus icon, shortcut `Cmd/Ctrl + K` then N or `Cmd/Ctrl + Shift + O`).
- Search field (32 px) filtering chats (server search after 300 ms debounce).
- Sections: Projects (collapsible), Recent chats grouped by Today, Yesterday, Previous 7 days, Older.
- Chat row: 34 px tall, padding 0 10 px, 13 px, single-line ellipsis; active row background `--hover` with 500 weight; hover shows a "more" IconButton (rename, move to project, delete).
- Bottom: user avatar (28 px), name, plan badge; menu: Settings, Usage, Theme, Sign out. Monthly budget mini-bar (4 px tall, `--accent`, `--warning` above 70%, `--danger` above 90%).

## 7. Thinking panel (`components/chat/ThinkingPanel.tsx`)

The user sees *how* the answer was made without raw chains of thought.

### 7.1 Collapsed state (default after completion)

One row, 32 px: chevron, sparkle icon, text (14 px 500): "Thought with 3 models · verified by code · 14 s" and right side cost pill "$0.0061". Click expands.

### 7.2 Expanded while running

```text
[Triage]   Math, hard, checkable by code                       (12 px muted line)
[Plan]     HIVE team: GLM-5.3 (program), DeepSeek V4.1 Flash (direct), MiMo V2.6 Pro (backward)
[Lanes]    one card per agent (section 7.3)
[Board]    team board (section 7.6), only when the Thought Bus has visible notes
[Readout]  live answer groups with confidence bars (section 7.4)
```

### 7.3 Agent lane card

Height 56 px collapsed, radius 12 px, background `--surface`, border 1 px `--line`, left border 3 px lane color. Row 1: lane dot, model display name (13 px 600), role and strategy chip (12 px, `--surface-2`), status at right: spinner "thinking", "using code", "done", "stopped (already verified)", "failed". Row 2 (12 px `--muted`): latest progress text (max 1 line, ellipsis), tokens, seconds, cost. Click expands to show: reasoning summary (if the provider returned one), tool calls (each as a ToolCall chip with status icon), the final candidate preview, verifier badges.

### 7.4 Readout card

Title "Choosing the answer" (13 px 600). For each answer group: preview text (mono for numbers), horizontal bar (height 6 px, radius 3 px, fill `--accent` proportional to probability), percentage (tabular), badges for checks ("code check passed", "judge: 2 of 2"). When done: decision sentence in plain words, e.g. "Picked 42: two models agree and the code check passed. Confidence 97%."

### 7.5 Verifier badge

Pill 20 px high, 12 px: pass = `--accent-wash` background with check icon; fail = `--danger-wash` with x icon; abstain = `--surface-2` with dash icon. Tooltip shows notes.

### 7.6 Team board (Thought Bus)

List of up to 6 latest visible notes, 13/18: kind icon (fact: book, test: flask, constraint: lock, deadend: ban, subresult: puzzle, stop: octagon), text, agent dot. "Show all" link opens the full list in a popover.

### 7.7 Plan widget (agent mode)

Card with header "Plan · v2" and progress "4 of 9 done". Milestones as small headers (12 px 600 uppercase `--muted`, letter spacing 0.04em). Tasks as rows (32 px): status icon (empty circle todo, half circle running with 1.2 s rotation, check done, x failed, dash skipped), title 13 px, right side cost when done. While waiting for approval: footer with "Edit" (secondary) and "Approve and run" (primary), plus estimate text "about $0.42, 3 to 6 minutes".

## 8. Inline cards in the chat

- **Permission card:** border 1 px `--warning`, background `--warning-wash`, radius 12 px, padding 12 px 14 px. Title "Allow this action?" (14 px 600). Body: tool name, what will happen in plain words, target. Buttons: "Deny" (ghost), "Allow once" (secondary), "Always allow in this chat" (primary). Keyboard: Enter = Allow once.
- **Clarify card:** question (15 px 500), up to 4 option buttons (secondary md, wrap), free-text input with send.
- **Budget card:** when a run would exceed the cap: estimate, cap, buttons "Run cheaper" and "Allow up to $X once".
- **Error card:** `--danger-wash`, plain message, "Retry" button; partial results stay visible above it.

## 9. Artifact panel (`components/artifacts/ArtifactPanel.tsx`)

- Header (48 px, bottom border `--line-soft`): type icon (16 px), title (14 px 600, click to rename), version selector ("v3 / 3" with prev/next IconButtons), Preview/Code segmented control (for html, react, markdown, svg, mermaid, chart), copy, download menu (formats from 11 section 1), open in new tab, close.
- Viewer area: `--surface` background; for iframes a white canvas; loading skeleton (shimmer 1.2 s linear, disabled under reduced motion).
- Footer (32 px, 12 px `--muted`): check status ("Rendered · 10 slides · no errors" with green dot, or error summary with red dot and "Show errors"), file size.
- Slide viewer: left thumbnail rail 120 px wide (16:9 thumbnails, current outlined 2 px `--accent`), main slide centered with 24 px padding, arrow keys navigate.
- Sheet viewer: sheet tabs bottom (28 px), grid with frozen header row, 13 px mono numbers, column widths from the file.
- PDF viewer: pdf.js with page thumbnails toggle, zoom (fit width default), search, highlight for citation jumps.
- Code viewer: CodeMirror 6, read-only by default, "Edit" toggles editing; saving creates a new version (Cmd/Ctrl+S).

## 10. Model picker dialog (lg)

Search field; filters: open weights only, capability chips (tools, vision, reasoning), price slider; table columns: Model (name + vendor), Context, Price in/out per M (tabular), Strengths (chips from router stats: "math", "code"), Status. Row click pins the model for this chat (shows a chip in the composer). Unavailable models are greyed with the reason in a tooltip.

## 11. Settings

Left nav (General, Models and modes, Memory, Connectors, Skills, Usage and budget, Data and privacy). Each page: title `--t-h2`, sections separated by 32 px, each section with a 15 px 600 title and 13 px `--muted` description.

- General: theme, language, default mode, show thinking (collapsed, expanded, hidden), show costs.
- Models and modes: allow frontier referee (HIVE-Max) switch with explanation, auto-approve limit, private mode.
- Memory: list of facts (edit, delete), memory on/off, export, import.
- Connectors: catalog cards (logo, name, description, Connect button), connected servers with tools and pin status.
- Skills: search and browse the 319 skills by category; upload a skill; enable or disable user skills.
- Usage and budget: this month bar, by day chart, by kind, top runs, monthly cap editor.
- Data and privacy: delete all data, download data, retention info.

## 12. Empty state (new chat)

Centered column, top offset 22vh: greeting in serif 32/40 ("Good evening, Talha" by local time), below 8 px a 15 px `--muted` line "What should we think about?". Composer directly below (same component). Under it, 4 suggestion chips (secondary sm, icon + 3 to 5 words), chosen from the user's recent topics or defaults ("Solve a hard math problem", "Analyze a spreadsheet", "Make a slide deck", "Research a topic").

## 13. Accessibility (WCAG 2.2 AA)

1. Contrast: text 4.5:1, large text and UI parts 3:1 (tokens above are checked; CI runs axe-core on every screen).
2. Every interactive element reachable by keyboard in visual order; visible focus ring.
3. Target size at least 24 x 24 px (AA), 40 x 40 px on touch.
4. Streaming answers: the message container has `aria-busy="true"` while streaming; a polite live region announces "Answer ready" (not every token). Thinking panel updates are not announced except errors and permission requests (assertive).
5. Dialogs: focus trap, `aria-modal`, labelled by title.
6. All icons decorative (`aria-hidden`) unless they are the only content of a button, then `aria-label`.
7. Respect reduced motion and forced-colors mode (borders stay visible).

## 14. Keyboard shortcuts

| Keys | Action |
|---|---|
| Cmd/Ctrl + K | Command menu (search chats, actions) |
| Cmd/Ctrl + Shift + O | New chat |
| Cmd/Ctrl + . | Toggle sidebar |
| Cmd/Ctrl + \ | Toggle artifact panel |
| Cmd/Ctrl + / | Show shortcuts |
| Esc | Stop run (when composer focused and running), close dialog |
| Up arrow in empty composer | Edit last user message |

## 15. Copy rules (words in the UI)

Plain words, sentence case, no jargon. Say "3 models" not "ensemble"; "checked by running code" not "exec verifier". Costs: below $0.01 show 4 decimals ("$0.0042"), otherwise 2 decimals; always "about" for estimates. Times: "14 s", "2 min". Errors say what happened and what the user can do.

## 16. Front-end state and data flow

- `store/run.ts` (Zustand): reduces SSE events into a run view model (pure reducer `reduceRunEvent(state, event)`, unit-tested with recorded event fixtures).
- `lib/sse.ts`: EventSource wrapper with `Last-Event-ID` resume, exponential backoff (0.5 s to 8 s), heartbeat timeout 30 s.
- Types for events generated from `specs/contracts/15-events.schema.json` (`scripts/gen_event_types.ts`, json-schema-to-typescript) so the backend and frontend cannot drift.
- Rendering performance: append deltas to a buffer and flush to React at most every 50 ms; virtualize message lists over 200 messages; Markdown parsing of the streaming answer is incremental (re-parse only the last block).
