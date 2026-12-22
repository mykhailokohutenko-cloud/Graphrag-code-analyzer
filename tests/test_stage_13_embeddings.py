from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from graphrag_analyzer.providers.base import ProviderError
from graphrag_analyzer.providers.registry import get_embedding_provider, list_models
from graphrag_analyzer.storage.quantization import dequantize_int8, quantize_int8, truncate_matryoshka


class Stage13CodeEmbeddingsAndQuantizationTests(unittest.TestCase):
    def test_specialized_code_providers_in_catalog_and_registry(self) -> None:
        models = list_models()
        providers = {m.provider for m in models}
        self.assertTrue({"mistral", "voyage", "jina", "cohere", "ollama"}.issubset(providers))

        # Instantiate each specialized adapter with explicit BYOK key
        with patch.dict(os.environ, {"GRAPHRAG_OFFLINE": "0"}):
            for prov_name, expected_prefix in [
                ("mistral", "mistral:codestral-embed"),
                ("voyage", "voyage:voyage-code-3"),
                ("jina", "jina:jina-embeddings-v3"),
                ("cohere", "cohere:embed-v4.0"),
            ]:
                p = get_embedding_provider(provider=prov_name, api_key="test-key-123456")
                self.assertEqual(p.model_key, expected_prefix)

            # Missing key raises clean ProviderError
            with self.assertRaises(ProviderError):
                get_embedding_provider(provider="mistral", api_key="")

    def test_matryoshka_truncation_and_int8_quantization_preserves_cosine(self) -> None:
        rng = np.random.default_rng(42)
        mat = rng.normal(size=(20, 512)).astype(np.float32)

        trunc = truncate_matryoshka(mat, target_dim=128)
        self.assertEqual(trunc.shape, (20, 128))
        norms = np.linalg.norm(trunc, axis=1)
        np.testing.assert_allclose(norms, np.ones(20), atol=1e-5)

        q, scales = quantize_int8(trunc)
        self.assertEqual(q.dtype, np.int8)
        self.assertLess(q.nbytes, trunc.nbytes // 2)
        recon = dequantize_int8(q, scales)
        cos = np.sum(trunc * recon, axis=1) / (np.linalg.norm(trunc, axis=1) * np.linalg.norm(recon, axis=1))
        self.assertGreater(float(np.mean(cos)), 0.995)

    def test_cross_lingual_benchmark_runs_cleanly_on_hash_baseline(self) -> None:
        import sys

        bench_dir = Path(__file__).resolve().parents[1] / "benchmarks"
        sys.path.insert(0, str(bench_dir))
        try:
            import eval_embeddings

            res = eval_embeddings.evaluate_provider(
                Path(__file__).resolve().parents[1] / "src" / "graphrag_analyzer",
                "hash",
            )
            self.assertEqual(res["model_key"], "hash:bow-128")
            self.assertGreater(res["nodes"], 50)
            self.assertGreater(res["int8_cosine_retention"], 0.99)
            self.assertLess(res["int8_kb"], res["f32_kb"])
        finally:
            if str(bench_dir) in sys.path:
                sys.path.remove(str(bench_dir))


if __name__ == "__main__":
    unittest.main()
