"""目录编排：决定走个性化还是退化，并把命中明细写进日志。"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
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
from app.repository import (
    CountingCourseRepository,
    CountingTagRepository,
    CourseRepository,
    SqlCourseRepository,
    SqlTagRepository,
    TagRepository,
)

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
    enrollment_reads: int = 0

    @property
    def tag_calls(self) -> int:
        """标签查询总次数：退化分支必须恒为 0。"""
        return self.member_tag_calls + self.course_tag_calls


def _as_uuid(value: str) -> uuid.UUID:
    return uuid.UUID(str(value))


def load_member_context(
    session: Session,
    member_id: str,
    *,
    course_repository: CourseRepository | None = None,
) -> MemberContext:
    """读会员的隐私开关与认证态；只有个性化可用时才去查报名表。

    退化路径下本地不读报名表：返回的已完成课程与已学类别都是空集合。
    这一点比「不查标签」更严格——关闭个性化的会员连已学课程都不需要被读出来，
    因为退化排序只用 sort_weight 与开课日。
    """
    member = session.get(Member, _as_uuid(member_id))
    if member is None:
        raise LookupError("会员不存在：" + member_id)

    enabled = bool(member.is_verified and member.personalization_enabled)
    if not enabled:
        return MemberContext(
            member_id=member_id,
            personalization_enabled=member.personalization_enabled,
            is_verified=member.is_verified,
        )

    repository = course_repository if course_repository is not None else SqlCourseRepository(session)
    completed, learned = repository.completed_courses(member_id)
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


def build_degraded_catalog(
    session: Session,
    member_id: str,
    *,
    today: date | None = None,
    course_repository: CourseRepository | None = None,
) -> CatalogResult:
    """只走退化分支的目录：不读报名表、不读标签，供兜底与降级开关复用。"""
    inner = course_repository if course_repository is not None else SqlCourseRepository(session)
    counter = CountingCourseRepository(inner=inner)
    member = session.get(Member, _as_uuid(member_id))
    if member is None:
        raise LookupError("会员不存在：" + member_id)
    ranked = degraded_sort(counter.list_courses(str(member.org_id)))
    del today  # 退化排序不看日期，保留参数只为签名一致
    logger.info(
        "recommend_sort branch=degraded member=%s courses=%d tag_calls=0 "
        "enrollment_reads=0 order=sort_weight_desc,start_date_asc",
        member_id,
        len(ranked),
    )
    return CatalogResult(
        entries=[CatalogEntry(course_id=row.course_id, total=row.total) for row in ranked],
        branch=BRANCH_DEGRADED,
        enrollment_reads=counter.completed_calls,
    )


def build_catalog(
    session: Session,
    member_id: str,
    *,
    today: date | None = None,
    window_days: int = 14,
    tag_repository: TagRepository | None = None,
    course_repository: CourseRepository | None = None,
) -> CatalogResult:
    """按会员的个性化状态返回目录排序结果。

    退化分支在读完成员隐私开关后立刻返回：既不读报名表，也不构造 TagRepository，
    更不调用任何标签查询，所以 AC1 断言的 tag_calls 恒为 0，是「一次都没查」
    而不是「查了没查到」。
    """
    inner_courses = course_repository if course_repository is not None else SqlCourseRepository(session)
    course_counter = CountingCourseRepository(inner=inner_courses)
    context = load_member_context(session, member_id, course_repository=course_counter)
    member = session.get(Member, _as_uuid(member_id))
    courses = course_counter.list_courses(str(member.org_id))
    day = today or date.today()

    if not context.personalized:
        ranked = degraded_sort(courses)
        logger.info(
            "recommend_sort branch=degraded member=%s courses=%d tag_calls=0 "
            "enrollment_reads=0 order=sort_weight_desc,start_date_asc",
            member_id,
            len(ranked),
        )
        return CatalogResult(
            entries=[CatalogEntry(course_id=row.course_id, total=row.total) for row in ranked],
            branch=BRANCH_DEGRADED,
            enrollment_reads=course_counter.completed_calls,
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
        enrollment_reads=course_counter.completed_calls,
    )