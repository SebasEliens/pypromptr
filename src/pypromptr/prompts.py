"""Prompt types: SimplePrompt, MessagesPrompt, and RenderedPrompt."""

from typing import TypedDict

from pydantic import BaseModel, ConfigDict


class Message(TypedDict):
    """A single message with explicit role and content (e.g. user, system, assistant)."""

    role: str
    content: str


class PromptMetadata(BaseModel):
    """Default prompt metadata: no required fields, and every key a source supplies becomes an attribute."""

    model_config = ConfigDict(extra="allow")


class RenderedPrompt(BaseModel):
    """Result of rendering a prompt; carries metadata and final content for use (e.g. by an LLM)."""

    metadata: BaseModel
    content: str = ""
    messages: list[Message] = []


def _substitute(content: str, variables: dict[str, object]) -> str:
    """Replace {{key}} placeholders in content with values from variables."""
    for key, value in variables.items():
        content = content.replace(f"{{{{{key}}}}}", str(value))
    return content


class SimplePrompt(BaseModel):
    """Single-block prompt; render substitutes {{key}} placeholders."""

    metadata: BaseModel
    content: str

    def render(self, **kwargs: object) -> RenderedPrompt:
        content = _substitute(self.content, kwargs)
        return RenderedPrompt(
            metadata=self.metadata,
            content=content,
            messages=[Message(role="user", content=content)],
        )


class MessagesPrompt(BaseModel):
    """Multi-block prompt; render substitutes {{key}} placeholders in each message."""

    metadata: BaseModel
    messages: list[Message]

    def render(self, **kwargs: object) -> RenderedPrompt:
        return RenderedPrompt(
            metadata=self.metadata,
            messages=[
                Message(role=m["role"], content=_substitute(m["content"], kwargs))
                for m in self.messages
            ],
        )
