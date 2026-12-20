import json

import httpx
import pytest

from app.core.config import Settings
from app.services.recipe_generation import GroqRecipeGenerator, RecipeGenerationError
from app.services.visual_analysis import GroqVisualAnalysisProvider, VisualAnalysisError


SECRET = "provider-secret-for-mocks"


class FakeResponse:
    def __init__(self, status_code=200, content=None, headers=None):
        self.status_code = status_code
        self.content = content
        self.headers = headers or {}

    def json(self):
        if isinstance(self.content, Exception):
            raise self.content
        return {"choices": [{"message": {"content": json.dumps(self.content)}}]}


def mock_post(monkeypatch, response, observed=None):
    def fake_post(url, **kwargs):
        if observed is not None:
            observed.update(url=url, kwargs=kwargs)
        if isinstance(response, Exception):
            raise response
        return response
    monkeypatch.setattr("app.services.visual_analysis.httpx.post", fake_post)
    monkeypatch.setattr("app.services.recipe_generation.httpx.post", fake_post)


def test_groq_visual_analysis_returns_evidence_and_sends_scaled_image(tmp_path, monkeypatch):
    image = tmp_path / "frame.jpg"
    image.write_bytes(b"bounded-jpeg")
    observed = {}
    mock_post(monkeypatch, FakeResponse(content={"observations": [{
        "kind": "ingredient", "label": "carrot", "description": "Orange grated vegetables are visible", "confidence": "medium"
    }]}), observed)
    settings = Settings(groq_api_key=SECRET, visual_analysis_model="qwen/qwen3.8-27b")

    evidence = GroqVisualAnalysisProvider(settings).analyze(
        image, sample_id="sample1", evidence_id="sample1:frame:1", timestamp_seconds=3.5
    )

    assert evidence[0]["evidence_id"] == "sample1:frame:1"
    assert evidence[0]["timestamp_seconds"] == 3.5
    assert observed["kwargs"]["json"]["model"] == "qwen/qwen3.8-27b"
    assert "data:image/jpeg;base64," in observed["kwargs"]["json"]["messages"][1]["content"][1]["image_url"]["url"]
    assert observed["kwargs"]["headers"]["Authorization"] == f"Bearer {SECRET}"


@pytest.mark.parametrize(
    ("response", "code"),
    [
        (FakeResponse(401, {"error": "secret payload"}), "visual_provider_authentication_failed"),
        (FakeResponse(429, {"error": "secret payload"}), "visual_provider_rate_limited"),
        (httpx.ReadTimeout("private request details"), "visual_provider_timeout"),
        (FakeResponse(200, {"unexpected": []}), "visual_provider_malformed_response"),
    ],
)
def test_groq_visual_provider_sanitizes_failures(tmp_path, monkeypatch, response, code):
    image = tmp_path / "frame.jpg"
    image.write_bytes(b"jpeg")
    mock_post(monkeypatch, response)
    provider = GroqVisualAnalysisProvider(Settings(groq_api_key=SECRET))
    with pytest.raises(VisualAnalysisError) as error:
        provider.analyze(image, sample_id="s1", evidence_id="e1")
    assert error.value.code == code
    assert SECRET not in str(error.value)
    assert "private request" not in str(error.value)


def test_visual_429_exposes_only_safe_retry_headers(tmp_path, monkeypatch):
    image = tmp_path / "frame.jpg"
    image.write_bytes(b"jpeg")
    response = FakeResponse(429, {"error": "private prompt content"}, headers={
        "Retry-After": "14", "x-ratelimit-remaining-tokens": "1048",
        "authorization": "Bearer private-secret", "x-request-id": "secret-id",
    })
    mock_post(monkeypatch, response)
    provider = GroqVisualAnalysisProvider(Settings(groq_api_key=SECRET))
    with pytest.raises(VisualAnalysisError) as error:
        provider.analyze(image, sample_id="s1", evidence_id="e1")
    assert error.value.provider_metadata == {
        "retry-after": "14", "x-ratelimit-remaining-tokens": "1048"
    }
    assert SECRET not in repr(error.value.provider_metadata)


def test_recipe_generator_validates_evidence_references(tmp_path, monkeypatch):
    evidence = [{"evidence_id": "s1:transcript:0", "sample_id": "s1", "text": "konchem uppu"}]
    response_data = {
        "recipe_name": "Pepper rasam",
        "languages_detected": ["te"],
        "ingredients": [{
            "name": "salt", "quantity": None, "unit": None, "original_expression": "konchem uppu",
            "confidence": "medium", "evidence_ids": ["s1:transcript:0"],
        }],
        "steps": [],
        "missing_information": ["quantity"],
        "uncertainties": [],
        "warnings": [],
        "review_status": "needs_review",
    }
    observed = {}
    mock_post(monkeypatch, FakeResponse(content=response_data), observed)
    settings = Settings(groq_api_key=SECRET, recipe_generation_model="openai/gpt-oss-20b")

    result = GroqRecipeGenerator(settings).generate("r1", None, evidence, ["s1"])

    assert result.recipe_id == "r1"
    assert result.ingredients[0].quantity is None
    assert result.ingredients[0].original_expression == "konchem uppu"
    assert result.review_status == "needs_review"
    assert observed["kwargs"]["json"]["model"] == "openai/gpt-oss-20b"


def test_recipe_generator_rejects_unreferenced_generated_items(monkeypatch):
    response_data = {
        "recipe_name": None, "languages_detected": [],
        "ingredients": [{"name": "salt", "quantity": "1 cup", "unit": "cup", "original_expression": None,
                         "confidence": "high", "evidence_ids": ["not-a-source"]}],
        "steps": [], "missing_information": [], "uncertainties": [], "warnings": [], "review_status": "needs_review",
    }
    mock_post(monkeypatch, FakeResponse(content=response_data))
    generator = GroqRecipeGenerator(Settings(groq_api_key=SECRET))
    with pytest.raises(RecipeGenerationError) as error:
        generator.generate("r1", None, [{"evidence_id": "source1"}], ["s1"])
    assert error.value.code == "recipe_evidence_reference_invalid"
