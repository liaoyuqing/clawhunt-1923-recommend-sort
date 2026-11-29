"""仓库层：CRM 标签与课程/报名的读取。标签只在这里按需查询。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import REVIEW_CONFIRMED, SUBJECT_COURSE, SUBJECT_MEMBER, Course, Enrollment, TagLink
from app.recommend import CourseInput, MemberContext, TagRef


class TagRepository(Protocol):
    """标签读取协议：实现方可以是数据库、也可以是不可用的桩。"""

    def tags_for_member(self, member_id: str) -> list[TagRef]:
        ...

    def tags_for_course(self, course_id: str) -> list[TagRef]:
        ...


class CourseRepository(Protocol):
    """课程目录与学习记录读取协议。"""

    def list_courses(self, org_id: str, category_code: str | None = None) -> list[CourseInput]:
        ...

    def completed_courses(self, member_id: str) -> tuple[frozenset[str], frozenset[str]]:
        ...


class SqlTagRepository:
    """真实实现：只取 review_status=已确认 的标签，按 subject 分别查。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def _load(self, subject_kind: str, subject_id: str) -> list[TagRef]:
        stmt = (
            select(TagLink.dimension, TagLink.tag_id)
            .where(
                TagLink.subject_kind == subject_kind,
                TagLink.subject_id == uuid.UUID(subject_id),
                TagLink.review_status == REVIEW_CONFIRMED,
                TagLink.deleted_at.is_(None),
            )
            .order_by(TagLink.dimension, TagLink.tag_id)
        )
        return [TagRef(dimension=row[0], tag_id=row[1]) for row in self._session.execute(stmt)]

    def tags_for_member(self, member_id: str) -> list[TagRef]:
        return self._load(SUBJECT_MEMBER, member_id)

    def tags_for_course(self, course_id: str) -> list[TagRef]:
        return self._load(SUBJECT_COURSE, course_id)


@dataclass
class CountingTagRepository:
    """计数包装：AC1 用它断言「关闭个性化时标签查询次数为 0」。

    只统计打到内层仓库的调用；退化路径压根不构造内层仓库，也不调用本类，
    所以这里记到 0 就是「一次都没查」，不是「查了但没查到」。
    """

    inner: TagRepository
    member_calls: int = 0
    course_calls: int = 0
    seen_dimensions: set[str] = field(default_factory=set)

    @property
    def call_count(self) -> int:
        """总调用次数：AC1 断言的唯一数值。"""
        return self.member_calls + self.course_calls

    def tags_for_member(self, member_id: str) -> list[TagRef]:
        self.member_calls += 1
        tags = self.inner.tags_for_member(member_id)
        self.seen_dimensions.update(tag.dimension for tag in tags)
        return tags

    def tags_for_course(self, course_id: str) -> list[TagRef]:
        self.course_calls += 1
        tags = self.inner.tags_for_course(course_id)
        self.seen_dimensions.update(tag.dimension for tag in tags)
        return tags


@dataclass
class CountingCourseRepository:
    """计数包装：AC1 用它断言退化路径一次都没读报名表。

    关闭个性化的会员只需要 sort_weight 与开课日，已学课程是纯粹的画像数据。
    退化分支不构造内层仓库、也不调用 completed_courses，所以这里记到 0
    就是「一次都没读」，与标签计数是同一套证据逻辑。
    """

    inner: CourseRepository
    completed_calls: int = 0

    def list_courses(self, org_id: str, category_code: str | None = None) -> list[CourseInput]:
        return self.inner.list_courses(org_id, category_code)

    def completed_courses(self, member_id: str) -> tuple[frozenset[str], frozenset[str]]:
        self.completed_calls += 1
        return self.inner.completed_courses(member_id)


class SqlCourseRepository:
    """课程与学习的真实读取实现。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def list_courses(self, org_id: str, category_code: str | None = None) -> list[CourseInput]:
        stmt = select(Course).where(Course.org_id == uuid.UUID(org_id), Course.deleted_at.is_(None))
        if category_code:
            stmt = stmt.where(Course.category_code == category_code)
        stmt = stmt.order_by(Course.sort_weight.desc(), Course.start_date.asc(), Course.id.asc())
        return [
            CourseInput(
                course_id=str(row.id),
                category_code=row.category_code,
                sort_weight=row.sort_weight,
                start_date=row.start_date,
            )
            for row in self._session.execute(stmt).scalars()
        ]

    def completed_courses(self, member_id: str) -> tuple[frozenset[str], frozenset[str]]:
        """一次查出已学课程 id 集合与已学类别集合，供会员上下文使用。"""
        stmt = (
            select(Enrollment.course_id, Course.category_code)
            .join(Course, Course.id == Enrollment.course_id)
            .where(
                Enrollment.member_id == uuid.UUID(member_id),
                Enrollment.state == "completed",
                Enrollment.deleted_at.is_(None),
            )
        )
        course_ids: set[str] = set()
        categories: set[str] = set()
        for course_id, category_code in self._session.execute(stmt):
            course_ids.add(str(course_id))
            categories.add(category_code)
        return frozenset(course_ids), frozenset(categories)


@dataclass(frozen=True)
class CatalogRow:
    """目录接口返回给前端的一行。"""

    course_id: str
    title: str
    category_code: str
    start_date: date
    total: int
    hits: Sequence[dict]
