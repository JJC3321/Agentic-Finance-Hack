import asyncio
from unittest.mock import Mock

import pytest

from demo import DemoServer, use_fresh_database


def test_atlas_demos_get_new_databases_without_using_the_configured_database(monkeypatch):
    monkeypatch.delenv("MONGODB_URI", raising=False)
    monkeypatch.setenv("MONGODB_DATABASE", "existing-data")
    assert use_fresh_database() is None
    monkeypatch.setenv("MONGODB_URI", "mongodb://unused.example")
    first = use_fresh_database()
    second = use_fresh_database()
    assert first != second
    assert all(name.startswith("ar_siege_demo_") for name in (first, second))
    assert all(len(name) < 64 for name in (first, second))


@pytest.mark.parametrize("started", [True, False])
def test_browser_opens_only_after_the_server_starts(monkeypatch, capsys, started):
    async def start(server, sockets=None):
        server.started = started

    monkeypatch.setattr("uvicorn.Server.startup", start)
    browser_thread = Mock()
    monkeypatch.setattr("demo.Thread", browser_thread)
    config = Mock(host="0.0.0.0", port=8000)
    server = DemoServer(config)
    asyncio.run(server.startup())

    if started:
        assert "http://127.0.0.1:8000/" in capsys.readouterr().out
        assert browser_thread.call_args.kwargs["args"] == ("http://127.0.0.1:8000/",)
        browser_thread.return_value.start.assert_called_once_with()
    else:
        browser_thread.assert_not_called()
