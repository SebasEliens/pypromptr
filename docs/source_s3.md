# S3Prompts reference

`S3Prompts` reads one object per prompt from an S3-compatible bucket: AWS S3, Cloudflare R2, MinIO, or Google Cloud Storage through its S3 interoperability API. Each object is parsed in the [prompt format](../README.md#prompt-format).

## Install

```bash
pip install "pypromptr[s3]"   # adds boto3
```

## Constructor

```python
from pypromptr.sources.s3 import S3Prompts

source = S3Prompts(
    "my-prompts-bucket",   # bucket
    prefix="prompts/",     # object key prefix; default ""
    extension=".md",       # object key suffix; default ".md"
    endpoint_url=None,     # set for a store other than AWS S3
    region_name=None,      # default: from the boto3 configuration
    client=None,           # a boto3 S3 client to reuse
    metadata_model=None,   # Pydantic model that validates frontmatter
)
```

Without `client`, the source creates `boto3.client("s3", endpoint_url=..., region_name=...)`. Credentials come from the standard boto3 chain: environment variables, `~/.aws/credentials`, or an instance role.

| Store | `endpoint_url` |
|-------|----------------|
| AWS S3 | `None` |
| Cloudflare R2 | `https://<account>.r2.cloudflarestorage.com` |
| MinIO | `http://localhost:9000` |
| Google Cloud Storage | `https://storage.googleapis.com` |

## Behavior

- `keys()` lists the objects under `prefix` whose key ends with `extension`, through `ListObjectsV2` with pagination. It returns each object key without the prefix and the extension. It needs the `s3:ListBucket` permission.
- `get_prompt(key)` reads `<prefix><key><extension>` through `GetObject`. A `NoSuchKey` or `404` error raises `KeyError(key)`. Other errors propagate.
- Every `get_prompt` call reads the object again. Wrap the source in `CachedPromptSource` to cache prompts.

## Example

```python
from pypromptr import CachedPromptSource, PromptRegistry
from pypromptr.sources.s3 import S3Prompts

registry = PromptRegistry(
    CachedPromptSource(S3Prompts("my-bucket", prefix="prompts/prod/"), ttl=300, strategy="swr")
)
rendered = registry.get("welcome", name="Alice")
```
