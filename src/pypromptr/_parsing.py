"""Shared parsing utilities: frontmatter splitting and role-section parsing."""

import re
from collections.abc import Mapping
from typing import Any

import yaml
from pydantic import BaseModel

from pypromptr.prompts import Message, MessagesPrompt, PromptMetadata, SimplePrompt


_FRONTMATTER = re.compile(r"\A---[ \t]*\r?\n(.*?)^---[ \t]*\r?$\n?", re.DOTALL | re.MULTILINE)


def _parse_frontmatter(raw: str) -> tuple[dict[str, Any], str]:
    """Split leading ``---`` YAML frontmatter from the body. Raises ValueError for malformed frontmatter."""
    match = _FRONTMATTER.match(raw)
    if match is None:
        return ({}, raw)
    try:
        meta = yaml.safe_load(match.group(1))
    except yaml.YAMLError as e:
        raise ValueError(f"Invalid YAML frontmatter: {e}") from e
    if meta is None:
        meta = {}
    if not isinstance(meta, dict):
        raise ValueError(f"YAML frontmatter must be a mapping, got {type(meta).__name__}")
    return (meta, raw[match.end():])


def _parse_role_sections(body: str) -> list[Message]:
    """Parse ## role\\ncontent blocks. Returns [] if no sections."""
    if not body.startswith("## ") and "\n## " not in body:
        return []
    text = body[3:] if body.startswith("## ") else body
    result: list[Message] = []
    for part in re.split(r"\n## ", text):
        part = part.strip()
        if not part:
            continue
        first_newline = part.find("\n")
        role, content = (part, "") if first_newline == -1 else (part[:first_newline].strip(), part[first_newline + 1:].strip())
        if role in ("system", "user", "assistant"):
            result.append(Message(role=role, content=content))
    return result


def parse_prompt_text(
    raw: str,
    metadata_model: type[BaseModel] | None = None,
    *,
    metadata: Mapping[str, Any] | None = None,
) -> SimplePrompt | MessagesPrompt:
    """Parse raw text (with optional YAML frontmatter) into a SimplePrompt or MessagesPrompt.

    If the body contains ## role sections, returns a MessagesPrompt.
    Otherwise returns a SimplePrompt. ``metadata`` is for stores that keep
    metadata beside the text; its keys override frontmatter keys.
    """
    fm_dict, body = _parse_frontmatter(raw)
    body = body.strip()
    model = metadata_model or PromptMetadata
    metadata = model.model_validate({**(fm_dict or {}), **(metadata or {})})
    messages = _parse_role_sections(body)
    if messages:
        return MessagesPrompt(metadata=metadata, messages=messages)
    return SimplePrompt(metadata=metadata, content=body or "")


def prompt_from_content(
    content: str | list[Mapping[str, Any]], metadata: BaseModel
) -> SimplePrompt | MessagesPrompt:
    """Build a prompt from SDK-shaped content: a string, or a list of {"role", "content"} chat messages."""
    if isinstance(content, str):
        return SimplePrompt(metadata=metadata, content=content)
    messages: list[Message] = []
    for m in content:
        role, text = m.get("role"), m.get("content")
        if not isinstance(role, str) or not isinstance(text, str):
            raise ValueError(f"Chat message needs a string role and content, got {m!r}")
        messages.append(Message(role=role, content=text))
    return MessagesPrompt(metadata=metadata, messages=messages)
