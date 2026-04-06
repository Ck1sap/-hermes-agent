"""Tests for the bundled DeepInfra image_gen plugin.

Invariants only — no snapshots of specific model ids that would rot
when DeepInfra retires a model.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

import plugins.image_gen.deepinfra as deepinfra_plugin


# 1×1 transparent PNG — valid bytes for save_b64_image()
_PNG_HEX = (
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000d49444154789c6300010000000500010d0a2db40000000049454e44"
    "ae426082"
)


def _b64_png() -> str:
    import base64

    return base64.b64encode(bytes.fromhex(_PNG_HEX)).decode()


@pytest.fixture(autouse=True)
def _tmp_hermes_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    yield tmp_path


@pytest.fixture(autouse=True)
def _isolate_catalog_cache(monkeypatch):
    import hermes_cli.models as _models_mod
    monkeypatch.setattr(_models_mod, "_deepinfra_catalog_cache", {})
    yield


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.setenv("DEEPINFRA_API_KEY", "test-key")
    return deepinfra_plugin.DeepInfraImageGenProvider()


def test_is_available_keys_on_deepinfra_api_key(monkeypatch):
    monkeypatch.delenv("DEEPINFRA_API_KEY", raising=False)
    assert deepinfra_plugin.DeepInfraImageGenProvider().is_available() is False
    monkeypatch.setenv("DEEPINFRA_API_KEY", "x")
    assert deepinfra_plugin.DeepInfraImageGenProvider().is_available() is True


def test_list_models_empty_when_catalog_unreachable(provider, monkeypatch):
    # Contract: no hardcoded fallback. When the live image-gen catalog
    # is unreachable, list_models() returns []. Retired models disappear
    # automatically without a hermes patch.
    import urllib.request
    monkeypatch.setattr(
        urllib.request, "urlopen",
        lambda *a, **kw: (_ for _ in ()).throw(Exception("timeout")),
    )
    assert provider.list_models() == []


def test_list_models_filtered_by_image_gen_tag(provider, monkeypatch):
    import json

    class _Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self):
            return json.dumps({"data": [
                {"id": "vendor/text-model", "metadata": {"tags": ["chat"]}},
                {"id": "vendor/img", "metadata": {
                    "tags": ["image-gen"],
                    "pricing": {"per_image_unit": 0.005},
                    "default_width": 1024,
                    "default_height": 1024,
                }},
            ]}).encode()

    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **kw: _Resp())

    rows = provider.list_models()
    ids = {row["id"] for row in rows}
    assert "vendor/text-model" not in ids
    assert "vendor/img" in ids
    # Pricing + default dims surface when present.
    img_row = next(row for row in rows if row["id"] == "vendor/img")
    assert "price" in img_row
    assert img_row["default_width"] == 1024


def test_generate_returns_error_when_no_model_resolvable(provider, monkeypatch):
    # No model pinned + catalog unreachable → graceful error (no fallback).
    import urllib.request
    monkeypatch.setattr(
        urllib.request, "urlopen",
        lambda *a, **kw: (_ for _ in ()).throw(Exception("network unavailable")),
    )
    monkeypatch.delenv("DEEPINFRA_IMAGE_MODEL", raising=False)

    result = provider.generate(prompt="a cat")
    assert result["success"] is False
    assert result["error_type"] == "no_model_available"


def test_generate_calls_openai_sdk_with_deepinfra_base_url(provider, monkeypatch):
    # Happy path: env-pinned model, mocked openai SDK. Verifies the
    # SDK-delegation refactor — base_url, model, prompt all reach the
    # client; b64 response is decoded and saved.
    monkeypatch.setenv("DEEPINFRA_IMAGE_MODEL", "vendor/test-img")

    captured: dict = {}

    class _FakeImages:
        def generate(self, **kwargs):
            captured["kwargs"] = kwargs
            return SimpleNamespace(data=[SimpleNamespace(b64_json=_b64_png(), url=None)])

    class _FakeClient:
        def __init__(self, api_key=None, base_url=None):
            captured["api_key"] = api_key
            captured["base_url"] = base_url
            self.images = _FakeImages()

    fake_openai = MagicMock()
    fake_openai.OpenAI = _FakeClient
    with patch.dict("sys.modules", {"openai": fake_openai}):
        result = provider.generate(prompt="a cat")

    assert result["success"] is True
    assert "deepinfra" in captured["base_url"]
    assert captured["api_key"] == "test-key"
    assert captured["kwargs"]["model"] == "vendor/test-img"
    assert captured["kwargs"]["prompt"] == "a cat"


def test_generate_returns_error_dict_on_sdk_exception(provider, monkeypatch):
    monkeypatch.setenv("DEEPINFRA_IMAGE_MODEL", "vendor/test-img")

    class _FakeImages:
        def generate(self, **kwargs):
            raise RuntimeError("simulated upstream failure")

    class _FakeClient:
        def __init__(self, api_key=None, base_url=None):
            self.images = _FakeImages()

    fake_openai = MagicMock()
    fake_openai.OpenAI = _FakeClient
    with patch.dict("sys.modules", {"openai": fake_openai}):
        result = provider.generate(prompt="x")
    assert result["success"] is False
    assert result["error_type"] == "api_error"
