"""
Tests for what is different on AWS Lambda: a disk that can't be written to, and
visitors' addresses that arrive in a header
"""

import json
import os
from types import SimpleNamespace

LAMBDA_HEADER = {"x-amzn-request-context": json.dumps({"http": {"sourceIp": "203.0.113.7"}})}


def request(headers):
    return SimpleNamespace(headers=headers, client=SimpleNamespace(host="127.0.0.1"))


def test_database_on_a_locked_disk_is_copied(tmp_path):
    from ask import writable_database
    folder = tmp_path / "db"
    (folder / "index").mkdir(parents=True)
    (folder / "index" / "data.bin").write_text("vectors")
    for path in (folder / "index" / "data.bin", folder / "index", folder):
        path.chmod(0o500)

    copy = writable_database(str(folder))
    assert copy != str(folder)
    assert open(os.path.join(copy, "index", "data.bin")).read() == "vectors"
    for path in (copy, os.path.join(copy, "index"), os.path.join(copy, "index", "data.bin")):
        assert os.access(path, os.W_OK)


def test_database_that_can_be_written_to_is_used_as_it_is(tmp_path):
    from ask import writable_database
    assert writable_database(str(tmp_path)) == str(tmp_path)


def test_visitor_address_comes_from_lambda(claude, monkeypatch):
    from api import client_address
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "tax-rag")
    assert client_address(request(LAMBDA_HEADER)) == "203.0.113.7"


def test_broken_lambda_header_does_not_stop_the_request(claude, monkeypatch):
    from api import client_address
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "tax-rag")
    for headers in ({}, {"x-amzn-request-context": "null"}, {"x-amzn-request-context": "not json"}):
        assert client_address(request(headers)) == "127.0.0.1"


def test_visitors_cannot_choose_their_address_elsewhere(claude, monkeypatch):
    from api import client_address
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)
    assert client_address(request(LAMBDA_HEADER)) == "127.0.0.1"
