"""目录编排：决定走个性化还是退化，并把命中明细写进日志。"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.orm import Session

from app.models import Member
from app.recommend import (
    CourseInput,
    MemberContext,
    TagRef,
    degraded_sort,
    personalized_sort,
)
from app.repository import CountingTagRepository, SqlCourseRepository, SqlTagRepository, TagRepository

logger = logging.getLogger("acad.recommend")

BRANCH_PERSONALIZED = "personalized"
BRANCH_DEGRADED = "degraded"


@dataclass(frozen=True)
class CatalogEntry:
    """目录条目：课程 id 与本次排序得分，hits 供排查日志。"""

    course_id: str
    total: int
    hits: tuple[dict, ...] = ()
    completed: bool = False


@dataclass
class CatalogResult:
    """一次目录排序的完整结果，含计数器快照，便于 AC1 直接断言。"""

    entries: list[CatalogEntry]
    branch: str
    member_tag_calls: int = 0
    course_tag_calls: int = 0

    @property
    def tag_calls(self) -> int:
        """标签查询总次数：退化分支必须恒为 0。"""
        return self.member_tag_calls + self.course_tag_calls


def _as_uuid(value: str) -> uuid.UUID:
    return uuid.UUID(str(value))


def load_member_context(session: Session, member_id: str) -> MemberContext:
    """读会员的隐私开关、认证态与已学课程；此函数不读任何标签。"""
    member = session.get(Member, _as_uuid(member_id))
    if member is None:
        raise LookupError("会员不存在：" + member_id)
    completed, learned = SqlCourseRepository(session).completed_courses(member_id)
    return MemberContext(
        member_id=member_id,
        personalization_enabled=member.personalization_enabled,
        is_verified=member.is_verified,
        completed_course_ids=completed,
        learned_categories=learned,
    )


def _hit_dicts(hits) -> tuple[dict, ...]:
    """RuleHit 转可 JSON 序列化、可直接写日志的 dict。"""
    return tuple({"rule": hit.rule, "delta": hit.delta, "detail": hit.detail} for hit in hits)


def build_catalog(
    session: Session,
    member_id: str,
    *,
    today: date | None = None,
    window_days: int = 14,
    tag_repository: TagRepository | None = None,
) -> CatalogResult:
    """按会员的个性化状态返回目录排序结果。

    退化分支在读完成员上下文后立刻返回：它既不构造 TagRepository，也不调用任何标签查询，
    所以 AC1 断言的 tag_calls 恒为 0，是「一次都没查」而不是「查了没查到」。
    """
    context = load_member_context(session, member_id)
    member = session.get(Member, _as_uuid(member_id))
    courses = SqlCourseRepository(session).list_courses(str(member.org_id))
    day = today or date.today()

    if not context.personalized:
        ranked = degraded_sort(courses)
        logger.info(
            "recommend_sort branch=degraded member=%s courses=%d tag_calls=0 "
            "order=sort_weight_desc,start_date_asc",
            member_id,
            len(ranked),
        )
        return CatalogResult(
            entries=[CatalogEntry(course_id=row.course_id, total=row.total) for row in ranked],
            branch=BRANCH_DEGRADED,
        )

    inner = tag_repository if tag_repository is not None else SqlTagRepository(session)
    counter = CountingTagRepository(inner=inner)
    member_tags: list[TagRef] = counter.tags_for_member(member_id)

    ranked = personalized_sort(
        courses,
        context,
        counter.tags_for_course,
        member_tags,
        day,
        window_days,
    )
    logger.info(
        "recommend_sort branch=personalized member=%s courses=%d member_tag_calls=%d course_tag_calls=%d",
        member_id,
        len(ranked),
        counter.member_calls,
        counter.course_calls,
    )
    return CatalogResult(
        entries=[
            CatalogEntry(
                course_id=row.course_id,
                total=row.total,
                hits=_hit_dicts(row.hits),
                completed=row.completed,
            )
            for row in ranked
        ],
        branch=BRANCH_PERSONALIZED,
        member_tag_calls=counter.member_calls,
        course_tag_calls=counter.course_calls,
    )