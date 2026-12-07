"""Prompt types: SimplePrompt, MessagesPrompt, and RenderedPrompt."""

from collections.abc import Mapping
from typing import Annotated, Any, TypedDict

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field


class Message(TypedDict):
    """A single message with explicit role and content (e.g. user, system, assistant)."""

    role: str
    content: str


class PromptMetadata(BaseModel):
    """Default prompt metadata: no required fields, and every key a source supplies becomes an attribute."""

    model_config = ConfigDict(extra="allow")


def _to_metadata(value: Any) -> Any:
    return PromptMetadata.model_validate(value) if isinstance(value, Mapping) else value


# Any Pydantic model; a plain dict becomes PromptMetadata, and omitting it gives an empty PromptMetadata.
Metadata = Annotated[BaseModel, BeforeValidator(_to_metadata), Field(default_factory=PromptMetadata)]


class RenderedPrompt(BaseModel):
    """Result of rendering a prompt; carries metadata and final content for use (e.g. by an LLM)."""

    metadata: Metadata
    content: str = ""
    messages: list[Message] = []


def _substitute(content: str, variables: dict[str, object]) -> str:
    """Replace {{key}} placeholders in content with values from variables."""
    for key, value in variables.items():
        content = content.replace(f"{{{{{key}}}}}", str(value))
    return content


class SimplePrompt(BaseModel):
    """Single-block prompt; render substitutes {{key}} placeholders."""

    metadata: Metadata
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

    metadata: Metadata
    messages: list[Message]

    def render(self, **kwargs: object) -> RenderedPrompt:
        return RenderedPrompt(
            metadata=self.metadata,
            messages=[
                Message(role=m["role"], content=_substitute(m["content"], kwargs))
                for m in self.messages
            ],
        )
