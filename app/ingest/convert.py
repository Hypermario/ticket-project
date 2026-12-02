"""docling-serve client: .docx -> markdown, via HTTP only.

No docling Python library in this codebase. The pinned instance (v1.41.0)
answers /v1/convert/file with JSON carrying document.md_content (verified
live; see technical reference section 16.2).
"""

from __future__ import annotations

import asyncio

import httpx
from fastapi import UploadFile
from pydantic import BaseModel

from app.config import settings


class DoclingServeError(RuntimeError):
    pass


class ConvertDocument(BaseModel):
    """docling-serve v1.41.0 answers JSON with document.md_content."""

    md_content: str


class ConvertResponseBody(BaseModel):
    document: ConvertDocument


class DoclingServeClient:
    def __init__(self, base_url: str | None = None) -> None:
        self._base_url = base_url or settings.docling_serve_url
        self._timeout = httpx.Timeout(600.0, connect=10.0)
        self._retries = 2

    async def convert(self, spec: UploadFile) -> str:
        """Streams the uploaded file to docling-serve, returns the markdown."""
        data = {"to_formats": settings.ingest_to_format}
        last_error: Exception | None = None
        for attempt in range(1 + self._retries):
            spec.file.seek(0)
            files = {
                "files": (
                    spec.filename or "spec.docx",
                    spec.file,
                    spec.content_type or "application/octet-stream",
                )
            }
            try:
                async with httpx.AsyncClient(
                    base_url=self._base_url, timeout=self._timeout
                ) as client:
                    resp = await client.post("/v1/convert/file", files=files, data=data)
                resp.raise_for_status()
                try:
                    body = ConvertResponseBody.model_validate_json(resp.text)
                except ValueError as exc:
                    raise DoclingServeError(
                        f"docling-serve: unexpected response body: {exc}"
                    ) from exc
                markdown = body.document.md_content
                if not markdown.strip():
                    raise DoclingServeError("docling-serve: empty markdown content")
                return markdown
            except (httpx.HTTPError, DoclingServeError) as exc:
                last_error = exc
                await asyncio.sleep(1.5 * (attempt + 1))
        raise DoclingServeError(
            f"docling-serve: conversion failed after {self._retries + 1} "
            f"attempts: {last_error}"
        ) from last_error
