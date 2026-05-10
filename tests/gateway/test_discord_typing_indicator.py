"""Regression tests for Discord typing task teardown cleanup."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
import sys

import pytest

from gateway.config import PlatformConfig


def _ensure_discord_mock():
    """Install a mock discord module when discord.py isn't available."""
    if "discord" in sys.modules and hasattr(sys.modules["discord"], "__file__"):
        return

    discord_mod = MagicMock()
    discord_mod.Intents.default.return_value = MagicMock()
    discord_mod.Client = MagicMock
    discord_mod.File = MagicMock
    discord_mod.DMChannel = type("DMChannel", (), {})
    discord_mod.Thread = type("Thread", (), {})
    discord_mod.TextChannel = type("TextChannel", (), {})
    discord_mod.ForumChannel = type("ForumChannel", (), {})
    discord_mod.http = SimpleNamespace(Route=lambda method, path, **kwargs: (method, path, kwargs))
    discord_mod.ui = SimpleNamespace(View=object, button=lambda *a, **k: (lambda fn: fn), Button=object)
    discord_mod.ButtonStyle = SimpleNamespace(success=1, primary=2, secondary=2, danger=3, green=1, grey=2, blurple=2, red=3)
    discord_mod.Color = SimpleNamespace(orange=lambda: 1, green=lambda: 2, blue=lambda: 3, red=lambda: 4, purple=lambda: 5)
    discord_mod.Interaction = object
    discord_mod.Embed = MagicMock
    discord_mod.app_commands = SimpleNamespace(
        describe=lambda **kwargs: (lambda fn: fn),
        choices=lambda **kwargs: (lambda fn: fn),
        Choice=lambda **kwargs: SimpleNamespace(**kwargs),
    )

    ext_mod = MagicMock()
    commands_mod = MagicMock()
    commands_mod.Bot = MagicMock
    ext_mod.commands = commands_mod

    sys.modules.setdefault("discord", discord_mod)
    sys.modules.setdefault("discord.ext", ext_mod)
    sys.modules.setdefault("discord.ext.commands", commands_mod)


_ensure_discord_mock()

import gateway.platforms.discord as discord_platform  # noqa: E402
from gateway.platforms.discord import DiscordAdapter  # noqa: E402


@pytest.mark.asyncio
async def test_discord_disconnect_clears_typing_tasks(monkeypatch):
    """Discord disconnect must not leave persistent typing loops behind."""
    monkeypatch.setattr(
        discord_platform.discord,
        "http",
        SimpleNamespace(Route=lambda method, path, **kwargs: (method, path, kwargs)),
        raising=False,
    )

    adapter = DiscordAdapter(PlatformConfig(enabled=True, token="fake-token"))
    client = SimpleNamespace(
        http=SimpleNamespace(request=AsyncMock(return_value=None)),
        close=AsyncMock(return_value=None),
    )
    adapter._client = client

    await adapter.send_typing("123")
    task = adapter._typing_tasks["123"]

    await adapter.disconnect()

    assert adapter._typing_tasks == {}
    assert task.cancelled() or task.done()
    client.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_discord_cancel_background_tasks_clears_typing_tasks(monkeypatch):
    """Gateway shutdown cleanup must drain Discord-specific typing loops."""
    monkeypatch.setattr(
        discord_platform.discord,
        "http",
        SimpleNamespace(Route=lambda method, path, **kwargs: (method, path, kwargs)),
        raising=False,
    )

    adapter = DiscordAdapter(PlatformConfig(enabled=True, token="fake-token"))
    adapter._client = SimpleNamespace(http=SimpleNamespace(request=AsyncMock(return_value=None)))

    await adapter.send_typing("123")
    task = adapter._typing_tasks["123"]

    await adapter.cancel_background_tasks()

    assert adapter._typing_tasks == {}
    assert task.cancelled() or task.done()
