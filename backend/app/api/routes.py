from typing import Literal

from fastapi import APIRouter, HTTPException, Query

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
