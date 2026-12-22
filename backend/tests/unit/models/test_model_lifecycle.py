"""Unit tests for ML model manifest, single-flight initialization, activation contracts, and readiness."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import sentence_transformers
import transformers
from httpx import ASGITransport, AsyncClient

from tathvyn.api.app import create_app


@pytest.mark.asyncio
async def test_nli_concurrent_load_single_flight_and_model_key_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Concurrent inference loads a model key once, and distinct models get isolated instances."""
    from tathvyn.models import manifest
    from tathvyn.models import nli as nli_mod

    manifest.reset_model_runtime_state()
    load_calls: list[str] = []

    def fake_pipeline(task: str, model: str, **kwargs: object) -> MagicMock:
        load_calls.append(model)
        mock_pipe = MagicMock()
        mock_pipe.model = SimpleNamespace(
            config=SimpleNamespace(id2label={0: "CONTRADICTION", 1: "ENTAILMENT", 2: "NEUTRAL"})
        )
        mock_pipe.tokenizer = None
        mock_pipe.return_value = [[
            {"label": "ENTAILMENT", "score": 0.90},
            {"label": "NEUTRAL", "score": 0.08},
            {"label": "CONTRADICTION", "score": 0.02},
        ]]
        return mock_pipe

    monkeypatch.setattr(transformers, "pipeline", fake_pipeline)
    nli_a1 = nli_mod.DeBERTaNLIModel(model_name="model-alpha", device="cpu")
    nli_a2 = nli_mod.DeBERTaNLIModel(model_name="model-alpha", device="cpu")
    nli_b = nli_mod.DeBERTaNLIModel(model_name="model-beta", device="cpu")

    await asyncio.gather(
        nli_a1.predict_stance("p1", "h1"),
        nli_a2.predict_stance("p2", "h2"),
        nli_b.predict_stance("p3", "h3"),
    )

    assert load_calls.count("model-alpha") == 1
    assert load_calls.count("model-beta") == 1
    reg = manifest.get_model_runtime_manifest()
    assert reg["nli:model-alpha:cpu"].status == manifest.ModelStatus.READY
    assert reg["nli:model-beta:cpu"].label_map == {0: "CONTRADICTION", 1: "ENTAILMENT", 2: "NEUTRAL"}


@pytest.mark.asyncio
async def test_nli_load_failure_recovers_after_backoff_and_reports_degraded_readiness(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Transient model load failures surface DEGRADED readiness and allow retry after backoff."""
    from tathvyn.models import manifest
    from tathvyn.models import nli as nli_mod

    manifest.reset_model_runtime_state()
    attempts = {"count": 0}

    def flaky_pipeline(task: str, model: str, **kwargs: object) -> MagicMock:
        attempts["count"] += 1
        if attempts["count"] <= 2:
            raise OSError("Weights temporarily unavailable")
        mock_pipe = MagicMock()
        mock_pipe.model = SimpleNamespace(
            config=SimpleNamespace(id2label={0: "ENTAILMENT", 1: "NEUTRAL", 2: "CONTRADICTION"})
        )
        mock_pipe.tokenizer = None
        mock_pipe.return_value = [[]]
        return mock_pipe

    monkeypatch.setattr(transformers, "pipeline", flaky_pipeline)
    model = nli_mod.DeBERTaNLIModel(model_name="flaky-nli", device="cpu")

    assert model._get_pipeline() is None
    probe_down = nli_mod.probe_nli_model(model_name="flaky-nli", device="cpu")
    assert probe_down["status"] == "DEGRADED"
    assert probe_down["fallback"] is True

    manifest.expire_retry_backoff("nli:flaky-nli:cpu")
    assert model._get_pipeline() is not None
    probe_up = nli_mod.probe_nli_model(model_name="flaky-nli", device="cpu")
    assert probe_up["status"] == "READY"
    assert probe_up["fallback"] is False


@pytest.mark.asyncio
async def test_reranker_skips_double_sigmoid_when_model_outputs_probabilities(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CrossEncoder outputs already transformed via Sigmoid activation must not be sigmoid-compressed twice."""
    from tathvyn.models import manifest
    from tathvyn.models import reranker as rr_mod

    manifest.reset_model_runtime_state()

    class _FakeProbCrossEncoder:
        def __init__(self, *args: object, **kwargs: object) -> None:
            class Sigmoid:
                pass
            self.activation_fn = Sigmoid()

        def predict(self, pairs: list[list[str]], batch_size: int = 16) -> list[float]:
            return [0.92, 0.15]

    monkeypatch.setattr(sentence_transformers, "CrossEncoder", _FakeProbCrossEncoder)
    rr = rr_mod.BGERerankerModel(model_name="prob-reranker", device="cpu")
    ranked = await rr.rerank("query", [("p1", "doc one"), ("p2", "doc two")], top_k=2)
    assert ranked[0].relevance_score == pytest.approx(0.92, abs=1e-4)
    assert ranked[1].relevance_score == pytest.approx(0.15, abs=1e-4)


@pytest.mark.asyncio
async def test_readiness_endpoint_honestly_reports_degraded_when_nli_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Readiness probe returns status='degraded' when active NLI model cannot load."""
    import tathvyn.api.v1.routes as routes_mod
    from tathvyn.models import nli as nli_mod

    monkeypatch.setattr(
        nli_mod,
        "probe_nli_model",
        lambda *args, **kwargs: {
            "nli_model": "unavailable",
            "status": "DEGRADED",
            "mode": "unavailable",
            "fallback": True,
        },
    )
    monkeypatch.setattr(routes_mod, "probe_nli_model", nli_mod.probe_nli_model)
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/health/ready")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "degraded"
