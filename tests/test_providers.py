from __future__ import annotations

import os
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from graphrag_analyzer.providers.base import ProviderError
from graphrag_analyzer.providers.local import HashEmbeddingProvider, OllamaEmbeddingProvider
from graphrag_analyzer.providers.openai_compat import OpenAICompatEmbeddingProvider
from graphrag_analyzer.providers.registry import get_embedding_provider, list_models


class TestProviders(unittest.TestCase):
    def test_list_models_has_recommended_default_and_all_providers(self) -> None:
        models = list_models()
        providers = {m.provider for m in models}
        self.assertTrue({"gemini", "openai", "ollama", "local-hf"}.issubset(providers))
        recommended_emb = [m for m in models if m.kind == "embedding" and m.recommended]
        self.assertEqual(len(recommended_emb), 1)

    def test_missing_api_key_raises_provider_error(self) -> None:
        with patch("graphrag_analyzer.config.load_dotenv"), patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ProviderError) as ctx:
                get_embedding_provider(provider="gemini", model="gemini-embedding-001", api_key=None)
            self.assertIn("GEMINI_API_KEY", str(ctx.exception))

            with self.assertRaises(ProviderError) as ctx2:
                get_embedding_provider(provider="openai", model="text-embedding-3-small", api_key=None)
            self.assertIn("OPENAI_API_KEY", str(ctx2.exception))

    def test_ollama_provider_parses_http_response(self) -> None:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"embeddings": [[0.1, 0.2, 0.3], [0.4, 0.5, 0.6]]}
        mock_resp.raise_for_status.return_value = None

        with patch("httpx.Client.post", return_value=mock_resp):
            prov = OllamaEmbeddingProvider(model="nomic-embed-text", base_url="http://localhost:11434")
            vecs = prov.embed(["hello", "world"])

        self.assertEqual(len(vecs), 2)
        self.assertEqual(vecs[0].dtype, np.float32)
        self.assertTrue(np.allclose(vecs[1], np.array([0.4, 0.5, 0.6], dtype=np.float32)))
        self.assertEqual(prov.model_key, "ollama:nomic-embed-text")

    def test_openai_compat_provider_parses_batch_embeddings(self) -> None:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "data": [
                {"index": 1, "embedding": [0.5, 0.5]},
                {"index": 0, "embedding": [1.0, 0.0]},
            ]
        }
        mock_resp.raise_for_status.return_value = None

        with patch("httpx.Client.post", return_value=mock_resp) as mock_post:
            prov = OpenAICompatEmbeddingProvider(
                model="text-embedding-3-small",
                api_key="sk-test-byok",
                base_url="https://custom.endpoint/v1",
            )
            vecs = prov.embed(["first", "second"])

        self.assertEqual(len(vecs), 2)
        self.assertTrue(np.allclose(vecs[0], np.array([1.0, 0.0], dtype=np.float32)))
        self.assertTrue(np.allclose(vecs[1], np.array([0.5, 0.5], dtype=np.float32)))
        call_kwargs = mock_post.call_args.kwargs
        self.assertEqual(call_kwargs["headers"]["Authorization"], "Bearer sk-test-byok")

    def test_hash_embedding_provider_deterministic(self) -> None:
        prov = HashEmbeddingProvider(dim=32)
        v1 = prov.embed(["def foo(): pass"])[0]
        v2 = prov.embed(["def foo(): pass"])[0]
        v3 = prov.embed(["class Bar: pass"])[0]
        self.assertEqual(v1.shape, (32,))
        self.assertTrue(np.allclose(v1, v2))
        self.assertFalse(np.allclose(v1, v3))
        self.assertAlmostEqual(float(np.linalg.norm(v1)), 1.0, places=5)

    def test_gemini_llm_failover_and_cache(self) -> None:
        from types import SimpleNamespace

        from graphrag_analyzer.providers.gemini import GeminiLLMProvider, clear_gemini_model_cache

        clear_gemini_model_cache()
        calls: list[str] = []

        def fake_generate(model: str, contents: str):
            calls.append(model)
            if model == "gemini-3.6-flash":
                raise RuntimeError("404 NOT_FOUND: model no longer available")
            return SimpleNamespace(text="OK_FALLBACK")

        fake_client = SimpleNamespace(
            models=SimpleNamespace(generate_content=fake_generate, list=lambda: [])
        )
        with patch("google.genai.Client", return_value=fake_client):
            llm = GeminiLLMProvider(model="gemini-3.6-flash", api_key="fake-key-test")
            out1 = llm.generate("hi")
            out2 = llm.generate("hi again")

        self.assertEqual(out1, "OK_FALLBACK")
        self.assertEqual(out2, "OK_FALLBACK")
        self.assertEqual(llm.active_model, "gemini-3.5-flash")
        # Second call uses cached working model directly without retrying the dead one
        self.assertEqual(calls, ["gemini-3.6-flash", "gemini-3.5-flash", "gemini-3.5-flash"])
        clear_gemini_model_cache()

    def test_gemini_llm_dynamic_discovery_when_all_static_404(self) -> None:
        from types import SimpleNamespace

        from graphrag_analyzer.providers.gemini import GeminiLLMProvider, clear_gemini_model_cache

        clear_gemini_model_cache()

        def fake_generate(model: str, contents: str):
            if model == "gemini-4.0-flash":
                return SimpleNamespace(text="OK_4_0")
            raise RuntimeError("404 NOT_FOUND")

        discovered = [
            SimpleNamespace(name="models/gemini-4.0-flash-image", supported_actions=["generateContent"]),
            SimpleNamespace(name="models/gemini-4.0-flash", supported_actions=["generateContent"]),
            SimpleNamespace(name="models/gemini-2.0-flash", supported_actions=["generateContent"]),
        ]
        fake_client = SimpleNamespace(
            models=SimpleNamespace(generate_content=fake_generate, list=lambda: discovered)
        )
        with patch("google.genai.Client", return_value=fake_client):
            llm = GeminiLLMProvider(model="gemini-3.6-flash", api_key="fake-key-test")
            out = llm.generate("hi")

        self.assertEqual(out, "OK_4_0")
        self.assertEqual(llm.active_model, "gemini-4.0-flash")
        clear_gemini_model_cache()

    def test_providers_health_endpoint(self) -> None:
        import tempfile
        from pathlib import Path

        from fastapi.testclient import TestClient

        from graphrag_analyzer.web.app import create_app

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            app = create_app(repo_path=repo, db_path=Path(tmp) / "index.db", default_provider="hash")
            client = TestClient(app)
            resp = client.get("/api/providers/health")
            self.assertEqual(resp.status_code, 200)
            ids = {p["id"] for p in resp.json()["providers"]}
            self.assertIn("gemini_llm", ids)
            self.assertIn("cohere", ids)


if __name__ == "__main__":
    unittest.main()
