"""Tests for the DeepInfra TTS provider.

DeepInfra TTS is OpenAI-compatible. ``_generate_deepinfra_tts`` is a
thin shim that resolves credentials/model then delegates to
``_generate_openai_tts``. Tests focus on the deepinfra-specific
resolution and dispatch — the underlying SDK call is already covered
by the OpenAI handler's own tests.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture(autouse=True)
def _isolate_catalog_cache(monkeypatch):
    import hermes_cli.models as _models_mod
    monkeypatch.setattr(_models_mod, "_deepinfra_catalog_cache", {})
    yield


def test_deepinfra_is_a_builtin_tts_provider():
    from tools.tts_tool import BUILTIN_TTS_PROVIDERS
    assert "deepinfra" in BUILTIN_TTS_PROVIDERS


def test_list_models_empty_on_network_failure(monkeypatch):
    # Contract: no hardcoded fallback. Callers must handle empty list.
    import urllib.request
    monkeypatch.setattr(
        urllib.request, "urlopen",
        lambda *a, **kw: (_ for _ in ()).throw(Exception("timeout")),
    )
    from tools.tts_tool import _list_deepinfra_tts_models
    assert _list_deepinfra_tts_models() == []


def test_generate_raises_when_no_model_resolvable(monkeypatch, tmp_path):
    # No model pinned + catalog unreachable → ValueError with a clear
    # message, not a guess.
    monkeypatch.setenv("DEEPINFRA_API_KEY", "test-key")
    import urllib.request
    monkeypatch.setattr(
        urllib.request, "urlopen",
        lambda *a, **kw: (_ for _ in ()).throw(Exception("offline")),
    )
    from tools.tts_tool import _generate_deepinfra_tts
    with pytest.raises(ValueError, match="No DeepInfra TTS model available"):
        _generate_deepinfra_tts("hi", str(tmp_path / "out.mp3"), {})


def test_generate_delegates_to_openai_handler_with_deepinfra_creds(monkeypatch, tmp_path):
    # Happy path: pin a model, mock the openai client, assert that the
    # delegation funnels the deepinfra base_url + key through to the
    # underlying SDK call.
    monkeypatch.setenv("DEEPINFRA_API_KEY", "test-key")
    monkeypatch.delenv("DEEPINFRA_BASE_URL", raising=False)

    captured: dict = {}

    class _FakeClient:
        def __init__(self, api_key=None, base_url=None):
            captured["api_key"] = api_key
            captured["base_url"] = base_url
            speech = MagicMock()
            speech.create = MagicMock(return_value=MagicMock(stream_to_file=lambda p: None))
            self.audio = MagicMock(speech=speech)
        def close(self):
            pass

    with patch("tools.tts_tool._import_openai_client", return_value=_FakeClient):
        out = tmp_path / "out.mp3"
        from tools.tts_tool import _generate_deepinfra_tts
        _generate_deepinfra_tts(
            "hello", str(out),
            {"deepinfra": {"model": "vendor/test-tts"}},
        )

    assert "deepinfra" in captured["base_url"]
    assert captured["api_key"] == "test-key"


def test_text_to_speech_tool_dispatches_to_deepinfra_handler(monkeypatch, tmp_path):
    # End-to-end dispatch from text_to_speech_tool when tts.provider="deepinfra".
    monkeypatch.setenv("DEEPINFRA_API_KEY", "test-key")
    captured = []

    def fake_handler(text, output_path, tts_config):
        captured.append(text)
        from pathlib import Path
        Path(output_path).write_bytes(b"\x00")
        return output_path

    with patch("tools.tts_tool._generate_deepinfra_tts", side_effect=fake_handler), \
         patch("tools.tts_tool._load_tts_config", return_value={"provider": "deepinfra"}):
        from tools.tts_tool import text_to_speech_tool
        text_to_speech_tool(text="hello", output_path=str(tmp_path / "out.mp3"))

    assert captured == ["hello"]
