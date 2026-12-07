"""Every Python block in README.md runs as written and prints what the README says it prints.

Each block runs on its own, in a fresh namespace and a fresh default registry, from a
directory that holds the README's prompts/welcome.md. Remote services are faked.
A "# ..." line right after a print() line is that print's expected output.
"""

import ast
import asyncio
import contextlib
import io
import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

import pypromptr

README = (Path(__file__).resolve().parent.parent / "README.md").read_text()
BLOCKS = re.findall(r"^```python\n(.*?)^```", README, re.DOTALL | re.MULTILINE)
WELCOME_MD = re.search(r"^```markdown\n(.*?)^```", README, re.DOTALL | re.MULTILINE).group(1)


def expected_output(block: str) -> str:
    lines = block.splitlines()
    return "".join(
        line[2:] + "\n"
        for prev, line in zip(lines, lines[1:])
        if "print(" in prev and line.startswith("# ")
    )


class FakeLangfuse:
    def get_prompt(self, name: str) -> SimpleNamespace:
        return SimpleNamespace(prompt="Hello, {{name}}!", config={})


class FakeLangSmith:
    def __init__(self, **kwargs: object) -> None:
        pass

    def pull_prompt(self, identifier: str) -> object:
        from langchain_core.prompts import PromptTemplate

        return PromptTemplate.from_template("Hello, {name}!")


@pytest.fixture
def readme_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import langfuse
    import langsmith
    import mongomock
    import pymongo

    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts" / "welcome.md").write_text(WELCOME_MD)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(os, "environ", os.environ.copy())

    mongo = mongomock.MongoClient("mongodb://localhost/app")
    mongo.app.prompts.insert_one({"key": "welcome", "content": "Hello, {{name}}!", "env": "prod"})
    monkeypatch.setattr(pymongo, "MongoClient", lambda uri: mongo)
    monkeypatch.setattr(langfuse, "Langfuse", FakeLangfuse)
    monkeypatch.setattr(langsmith, "Client", FakeLangSmith)

    pypromptr.clear()
    yield
    pypromptr.clear()


@pytest.mark.parametrize("block", BLOCKS, ids=[f"block{i}" for i in range(len(BLOCKS))])
def test_readme_block(block: str, readme_env: None) -> None:
    code = compile(block, "README.md", "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        result = eval(code, {"__name__": "__readme__"})
        if asyncio.iscoroutine(result):
            asyncio.run(result)
    assert out.getvalue() == expected_output(block)
