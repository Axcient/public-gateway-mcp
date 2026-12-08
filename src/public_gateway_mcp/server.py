import importlib.metadata
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import urlparse

import httpx2
import pydantic_settings
import yaml
from fastmcp import FastMCP

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Sequence


class Settings(pydantic_settings.BaseSettings):
    api_key: str
    openapi_spec_dir: Path | None = None
    openapi_timeout_seconds: float = 3.0
    http_timeout_seconds: float = 45.0


def server_namespace_from_spec(spec: dict[str, Any]) -> str:
    url: str = spec["servers"][0]["url"]
    return urlparse(url).path.strip("/")


def _load_openapi_spec_from_url(
    url: str,
    client: httpx2.Client,
) -> dict[str, Any]:
    response = client.get(url)
    response.raise_for_status()
    return cast("dict[str, Any]", yaml.safe_load(response.text))


def load_openapi_specs_from_urls(
    base_url: str,
    filenames: "Sequence[str]",
    timeout: float,
) -> list[dict[str, Any]]:
    with httpx2.Client(timeout=timeout) as client:
        return [
            _load_openapi_spec_from_url(f"{base_url}/{filename}", client)
            for filename in filenames
        ]


def _load_openapi_spec_from_file(path: Path) -> dict[str, Any]:
    with path.open("rb") as stream:
        spec = yaml.safe_load(stream)
    if not isinstance(spec, dict):
        raise ValueError(f"{path} does not contain an OpenAPI mapping")
    return spec


def load_openapi_specs_from_dir(
    directory: Path,
    filenames: "Sequence[str]",
) -> list[dict[str, Any]]:
    return [
        _load_openapi_spec_from_file(directory / filename) for filename in filenames
    ]


@asynccontextmanager
async def lifespan(_app: FastMCP[Any]) -> "AsyncGenerator[None]":
    try:
        yield
    finally:
        await transport.aclose()


__version__ = importlib.metadata.version(__package__)
OPENAPI_SPEC_BASE_URL = "https://developer.axcient.com/specs"
OPENAPI_SPEC_FILENAMES = (
    "x360Recover.yaml",
    "x360Cloud.yaml",
    "x360Sync.yaml",
    "Billing.yaml",
)
settings = Settings()
specs = (
    load_openapi_specs_from_urls(
        OPENAPI_SPEC_BASE_URL,
        OPENAPI_SPEC_FILENAMES,
        settings.openapi_timeout_seconds,
    )
    if settings.openapi_spec_dir is None
    else load_openapi_specs_from_dir(
        settings.openapi_spec_dir,
        OPENAPI_SPEC_FILENAMES,
    )
)
spec_dict = {server_namespace_from_spec(spec): spec for spec in specs}
transport = httpx2.AsyncHTTPTransport(
    verify=True,
    trust_env=True,
    http1=False,
    http2=True,
)
mcp: FastMCP[Any] = FastMCP("Axcient Public APIs", lifespan=lifespan)
for namespace, spec in spec_dict.items():
    child = FastMCP.from_openapi(
        openapi_spec=spec,
        client=httpx2.AsyncClient(
            base_url=spec["servers"][0]["url"],
            headers={
                "X-Api-Key": settings.api_key,
                "User-Agent": f"{__package__}/{__version__}",
            },
            timeout=settings.http_timeout_seconds,
            transport=transport,
        ),
        name=namespace,
    )
    mcp.mount(child, namespace=namespace)


def main() -> int:
    mcp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
