import asyncio
import os
import sys
from unittest.mock import Mock, call

import pytest

import demo
from core.fraud import VECTOR_INDEX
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


@pytest.mark.parametrize("configured,index_exists", [(False, False), (True, False), (True, True)])
def test_demo_requests_vector_index_only_for_atlas(monkeypatch, capsys, configured, index_exists):
    monkeypatch.setattr(sys, "argv", ["demo"])
    monkeypatch.setenv("MONGODB_DATABASE", "existing-data")
    monkeypatch.delenv("MONGODB_URI", raising=False)
    if configured:
        monkeypatch.setenv("MONGODB_URI", "mongodb://unused.example")

    calls = Mock()
    collection = calls.fraud_cases
    collection.list_search_indexes.return_value = iter([{"name": VECTOR_INDEX}] if index_exists else [])
    monkeypatch.setattr(demo, "seed", calls.seed)
    monkeypatch.setattr("seed.vector_index.get_db", calls.get_db)
    calls.get_db.return_value.fraud_cases = collection
    monkeypatch.setattr(demo, "DemoServer", calls.server)
    def check_database():
        name = os.environ["MONGODB_DATABASE"]
        assert name.startswith("ar_siege_demo_")
        assert f"Fresh Atlas demo database: {name}" in capsys.readouterr().out

    calls.seed.side_effect = check_database
    demo.main()

    out = capsys.readouterr().out
    assert calls.server.call_args.args[0].proxy_headers is False
    calls.server.return_value.run.assert_called_once_with()
    if not configured:
        assert out == ""
        calls.seed.assert_not_called()
        calls.get_db.assert_not_called()
        return

    assert f"Atlas vector index requested: {VECTOR_INDEX}" in out
    calls.assert_has_calls([call.seed(), call.get_db()])
    collection.list_search_indexes.assert_called_once_with(VECTOR_INDEX)
    if index_exists:
        collection.create_search_index.assert_not_called()
    else:
        collection.create_search_index.assert_called_once()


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
