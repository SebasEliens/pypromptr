"""Tests for MongoPrompts against mongomock's in-process MongoDB."""

import inspect
import threading

import pytest
from pydantic import BaseModel, ConfigDict

mongomock = pytest.importorskip("mongomock")

from pypromptr import PromptRegistry
from pypromptr.prompts import MessagesPrompt, SimplePrompt
from pypromptr.sources.mongo import MongoPrompts


def make_client(docs, database="app", collection="prompts"):
    client = mongomock.MongoClient()
    if docs:
        client[database][collection].insert_many(docs)
    return client


def test_keys_returns_all_documents():
    client = make_client([
        {"key": "greeting", "content": "Hello!"},
        {"key": "farewell", "content": "Goodbye!"},
    ])
    assert set(MongoPrompts(client=client, database="app").keys()) == {"greeting", "farewell"}


def test_get_prompt_returns_simple_prompt_and_renders_variables():
    client = make_client([{"key": "tmpl", "content": "Hello, {{name}}!"}])
    source = MongoPrompts(client=client, database="app")
    assert isinstance(source.get_prompt("tmpl"), SimplePrompt)
    assert PromptRegistry(source).get("tmpl", name="Ann").content == "Hello, Ann!"


def test_role_sections_become_messages():
    client = make_client([
        {"key": "chat", "content": "## system\nYou are helpful.\n\n## user\nHi {{name}}!"},
    ])
    registry = PromptRegistry(MongoPrompts(client=client, database="app"))
    assert isinstance(registry.get_prompt("chat"), MessagesPrompt)
    assert registry.get("chat", name="Ann").messages == [
        {"role": "system", "content": "You are helpful."},
        {"role": "user", "content": "Hi Ann!"},
    ]


def test_metadata_subdocument_overrides_frontmatter():
    client = make_client([
        {
            "key": "meta",
            "content": "---\ntitle: From frontmatter\nowner: docs\n---\nHi",
            "metadata": {"title": "From field"},
        },
    ])
    prompt = MongoPrompts(client=client, database="app").get_prompt("meta")
    assert prompt.content == "Hi"
    assert prompt.metadata.model_extra == {"title": "From field", "owner": "docs"}


def test_metadata_model_validates_metadata():
    class Meta(BaseModel):
        model_config = ConfigDict(extra="forbid")
        version: int

    client = make_client([{"key": "p", "content": "Hi", "metadata": {"version": "3"}}])
    prompt = MongoPrompts(client=client, database="app", metadata_model=Meta).get_prompt("p")
    assert prompt.metadata == Meta(version=3)


def test_where_filter_limits_keys_and_lookups():
    client = make_client([
        {"key": "p", "content": "Prod", "env": "prod"},
        {"key": "p", "content": "Staging", "env": "staging"},
        {"key": "staging-only", "content": "Staging!", "env": "staging"},
    ])
    source = MongoPrompts(client=client, database="app", where={"env": "prod"})
    assert source.keys() == ["p"]
    assert source.get_prompt("p").content == "Prod"
    with pytest.raises(KeyError):
        source.get_prompt("staging-only")


def test_missing_key_raises_key_error():
    source = MongoPrompts(client=make_client([]), database="app")
    with pytest.raises(KeyError) as exc:
        source.get_prompt("nonexistent")
    assert exc.value.args == ("nonexistent",)


def test_custom_collection_and_field_names():
    client = make_client(
        [{"name": "hi", "body": "Hello", "meta": {"title": "T"}}],
        database="cms",
        collection="templates",
    )
    source = MongoPrompts(
        client=client,
        database="cms",
        collection="templates",
        key_field="name",
        content_field="body",
        metadata_field="meta",
    )
    assert source.keys() == ["hi"]
    prompt = source.get_prompt("hi")
    assert prompt.content == "Hello"
    assert prompt.metadata.model_extra == {"title": "T"}


@mongomock.patch(servers=(("db.example", 27017),))
def test_uri_uses_its_default_database():
    import pymongo

    pymongo.MongoClient("mongodb://db.example/app").app.prompts.insert_one(
        {"key": "hi", "content": "Hello"}
    )
    assert MongoPrompts("mongodb://db.example/app").get_prompt("hi").content == "Hello"


def test_requires_uri_or_client():
    with pytest.raises(ValueError):
        MongoPrompts()


# --- async: pymongo's AsyncMongoClient, faked over mongomock ---
#
# mongomock has no async API and the suite runs without a MongoDB server, so
# FakeAsyncClient exposes the slice of AsyncMongoClient that MongoPrompts uses
# (client[db] / get_default_database(), db[collection], awaitable find_one,
# find returning an async-iterable cursor) over a mongomock client. The
# contract test below pins that slice to the real pymongo classes.


class FakeAsyncCursor:
    def __init__(self, cursor, calls):
        self._cursor = iter(cursor)
        self._calls = calls

    def __aiter__(self):
        return self

    async def __anext__(self):
        self._calls.append(threading.get_ident())
        try:
            return next(self._cursor)
        except StopIteration:
            raise StopAsyncIteration from None


class FakeAsyncCollection:
    def __init__(self, collection, calls):
        self._collection = collection
        self._calls = calls

    async def find_one(self, *args):
        self._calls.append(threading.get_ident())
        return self._collection.find_one(*args)

    def find(self, *args):
        return FakeAsyncCursor(self._collection.find(*args), self._calls)


class FakeAsyncClient:
    def __init__(self, sync_client):
        self._client = sync_client
        self.calls: list[int] = []  # thread of every awaited call

    def __getitem__(self, database):
        return {name: FakeAsyncCollection(self._client[database][name], self.calls)
                for name in self._client[database].list_collection_names()}


def test_fake_async_client_matches_pymongo_async_api():
    from pymongo import AsyncMongoClient
    from pymongo.asynchronous.collection import AsyncCollection
    from pymongo.asynchronous.cursor import AsyncCursor
    from pymongo.asynchronous.database import AsyncDatabase

    assert hasattr(AsyncMongoClient, "__getitem__") and hasattr(AsyncDatabase, "__getitem__")
    assert inspect.iscoroutinefunction(AsyncCollection.find_one)
    assert not inspect.iscoroutinefunction(AsyncCollection.find)
    assert hasattr(AsyncCursor, "__aiter__")
    assert inspect.iscoroutinefunction(FakeAsyncCollection.find_one)
    assert not inspect.iscoroutinefunction(FakeAsyncCollection.find)


async def test_async_client_reads_natively_on_the_event_loop():
    client = make_client([
        {"key": "tmpl", "content": "Hello, {{name}}!", "env": "prod"},
        {"key": "other", "content": "x", "env": "staging"},
    ])
    async_client = FakeAsyncClient(client)
    source = MongoPrompts(async_client=async_client, database="app", where={"env": "prod"})
    registry = PromptRegistry(source)
    assert await registry.akeys() == ["tmpl"]
    assert (await registry.aget("tmpl", name="Ann")).content == "Hello, Ann!"
    with pytest.raises(KeyError):
        await source.aget_prompt("other")
    assert async_client.calls and set(async_client.calls) == {threading.get_ident()}


def test_sync_methods_with_only_an_async_client_raise_type_error():
    source = MongoPrompts(async_client=FakeAsyncClient(make_client([{"key": "k", "content": "c"}])), database="app")
    with pytest.raises(TypeError, match="aget_prompt"):
        source.get_prompt("k")
    with pytest.raises(TypeError, match="akeys"):
        source.keys()


async def test_sync_client_alone_serves_async_calls_from_a_thread():
    source = MongoPrompts(client=make_client([{"key": "k", "content": "c"}]), database="app")
    assert await source.akeys() == ["k"]
    assert (await source.aget_prompt("k")).content == "c"


def test_accepts_a_real_async_mongo_client():
    from pymongo import AsyncMongoClient

    source = MongoPrompts(async_client=AsyncMongoClient("mongodb://db.example/app", connect=False))
    with pytest.raises(TypeError):
        source.get_prompt("k")
