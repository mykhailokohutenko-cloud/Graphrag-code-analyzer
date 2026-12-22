# GraphRAG Code Analyzer

**Local-First Topological Code Intelligence, Security Auditor, Visual Logic Diagrams & MCP Server.**

GraphRAG turns any codebase into a scope-aware dependency graph (`AST + PageRank + SQLite FTS5 + Vector Search`), interactive 2D/3D visualizations, 90° orthogonal logic diagrams (`Flowchart`, `Sequence`, `Architecture`), and a zero-noise MCP server for AI coding agents — **running 100% locally at `$0`**, with optional BYOK cloud providers.

---

## Key Capabilities

- **Multi-Language AST & Document Engine**: Python, TypeScript/JavaScript, Java, C#, C/C++, Go, Rust, PHP, SQL (`CREATE TABLE` / `FOREIGN KEY`), Configs (`Dockerfile`, `docker-compose`, GitHub Actions), Markdown & PDF.
- **Interactive 2D Graph & Tree Views**: Radial star layout with overlap relaxation, PageRank sizing, single-file & edge-type filters, custom node limits (`Top-N`), and instant code inspector.
- **Visual Logic Diagrams (`$0` + Optional AI)**:
  - **Flowchart**, **Sequence**, and **Architecture** diagrams rendered locally via strict-CSP Mermaid.
  - 4 directions (`TD`, `BT`, `LR`, `RL`), 90° orthogonal routing (max 2 bends), transitive edge pruning, Pan & Zoom, and depth control up to **120 nodes**.
  - Export diagrams (`.PNG`, `.SVG`, `.MMD`) and 2D graphs (`.PNG`, `.SVG`, `.JSON`) with **Transparent / Dark / White** background selection.
- **Isolated Web UI & Native Desktop App**:
  - **Web UI (`/`)**: Editorial Obsidian & Gold / Ivory & Gold interface, responsive mobile layout (`390px+`), and interactive 3D hero.
  - **Desktop App (`/desktop` + Tauri v2)**: Standalone Dark Graphite IDE shell with native window controls and local sidecar server.
- **3-Stage Security & Architecture Auditor**: OWASP/SAST checks, secret detection, taint flow, cyclomatic complexity, PR blast-radius review, and `.graphrag/rules.md` enforcement.
- **MCP Server (`stdio`)**: Ready-to-use configuration for Cursor, Claude Code, Antigravity, Windsurf, and VS Code.

---

## Quick Start (Local, `$0` — Windows / macOS / Linux)

No paid API keys or email verification required for local usage (`GRAPHRAG_CLOUD_MODE=0` by default).

### 1. Clone & Install

```bash
git clone https://github.com/<YOUR_USERNAME>/graphrag-code-analyzer.git
cd graphrag-code-analyzer

python -m venv .venv
# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -e ".[web,polyglot,dev]"
```

### 2. Launch the Web UI

```bash
graphrag serve . --host 127.0.0.1 --port 8010
```

Open **http://127.0.0.1:8010** in your browser (or **http://127.0.0.1:8010/desktop** for the Desktop IDE view).

### 3. CLI & MCP Commands

```bash
# Index a repository locally ($0 hash embeddings or local Ollama)
graphrag index ./path/to/repo --provider hash

# Query the code graph
graphrag query ./path/to/repo "How is authentication handled?" --hops 2 --max-nodes 12

# Run security & architecture check (CI gate)
graphrag check ./path/to/repo --fail-on-critical

# Generate MCP config for Cursor / Claude Code / Antigravity
graphrag mcp-config ./path/to/repo --provider hash

# Start stdio MCP server
graphrag serve-mcp ./path/to/repo --provider hash --auto-index
```

---

## Desktop App (Tauri v2)

```bash
cd desktop
npm install
# Build sidecar (Python) + native executable
npx tauri build
```

---

## Architecture

```text
src/graphrag_analyzer/
├── parsers/          # Python AST, JS/TS, Tree-sitter polyglot, SQL, Configs, PDF
├── graph/            # Scope-aware NetworkX DiGraph builder + PageRank
├── storage/          # Transactional SQLite (WAL + FTS5) + float32 NumPy BLOBs
├── retrieval/        # Hybrid FTS5 + Vector search, Flow tracer, Diagrams IR engine
├── analysis/         # SAST/OWASP auditor, Health score, PR diff blast-radius
├── providers/        # Local (hash, Ollama, HF) & Cloud BYOK (Gemini, OpenAI-compat)
├── mcp_server.py     # MCP stdio server for AI coding agents
└── web/
    ├── app.py        # FastAPI backend & REST API
    ├── site/         # Isolated Website UI (/)
    ├── desktop_ui/   # Isolated Desktop IDE UI (/desktop)
    └── shared/       # Shared Mermaid bundle, Diagram Studio, fonts, icons
```

---

## Verification

```bash
ruff check .
pytest -q
```

---

## License

Apache-2.0
