"""Video publishing waits for Meta, and the access token never reaches the logs."""

import asyncio
import logging
import os

os.environ.update(
    INSTAGRAM_ACCESS_TOKEN="FAKE_TOKEN_123",
    FACEBOOK_APP_ID="1",
    FACEBOOK_APP_SECRET="fake",
    INSTAGRAM_BUSINESS_ACCOUNT_ID="42",
    MCP_SECRET="fakepath",
)

import httpx
import pytest

import src.instagram_client as ic
from src.http_app import app

HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}


def publish_video(monkeypatch, statuses):
    ic.get_settings.__globals__["_settings"] = None
    seen, statuses = [], iter(statuses)
    real_client = httpx.AsyncClient

    def meta(request):
        seen.append((request.method, request.url.path, request.content.decode()))
        if request.method == "GET":
            return httpx.Response(200, json={"status_code": next(statuses)})
        return httpx.Response(200, json={"id": "777"})

    monkeypatch.setattr(ic, "VIDEO_POLL_SECONDS", 0)

    async def run():
        async with real_client(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost"
        ) as caller:
            monkeypatch.setattr(
                ic.httpx,
                "AsyncClient",
                lambda **_: real_client(transport=httpx.MockTransport(meta)),
            )

            def rpc(path, method, params):
                body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
                return caller.post(path, headers=HEADERS, json=body)

            assert (await rpc("/wrong/mcp", "tools/list", {})).status_code == 404
            arguments = {"video_url": "https://example.com/a.mp4", "caption": "x"}
            return await rpc(
                "/fakepath/mcp",
                "tools/call",
                {"name": "publish_media", "arguments": arguments},
            )

    return asyncio.run(run()).text, seen


def test_video_is_published_after_processing(monkeypatch, capfd, caplog):
    caplog.set_level(logging.INFO)
    _, seen = publish_video(monkeypatch, ["IN_PROGRESS", "FINISHED"])
    assert '"media_type":"REELS"' in seen[0][2].replace(" ", "")
    assert [method for method, _, _ in seen] == ["POST", "GET", "GET", "POST"]
    assert seen[-1][1].endswith("/42/media_publish")
    out, err = capfd.readouterr()
    assert "Making API request" in out + err + caplog.text
    assert "FAKE_TOKEN_123" not in out + err + caplog.text


@pytest.mark.parametrize("status", ["ERROR", "EXPIRED"])
def test_failed_video_is_not_published(monkeypatch, status):
    text, seen = publish_video(monkeypatch, [status])
    assert "Video processing failed" in text
    assert not any(path.endswith("media_publish") for _, path, _ in seen)
