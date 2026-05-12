"""Local Camofox-backed web extraction for ``web_extract``.

This module deliberately does not import browser tool internals. It talks to the
Camofox REST API directly, creates one ephemeral session per URL, renders the
accessibility snapshot to deterministic Markdown, and returns web-tool result
objects.
"""

from __future__ import annotations

import asyncio
import logging
import os
import uuid
from typing import Any, Dict, List

import requests

from tools.web_accessibility_markdown import render_accessibility_markdown

logger = logging.getLogger(__name__)

_HEALTH_TIMEOUT = (3, 3)
_TAB_TIMEOUT = (10, 60)
_WAIT_TIMEOUT = (5, 15)
_SNAPSHOT_TIMEOUT = (10, 60)
_CLEANUP_TIMEOUT = (3, 10)


def _get_camofox_url() -> str:
    return os.getenv("CAMOFOX_URL", "").strip().rstrip("/")


def camofox_extract_available() -> bool:
    """Return True when a configured Camofox server is reachable."""
    base = _get_camofox_url()
    if not base:
        return False
    try:
        response = requests.get(f"{base}/health", timeout=_HEALTH_TIMEOUT)
        return response.status_code == 200
    except Exception:
        return False


async def camofox_extract(urls: List[str]) -> List[Dict[str, Any]]:
    """Extract multiple URLs via Camofox without one failure killing the batch."""
    tasks = [asyncio.to_thread(camofox_extract_single, url) for url in urls]
    if not tasks:
        return []
    return list(await asyncio.gather(*tasks))


def camofox_extract_single(url: str) -> Dict[str, Any]:
    """Extract a single URL through an ephemeral Camofox tab."""
    base = _get_camofox_url()
    if not base:
        return _error_result(url, "CAMOFOX_URL is not configured")

    user_id = f"web_extract_{uuid.uuid4().hex[:12]}"
    session_key = f"extract_{uuid.uuid4().hex[:12]}"
    tab_id = ""

    try:
        tab_response = requests.post(
            f"{base}/tabs",
            json={"userId": user_id, "sessionKey": session_key, "url": url},
            timeout=_TAB_TIMEOUT,
        )
        tab_response.raise_for_status()
        tab_data = _safe_json(tab_response)
        tab_id = str(tab_data.get("tabId") or tab_data.get("id") or "")
        if not tab_id:
            raise RuntimeError("Camofox did not return a tabId")

        _best_effort_wait(base, tab_id, user_id)

        snapshot_response = requests.get(
            f"{base}/tabs/{tab_id}/snapshot",
            params={"userId": user_id},
            timeout=_SNAPSHOT_TIMEOUT,
        )
        snapshot_response.raise_for_status()
        snapshot_data = _safe_json(snapshot_response)
        snapshot_text = str(snapshot_data.get("snapshot") or "")

        final_url = (
            snapshot_data.get("url")
            or snapshot_data.get("finalUrl")
            or snapshot_data.get("sourceURL")
            or tab_data.get("url")
            or url
        )
        title = str(snapshot_data.get("title") or tab_data.get("title") or "")
        markdown = render_accessibility_markdown(
            snapshot_text,
            url=str(final_url),
            title=title,
            emit_refs=False,
            emit_controls=False,
        )

        return {
            "url": str(final_url),
            "title": title,
            "content": markdown,
            "raw_content": markdown,
            "metadata": {
                "sourceURL": str(final_url),
                "extractor": "camofox",
            },
        }
    except Exception as exc:
        logger.debug("Camofox extraction failed for %s: %s", url, exc)
        return _error_result(url, str(exc))
    finally:
        _cleanup_session(base, user_id, session_key)


def _best_effort_wait(base: str, tab_id: str, user_id: str) -> None:
    """Call Camofox readiness wait when available; ignore unsupported routes."""
    try:
        response = requests.post(
            f"{base}/tabs/{tab_id}/wait",
            json={"userId": user_id},
            timeout=_WAIT_TIMEOUT,
        )
        if response.status_code in (404, 405):
            return
        response.raise_for_status()
    except requests.RequestException as exc:
        logger.debug("Camofox wait unavailable/failed for tab %s: %s", tab_id, exc)
    except Exception as exc:
        logger.debug("Camofox wait failed for tab %s: %s", tab_id, exc)


def _cleanup_session(base: str, user_id: str, session_key: str) -> None:
    if not base:
        return
    try:
        requests.delete(
            f"{base}/sessions/{user_id}",
            json={"userId": user_id, "sessionKey": session_key},
            timeout=_CLEANUP_TIMEOUT,
        )
    except Exception as exc:
        logger.debug("Camofox session cleanup failed for %s: %s", user_id, exc)


def _safe_json(response: requests.Response) -> Dict[str, Any]:
    try:
        data = response.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _error_result(url: str, error: str) -> Dict[str, Any]:
    return {
        "url": url,
        "title": "",
        "content": "",
        "raw_content": "",
        "error": error,
    }
