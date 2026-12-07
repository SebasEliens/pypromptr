"""S3Prompts: PromptSource that fetches prompts from S3-compatible object storage. Requires pip install pypromptr[s3]."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from pypromptr.sources.text import TextPrompts


def _boto3_client(endpoint_url: str | None, region_name: str | None) -> Any:
    try:
        import boto3
    except ImportError as e:
        raise ImportError("Install S3 support with: pip install pypromptr[s3]") from e
    return boto3.client("s3", endpoint_url=endpoint_url, region_name=region_name)


class S3Prompts(TextPrompts):
    """Prompts stored as objects ``<prefix><key><extension>`` in an S3-compatible bucket (lazy).

    Pass ``client`` to reuse an existing boto3 S3 client; otherwise one is built
    from ``endpoint_url`` and ``region_name``.
    """

    def __init__(
        self,
        bucket: str,
        prefix: str = "",
        extension: str = ".md",
        endpoint_url: str | None = None,
        region_name: str | None = None,
        *,
        client: Any = None,
        metadata_model: type[BaseModel] | None = None,
    ) -> None:
        super().__init__(metadata_model=metadata_model)
        self._bucket = bucket
        self._prefix = prefix
        self._extension = extension
        self._client = client if client is not None else _boto3_client(endpoint_url, region_name)

    def keys(self) -> list[str]:
        paginator = self._client.get_paginator("list_objects_v2")
        keys: list[str] = []
        for page in paginator.paginate(Bucket=self._bucket, Prefix=self._prefix):
            for obj in page.get("Contents", []):
                name = obj["Key"]
                if name.endswith(self._extension):
                    keys.append(name[len(self._prefix) : -len(self._extension)])
        return keys

    def read(self, key: str) -> str:
        object_key = f"{self._prefix}{key}{self._extension}"
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=object_key)
        except self._client.exceptions.ClientError as e:
            if e.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
                raise KeyError(key) from None
            raise
        return response["Body"].read().decode("utf-8")
