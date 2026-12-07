"""Tests for MongoPrompts against mongomock's in-process MongoDB."""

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
