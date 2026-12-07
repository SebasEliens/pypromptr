"""Tests for S3Prompts against a stand-in for a boto3 S3 client (no boto3 or network required)."""

import io

import pytest

from pypromptr.prompts import MessagesPrompt
from pypromptr.sources.s3 import S3Prompts


class ClientError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class FakeS3Client:
    """Implements the slice of the boto3 S3 client that S3Prompts calls."""

    class exceptions:
        ClientError = ClientError

    def __init__(self, objects: dict[str, str]) -> None:
        self._objects = objects
        self.calls: list[tuple[str, str]] = []

    def get_paginator(self, name: str):
        assert name == "list_objects_v2"
        objects = self._objects

        class Paginator:
            def paginate(self, Bucket: str, Prefix: str):
                yield {"Contents": [{"Key": k} for k in objects if k.startswith(Prefix)]}

        return Paginator()

    def get_object(self, Bucket: str, Key: str):
        self.calls.append((Bucket, Key))
        if Key not in self._objects:
            raise ClientError("NoSuchKey")
        return {"Body": io.BytesIO(self._objects[Key].encode())}


def make_source(objects, **kwargs):
    return S3Prompts("bucket", client=FakeS3Client(objects), **kwargs)


def test_keys_strip_prefix_and_extension_and_skip_other_files():
    source = make_source(
        {"prompts/greeting.md": "Hi", "prompts/farewell.md": "Bye", "prompts/notes.txt": "x", "other/x.md": "y"},
        prefix="prompts/",
    )
    assert set(source.keys()) == {"greeting", "farewell"}


def test_get_prompt_reads_prefixed_object_and_parses_it():
    client = FakeS3Client({"p/chat.md": "## system\nBe brief.\n## user\nHi"})
    source = S3Prompts("bucket", prefix="p/", client=client)
    prompt = source.get_prompt("chat")
    assert isinstance(prompt, MessagesPrompt)
    assert client.calls == [("bucket", "p/chat.md")]


def test_missing_object_raises_key_error():
    with pytest.raises(KeyError):
        make_source({}).get_prompt("missing")


def test_other_client_errors_propagate():
    class DeniedClient(FakeS3Client):
        def get_object(self, Bucket: str, Key: str):
            raise ClientError("AccessDenied")

    with pytest.raises(ClientError):
        S3Prompts("bucket", client=DeniedClient({})).get_prompt("x")
