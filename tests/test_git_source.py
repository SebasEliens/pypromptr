"""Tests for GitRepoPrompts against a real local repository. Requires gitpython."""

from pathlib import Path

import pytest

from pypromptr.prompts import MessagesPrompt, SimplePrompt
from pypromptr.sources.git import GitRepoPrompts

git = pytest.importorskip("git")


@pytest.fixture
def repo(tmp_path: Path):
    repo = git.Repo.init(tmp_path)
    with repo.config_writer() as cw:
        cw.set_value("user", "name", "Test")
        cw.set_value("user", "email", "test@example.com")
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / "greeting.md").write_text("---\ntitle: Git Prompt\n---\nHello from git!")
    (prompts / "chat.md").write_text("## system\nYou know git.\n## user\nWhat is a commit?")
    (prompts / "notes.txt").write_text("not a prompt")
    repo.index.add(["prompts/greeting.md", "prompts/chat.md", "prompts/notes.txt"])
    repo.index.commit("v1")
    repo.create_tag("v1")
    (prompts / "greeting.md").write_text("Hello again!")
    repo.index.add(["prompts/greeting.md"])
    repo.index.commit("v2")
    return tmp_path


def test_keys_list_prompt_files_under_path(repo: Path):
    assert set(GitRepoPrompts(local_path=repo, path="prompts/").keys()) == {"greeting", "chat"}


def test_get_prompt_reads_and_parses_files_at_ref(repo: Path):
    head = GitRepoPrompts(local_path=repo, path="prompts")
    assert head.get_prompt("greeting").content == "Hello again!"

    tagged = GitRepoPrompts(local_path=repo, path="prompts", ref="v1")
    prompt = tagged.get_prompt("greeting")
    assert isinstance(prompt, SimplePrompt)
    assert prompt.content == "Hello from git!"
    assert prompt.metadata.model_extra["title"] == "Git Prompt"
    assert isinstance(tagged.get_prompt("chat"), MessagesPrompt)


def test_missing_file_raises_key_error(repo: Path):
    with pytest.raises(KeyError):
        GitRepoPrompts(local_path=repo, path="prompts").get_prompt("nonexistent")


def test_requires_url_or_local_path():
    with pytest.raises(ValueError):
        GitRepoPrompts()


def test_nested_prompts_are_keyed_by_relative_path_and_readable(repo: Path):
    git_repo = git.Repo(repo)
    team = repo / "prompts" / "team"
    team.mkdir()
    (team / "welcome.md").write_text("Welcome to the team!")
    git_repo.index.add(["prompts/team/welcome.md"])
    git_repo.index.commit("nested")

    source = GitRepoPrompts(local_path=repo, path="prompts")
    assert set(source.keys()) == {"greeting", "chat", "team/welcome"}
    assert source.get_prompt("team/welcome").content == "Welcome to the team!"


@pytest.mark.xfail(strict=True, reason="url clones are shallow, so a ref behind the tip cannot be resolved")
def test_url_source_reads_a_ref_behind_the_tip(repo: Path):
    """Cloning from a URL can read prompts at an older tag, not only at the tip."""
    source = GitRepoPrompts(url=repo.as_uri(), ref="v1", path="prompts")
    assert source.get_prompt("greeting").content == "Hello from git!"
