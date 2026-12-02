from typing import Annotated

from fastapi import FastAPI, File, HTTPException, UploadFile

from app.agent.schemas import GenerateResponse
from app.config import settings
from app.ingest.convert import DoclingServeError
from app.pipeline import PipelineError, generate

app = FastAPI(title="Ticket generator API", version="0.1.0")


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok", "model_alias": settings.model_name}


@app.post("/generate", response_model=GenerateResponse)
async def generate_route(
    spec: Annotated[UploadFile, File(description="Specification (.docx only)")],
) -> GenerateResponse:
    """One route: upload the spec, receive the tickets.

    Synchronous on purpose (MVP): no job, no polling, no status. The call
    runs the whole pipeline (conversion, plan, fan-out, consolidation) and
    returns the consolidated draft.
    """
    try:
        return await generate(spec)
    except PipelineError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except DoclingServeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
