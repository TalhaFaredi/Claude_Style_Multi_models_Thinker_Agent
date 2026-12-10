# 10. Files: reading in seconds, answering with citations, and creating documents

## 1. Speed targets

| Case | Target p50 | Target p95 |
|---|---|---|
| Upload of a 50-page text PDF to "ready to answer" | 2.5 s | 5 s |
| Same, to first streamed answer token | 4 s | 8 s |
| 300-page text PDF to first answer | 7 s | 15 s |
| Scanned 20-page PDF (local OCR) to first answer | 20 s | 40 s |
| Follow-up question on an ingested file, time to first token | 1.5 s | 3 s |

Trick: we do **not** wait for full indexing. The first answer uses the fast text and CAG (whole document in a cached prompt) when the file is small enough; rich parsing (tables, figures, embeddings) continues in the background.

## 2. Ingest state machine (`files/ingest.py`)

```mermaid
stateDiagram-v2
  [*] --> uploaded: signed upload to storage
  uploaded --> detected: sniff type, size, pages, text layer, sha256
  detected --> duplicate: same sha256 already parsed for this user
  duplicate --> ready
  detected --> fast_text: text layer present
  detected --> ocr_needed: no text layer
  fast_text --> ready_fast: pages text saved, doc tokens counted
  ocr_needed --> ocr: local RapidOCR (parallel pages)
  ocr --> ready_fast
  ready_fast --> enriching: background tables, figures, card, chunks, embeddings
  enriching --> ready: index complete
  ready --> [*]
```

Each transition emits `file.status` events. The composer shows a chip with a progress ring; the user may send the question at `ready_fast`.

Steps:

1. **Upload:** browser asks `POST /v1/files` for a signed URL, uploads directly to Supabase Storage (no API bandwidth), then calls `POST /v1/files/{id}/ingest`.
2. **Detect (under 300 ms):** libmagic sniff (never trust the extension), size limit (100 MB default), sha256, page count, text layer check on the first 3 pages.
3. **Fast text (PDF):** pypdfium2 text extraction, pages in parallel (process pool, 8 workers): about 5 to 20 ms per page. Save to `file_pages`. Count tokens.
4. **OCR:** RapidOCR on rendered pages (local, free). Pages with low OCR confidence are marked `weak`. A paid vision reader (Kimi K3.1 Pro or Gemini Flash) is offered with a price estimate, never used without approval (v3 rule).
5. **Enrich (background, `q:ingest`):** pdfplumber tables -> Markdown tables with header rows; optional Docling layout model for complex layouts; figure detection -> optional vision description on demand; document card (summary, outline, key numbers) by a cheap model; structure-aware chunks; embeddings in batches of 128; BM25 index.
6. **Other formats:** DOCX (python-docx, keep headings and tables), PPTX (python-pptx, slide by slide with notes), XLSX/CSV (openpyxl/pandas: sheet summaries, column types, first rows, and the full data available to `code_exec`), HTML (readability extraction), images (OCR + optional vision), audio (transcribe), code archives (file tree + language stats; files available in the workspace).

## 3. CAG or RAG (`files/cag.py`)

Decision (formula and break-even in 04 M15):

| Document tokens D (all files in the chat) | Mode |
|---|---|
| D <= 40,000 | **CAG**: put the whole text into layer L3 (cached). Every question sees everything. |
| 40,000 < D <= 200,000 | **CAG first, then hybrid:** first question with CAG (no wait for embeddings). Follow-ups: RAG for narrow questions, CAG for whole-document questions ("summarize", "compare all sections"), decided by triage `task_type`. |
| D > 200,000 | **RAG** with document cards in L3 |

CAG requires a model whose context fits D plus history; the router filters models by context length. The document text is inserted in a fixed order (by upload time) so the prefix stays stable while the chat continues.

## 4. Chunking (`files/chunk.py`)

- Structure-aware: split on headings, then paragraphs; target 500 tokens, max 800, overlap 15% (only within a section).
- Tables are never split across chunks if under 1,500 tokens; larger tables are split by rows with the header repeated.
- Each chunk gets a **context header** (file name, section path, page range): "Annual Report 2025 > Risks > Currency risk (p. 14-15)". This header is embedded with the text (contextual retrieval).
- Store `chunk_id, file_id, page_start, page_end, section_path, text, tokens, embedding (vector), tsv (tsvector)`.

## 5. Retrieval (`files/retrieve.py`)

1. Query rewrite only if the question refers to earlier turns ("what about the second one?"): cheap model, cached.
2. Dense: pgvector HNSW cosine, top 40, filtered by chat's files.
3. Sparse: Postgres full-text `websearch_to_tsquery`, top 40.
4. Fuse with reciprocal rank fusion (k = 60).
5. Rerank top 24 with a cheap cross-family model in one call (JSON: list of chunk ids with scores), keep top 8 (about 4,000 tokens). Skip rerank when the top fused results are very confident (score gap).
6. Expand: if a chunk is a table fragment, add the table header chunk; add neighbor chunk if the answer may cross a boundary.
7. Answer prompt shows chunks with ids `[F2 p.14]`; the model must cite them; the citation verifier checks each cited id exists and supports the claim.

## 6. Citations

- Documents: `[file name, p. N]` linking to the PDF viewer at that page with the passage highlighted (we store character offsets per page).
- Web: numbered footnotes with title and URL.
- The UI renders citation chips; hovering shows the quoted passage.

## 7. Creating files (artifact builders, `artifacts/builders/`)

All builders run inside the sandbox. Each has an input schema, a build function, and checks.

| Output | Builder | Input the model writes | Checks after build |
|---|---|---|---|
| PDF report | HTML + CSS -> WeasyPrint (default) or Typst for math-heavy reports | Markdown or HTML with a chosen theme | Opens, page count as requested, fonts embedded, no overflow, links valid |
| Word (.docx) | python-docx with a template (styles: Title, Heading 1-3, Body, Table Grid) | Structured JSON (sections, paragraphs, tables, images) or Markdown | Opens in LibreOffice, headings present, page count |
| PowerPoint (.pptx) | python-pptx with layout templates (title, two-column, chart, image, quote, closing) | Slide JSON: layout, title, bullets (max 6, max 12 words each), chart data, speaker notes | Renders to PDF via LibreOffice; no text overflow (measured by rendering), slide count |
| Excel (.xlsx) | openpyxl (formulas) or XlsxWriter (formatting, charts) | Sheet JSON with cells, formulas, formats | Formulas recalculate in LibreOffice, no `#REF!` or `#DIV/0!`, named ranges valid |
| HTML page or app | Single-file HTML or React (Vite build) | Code | Renders in headless Chromium, no console errors, mobile width check |
| Chart | Vega-Lite spec (preferred, safe) or matplotlib code | Spec or code | Renders; axis labels; colors pass contrast |
| Diagram | Mermaid or Graphviz | Text | Renders without syntax errors |
| Markdown or text | direct | Text | Length target |
| Code project | files in workspace, zipped | Files | Tests pass, lints pass |

Quality rules for documents (in the matching skills too):

1. Body text 11 to 12 pt; never shrink fonts to meet page limits; cut words instead and say what was cut (keep safety warnings, numbers, limits, fees whole).
2. Every number in a report has a source or a calculation.
3. Previews: every file gets a PNG thumbnail of page 1 and a PDF preview for the panel.

## 8. Caching for files

- Parsed pages are keyed by `(file sha256, parser version)`: the same file uploaded again in any chat costs nothing to re-read.
- Embeddings keyed by `(embedding model, sha256 of chunk text)`.
- Document cards keyed by `(file sha256, card prompt version)`.
- CAG prefixes are naturally reused through provider prompt caching within 5 to 60 minutes; for long sessions, the system re-warms the cache with a cheap 1-token call only if the user is active and the expected next-question saving is larger than the warm-up cost.
