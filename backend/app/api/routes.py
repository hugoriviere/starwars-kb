import json
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app import config
from app.kb import queries as kb

router = APIRouter()
Continuity = Literal["canon", "legends", "both"]


@router.get("/health")
def health() -> dict:
    return {"status": "ok", "db_exists": config.DB_PATH.exists()}


@router.get("/events")
def list_events(
    date_from: float = Query(-100, alias="from"),
    date_to: float = Query(40, alias="to"),
    continuity: Continuity = "canon",
    kinds: str | None = Query(None, description="liste séparée par des virgules"),
    article_id: int | None = None,
    limit: int = Query(1500, le=5000),
) -> dict:
    with kb.db() as con:
        return kb.events(
            con,
            date_from=date_from,
            date_to=date_to,
            continuity=continuity,
            kinds=kinds.split(",") if kinds else None,
            article_id=article_id,
            limit=limit,
        )


@router.get("/events/density")
def events_density(continuity: Continuity = "canon", bucket: int = 1) -> list[dict]:
    with kb.db() as con:
        return kb.event_density(con, continuity, bucket)


@router.get("/events/{event_id}")
def get_event(event_id: int) -> dict:
    with kb.db() as con:
        e = kb.event(con, event_id)
    if not e:
        raise HTTPException(404, "event not found")
    return e


@router.get("/articles/{article_id}")
def get_article(article_id: int) -> dict:
    with kb.db() as con:
        a = kb.article(con, article_id)
    if not a:
        raise HTTPException(404, "article not found")
    return a


@router.get("/entities/search")
def search_entities(q: str, continuity: Continuity = "both", limit: int = Query(12, le=50)) -> list[dict]:
    with kb.db() as con:
        return kb.search_entities(con, q, continuity, limit)


@router.get("/map/places")
def map_places(continuity: Continuity = "canon") -> list[dict]:
    with kb.db() as con:
        return kb.map_places(con, continuity)


@router.get("/map/cells")
def map_cells(continuity: Continuity = "canon") -> list[dict]:
    with kb.db() as con:
        return kb.map_cells(con, continuity)


@router.get("/map/routes")
def map_routes(continuity: Continuity = "canon") -> list[dict]:
    with kb.db() as con:
        return kb.map_routes(con, continuity)


@router.get("/map/activity")
def map_activity(
    date_from: float = Query(..., alias="from"), date_to: float = Query(..., alias="to"), continuity: Continuity = "canon"
) -> list[dict]:
    with kb.db() as con:
        return kb.map_activity(con, date_from, date_to, continuity)


@router.get("/search")
def search_passages(q: str, continuity: Continuity = "canon", k: int = Query(8, le=30), dense: bool = True) -> list[dict]:
    from dataclasses import asdict

    from app.search.hybrid import search

    with kb.db() as con:
        return [asdict(h) for h in search(con, q, continuity, k, use_dense=dense)]


class AskBody(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    continuity: Continuity = "canon"


@router.post("/ask")
def ask(body: AskBody) -> dict:
    from app.features.qa.pipeline import answer
    from app.llm.ollama import OllamaLLM

    with kb.db() as con:
        return answer(con, OllamaLLM(), body.question, body.continuity)


@router.post("/ask/stream")
def ask_stream(body: AskBody) -> StreamingResponse:
    """Flux NDJSON : {type: sources} puis {type: delta, text} … puis {type: done}."""
    from app.features.qa.pipeline import answer_stream
    from app.llm.ollama import OllamaLLM

    def gen():
        with kb.db() as con:
            for msg in answer_stream(con, OllamaLLM(), body.question, body.continuity):
                yield json.dumps(msg, ensure_ascii=False) + "\n"

    return StreamingResponse(gen(), media_type="application/x-ndjson")


class StoryBody(BaseModel):
    year: float
    character_ids: list[int] = Field(default_factory=list, max_length=4)
    place_id: int | None = None
    idea: str = Field("", max_length=500)
    tone: str = Field("adventure", max_length=40)
    length: Literal["short", "medium"] = "short"
    continuity: Continuity = "canon"


@router.post("/stories/stream")
def story_stream(body: StoryBody) -> StreamingResponse:
    """Flux NDJSON : facts, outline, delta…, check, done."""
    from app.features.stories.generator import StoryRequest, generate_stream
    from app.llm.ollama import OllamaLLM

    def gen():
        with kb.db() as con:
            for msg in generate_stream(con, OllamaLLM(), StoryRequest(**body.model_dump())):
                yield json.dumps(msg, ensure_ascii=False) + "\n"

    return StreamingResponse(gen(), media_type="application/x-ndjson")
