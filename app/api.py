"""FastAPI 路由：课程目录接口，sort=recommended 走规则打分。"""

from __future__ import annotations

import logging

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import load_settings
from app.db import get_session
from app.models import Course, Member
from app.recommend import PersonalizationDisabledError
from app.repository import SqlCourseRepository
from app.service import build_catalog, build_degraded_catalog

logger = logging.getLogger("acad.api")
settings = load_settings()
app = FastAPI(title="Academy Catalog", version="1.0.0")

VALID_SORTS = ("recommended", "newest", "hot")


@app.get("/healthz")
def healthz() -> dict:
    """存活探针：只看进程，不查库。"""
    return {"status": "ok"}


@app.get("/api/academy/courses")
def list_courses(
    member_id: str = Query(..., description="当前登录会员 id"),
    sort: str = Query("recommended"),
    category_code: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int | None = Query(None, ge=1),
    session: Session = Depends(get_session),
) -> JSONResponse:
    """课程目录：recommended 走规则打分，newest / hot 保持原有行为。"""
    if sort not in VALID_SORTS:
        raise HTTPException(status_code=422, detail="sort 只接受 recommended / newest / hot")
    size = min(page_size or settings.page_size_default, settings.page_size_max)
    offset = (page - 1) * size

    if sort == "recommended":
        try:
            result = build_catalog(session, member_id, window_days=settings.recommend_window_days)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PersonalizationDisabledError:
            # 边界兜底：会员在读取上下文之后又把开关关掉时，不让进程抛 500，
            # 直接退化成纯运营排序，响应仍是 200 且没有任何标签查询。
            logger.warning("personalization disabled mid-flight member=%s -> degraded", member_id)
            result = build_degraded_catalog(session, member_id)
        window = result.entries[offset : offset + size]
        return JSONResponse(
            {
                "sort": "recommended",
                "branch": result.branch,
                "page": page,
                "page_size": size,
                "total": len(result.entries),
                "tag_calls": result.tag_calls,
                "enrollment_reads": result.enrollment_reads,
                "items": [
                    {
                        "course_id": row.course_id,
                        "total": row.total,
                        "completed": row.completed,
                        "hits": [dict(hit) for hit in row.hits],
                    }
                    for row in window
                ],
            }
        )

    rows = _plain_list(session, member_id, category_code, newest=(sort == "newest"))
    window = rows[offset : offset + size]
    return JSONResponse(
        {
            "sort": sort,
            "branch": "plain",
            "page": page,
            "page_size": size,
            "total": len(rows),
            "items": window,
        }
    )


def _plain_list(session: Session, member_id: str, category_code: str | None, *, newest: bool) -> list[dict]:
    """newest / hot 的原有排序，行为与改造前一致。"""
    member = session.get(Member, _uuid(member_id))
    if member is None:
        raise HTTPException(status_code=404, detail="会员不存在")
    courses = SqlCourseRepository(session).list_courses(str(member.org_id), category_code)
    if newest:
        courses = sorted(courses, key=lambda item: (item.start_date, item.course_id), reverse=True)
    else:
        courses = sorted(courses, key=lambda item: (-item.sort_weight, item.course_id))
    titles = {
        str(row.id): row.title
        for row in session.execute(select(Course).where(Course.deleted_at.is_(None))).scalars()
    }
    return [
        {
            "course_id": item.course_id,
            "title": titles.get(item.course_id, ""),
            "category_code": item.category_code,
            "start_date": item.start_date.isoformat(),
        }
        for item in courses
    ]


def _uuid(value: str):
    import uuid

    return uuid.UUID(str(value))