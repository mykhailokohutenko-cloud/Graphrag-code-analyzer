# GraphRAG v2 Benchmark & Structural Comparison (Diploma)

## 1. Structural Graph Quality: Legacy v1 vs New v2 Core

Measured on the exact same target source files (`requests/models.py`, `flask/app.py + ctx.py`, `httpx/_client.py + _models.py`):

| Repository | v1 Nodes | v2 Nodes | v1 `calls` Edges | v2 `calls` Edges | Noise Reduction | v2 `exact` Edges |
|---|---:|---:|---:|---:|---:|---:|
| `psf/requests` | 49 | 48 | 24 | 23 | -4.2% | 68 / 69 (98.6%) |
| `pallets/flask` | 70 | 68 | 63 | 56 | -11.1% | 94 / 113 (83.2%) |
| `encode/httpx` | 178 | 178 | 315 | **138** | **-56.2%** | 271 / 299 (90.6%) |

**Key structural improvements in v2:**
1. **Scope-aware call resolution** eliminated 177 spurious cross-class `calls` edges in `httpx` (e.g., unrelated `Client.close` / `Response.close` / `Stream.close` collisions).
2. **Class skeletons** removed duplicate method bodies from class nodes, reducing context bloat when both a class and its methods are retrieved.
3. **Canonical `entity_type` attribute** fixed the v1 `node_type`/`entity_type` mismatch so node types now appear in embeddings and context headers.

## 2. Offline Smoke Benchmark (`hash:bow-128`)

- Run command: `python diploma/ablation_recall.py --provider hash --output diploma/results/benchmark_v2_hash.json`
- Compression ratio with class skeletons: `requests` **2.99×** (66.5%), `flask` **23.0×** (95.7%), `httpx` **13.43×** (92.6%).
- Recall@8 on Russian queries with lexical `hash:bow-128` is near 0.00–0.43 (expected, because ASCII token hashing cannot bridge Russian queries to English code identifiers).
- **Next step for semantic model comparison:** run the same script with live cloud/local semantic providers:
  ```bash
  python diploma/ablation_recall.py --provider gemini --model gemini-embedding-001 --output diploma/results/benchmark_gemini.json
  python diploma/ablation_recall.py --provider ollama --model nomic-embed-text --output diploma/results/benchmark_ollama.json
  python diploma/plot_results.py --input diploma/results/benchmark_gemini.json
  ```
