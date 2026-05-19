"""Tests for the DeepInfra STT provider.

DeepInfra STT is OpenAI-compatible. ``_transcribe_deepinfra`` is a thin
shim that resolves credentials/model then delegates to
``_transcribe_openai`` with explicit api_key/base_url. Tests focus on
the deepinfra-specific resolution + dispatch + gating.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture(autouse=True)
def _isolate_catalog_cache(monkeypatch):
    import hermes_cli.models as _models_mod
    monkeypatch.setattr(_models_mod, "_deepinfra_catalog_cache", {})
    yield


def test_list_models_empty_on_network_failure(monkeypatch):
    import urllib.request
    monkeypatch.setattr(
        urllib.request, "urlopen",
        lambda *a, **kw: (_ for _ in ()).throw(Exception("timeout")),
    )
    from tools.transcription_tools import _list_deepinfra_stt_models
    assert _list_deepinfra_stt_models() == []


def test_get_provider_gating_keys_on_deepinfra_api_key(monkeypatch):
    monkeypatch.delenv("DEEPINFRA_API_KEY", raising=False)
    from tools.transcription_tools import _get_provider
    assert _get_provider({"provider": "deepinfra"}) == "none"
    monkeypatch.setenv("DEEPINFRA_API_KEY", "test-key")
    assert _get_provider({"provider": "deepinfra"}) == "deepinfra"


def test_transcribe_returns_error_when_no_model_resolvable(monkeypatch, tmp_path):
    # No model passed + catalog unreachable → error dict (no fallback guess).
    monkeypatch.setenv("DEEPINFRA_API_KEY", "test-key")
    audio = tmp_path / "speech.wav"
    audio.write_bytes(b"\x00" * 16)
    import urllib.request
    monkeypatch.setattr(
        urllib.request, "urlopen",
        lambda *a, **kw: (_ for _ in ()).throw(Exception("offline")),
    )
    with patch("tools.transcription_tools._load_stt_config", return_value={}):
        from tools.transcription_tools import _transcribe_deepinfra
        result = _transcribe_deepinfra(str(audio), "")
    assert result["success"] is False
    assert "No DeepInfra STT model available" in result["error"]


def test_transcribe_delegates_to_openai_handler_with_deepinfra_creds(monkeypatch, tmp_path):
    monkeypatch.setenv("DEEPINFRA_API_KEY", "test-key")
    audio = tmp_path / "speech.wav"
    audio.write_bytes(b"\x00" * 16)

    captured: dict = {}

    class _FakeClient:
        def __init__(self, api_key=None, base_url=None, timeout=None, max_retries=None):
            captured["api_key"] = api_key
            captured["base_url"] = base_url
            transcriptions = MagicMock()
            transcriptions.create = MagicMock(return_value=MagicMock(text="transcribed text"))
            self.audio = MagicMock(transcriptions=transcriptions)
        def close(self):
            pass

    fake_openai = MagicMock()
    fake_openai.OpenAI = _FakeClient
    fake_openai.APIError = Exception
    fake_openai.APIConnectionError = ConnectionError
    fake_openai.APITimeoutError = TimeoutError

    with patch.dict("sys.modules", {"openai": fake_openai}), \
         patch("tools.transcription_tools._load_stt_config", return_value={}):
        from tools.transcription_tools import _transcribe_deepinfra
        result = _transcribe_deepinfra(str(audio), "vendor/test-stt")

    assert result["success"] is True
    assert result["provider"] == "deepinfra"
    assert "deepinfra" in captured["base_url"]
    assert captured["api_key"] == "test-key"


def test_transcribe_audio_dispatches_to_deepinfra_handler(monkeypatch, tmp_path):
    # End-to-end dispatch from transcribe_audio when stt.provider="deepinfra".
    monkeypatch.setenv("DEEPINFRA_API_KEY", "test-key")
    audio = tmp_path / "speech.wav"
    audio.write_bytes(b"\x00" * 1024)
    captured = []

    def fake_handler(file_path, model_name):
        captured.append((file_path, model_name))
        return {"success": True, "transcript": "hi", "provider": "deepinfra"}

    with patch("tools.transcription_tools._transcribe_deepinfra", side_effect=fake_handler), \
         patch(
            "tools.transcription_tools._load_stt_config",
            return_value={"enabled": True, "provider": "deepinfra"},
         ):
        from tools.transcription_tools import transcribe_audio
        result = transcribe_audio(str(audio))

    assert result["success"] is True
    assert result["provider"] == "deepinfra"
    assert len(captured) == 1
