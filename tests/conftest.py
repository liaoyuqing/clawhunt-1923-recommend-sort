"""测试夹具：真实 PostgreSQL，每次用例前清表，不依赖 sqlite 语义差异。"""

from __future__ import annotations

import os
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.models import Base, Course, Enrollment, Member, TagLink, REVIEW_CONFIRMED

TEST_DSN = os.environ.get("ACADEMY_TEST_DATABASE_URL", "postgresql+psycopg://academy_app@db:5432/clawhunt1923_test")


@pytest.fixture(scope="session")
def engine():
    """整轮测试共用一个引擎；建表用 SQLAlchemy 元数据，与迁移后的结构一致。"""
    eng = create_engine(TEST_DSN, future=True)
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture()
def session(engine):
    """每个用例一个会话，前后清空四张表，用例之间互不污染。"""
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    sess = factory()
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE acad_enrollment, crm_tag_link, acad_course, acad_member"))
    try:
        yield sess
    finally:
        sess.rollback()
        sess.close()


@pytest.fixture()
def org_id() -> str:
    """固定租户 id，让课程与会员处在同一个 org 下。"""
    return "11111111-1111-4111-8111-111111111111"


def make_member(session, org_id, *, name="虚构会员甲", personalization=True, verified=True) -> Member:
    """建一个虚构会员：不写个人信息，只有开关与认证态。"""
    member = Member(
        org_id=uuid.UUID(org_id),
        site_id=uuid.UUID(org_id),
        display_name=name,
        personalization_enabled=personalization,
        is_verified=verified,
    )
    session.add(member)
    session.flush()
    return member


def make_course(session, org_id, *, title, category, weight, start, enroll=0) -> Course:
    """建一门虚构课程。"""
    course = Course(
        org_id=uuid.UUID(org_id),
        site_id=uuid.UUID(org_id),
        title=title,
        category_code=category,
        sort_weight=weight,
        start_date=start,
        enroll_count=enroll,
    )
    session.add(course)
    session.flush()
    return course


def link_tags(session, org_id, *, kind, subject_id, tags, review=REVIEW_CONFIRMED):
    """给会员或课程挂标签；tags 为 (维度, 标签 id) 序列。"""
    rows = [
        TagLink(
            org_id=uuid.UUID(org_id),
            site_id=uuid.UUID(org_id),
            subject_kind=kind,
            subject_id=subject_id,
            dimension=dimension,
            tag_id=tag_id,
            review_status=review,
        )
        for dimension, tag_id in tags
    ]
    session.add_all(rows)
    session.flush()
    return rows


def complete(session, org_id, member, course) -> Enrollment:
    """把一门课登记成会员已完成。"""
    row = Enrollment(
        org_id=uuid.UUID(org_id),
        site_id=uuid.UUID(org_id),
        member_id=member.id,
        course_id=course.id,
        state="completed",
    )
    session.add(row)
    session.flush()
    return row


@pytest.fixture()
def today() -> date:
    """手算基准日固定，避免用例随真实日期漂移。"""
    return date(2026, 11, 30)


@pytest.fixture()
def soon(today) -> date:
    """14 天窗口内的一天。"""
    return today + timedelta(days=7)


@pytest.fixture()
def later(today) -> date:
    """窗口之外的一天。"""
    return today + timedelta(days=40)