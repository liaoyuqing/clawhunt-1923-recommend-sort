"""AC1：关闭个性化 / 未认证时不查询任何标签，退化为权重降序 + 开课时间升序。"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest

from app.models import TagLink
from app.repository import CountingTagRepository, SqlTagRepository
from app.service import BRANCH_DEGRADED, BRANCH_PERSONALIZED, build_catalog

from tests.conftest import complete, link_tags, make_course, make_member, REVIEW_CONFIRMED

TODAY = date(2026, 11, 30)


class BombTagRepository:
    """只要被调用就炸的仓库：用来证明退化路径一次都没查标签。"""

    def __init__(self) -> None:
        self.calls = 0

    def tags_for_member(self, member_id: str):
        self.calls += 1
        raise AssertionError("退化路径不得查询会员标签")

    def tags_for_course(self, course_id: str):
        self.calls += 1
        raise AssertionError("退化路径不得查询课程标签")


def seed_catalog(session, org_id, count=3):
    """造一组课程：权重与开课日刻意交叉，验证降序 + 升序的组合顺序。"""
    plan = [
        ("课程甲", "growth", 30, 10),
        ("课程乙", "growth", 30, 3),
        ("课程丙", "basic", 50, 20),
    ][:count]
    return [
        make_course(
            session,
            org_id,
            title=title,
            category=category,
            weight=weight,
            start=TODAY + timedelta(days=offset),
        )
        for title, category, weight, offset in plan
    ]


def test_disabled_member_never_touches_tag_link(session, org_id):
    """AC1 主断言：personalization_enabled=false 时标签查询次数为 0。"""
    member = make_member(session, org_id, name="虚构会员乙", personalization=False, verified=True)
    courses = seed_catalog(session, org_id)
    link_tags(session, org_id, kind="member", subject_id=member.id, tags=[("industry", "ind_a")])
    for item in courses:
        link_tags(session, org_id, kind="course", subject_id=item.id, tags=[("industry", "ind_a")])
    session.commit()

    bomb = BombTagRepository()
    result = build_catalog(session, str(member.id), today=TODAY, tag_repository=bomb)

    assert result.tag_calls == 0
    assert bomb.calls == 0
    assert result.branch == BRANCH_DEGRADED


def test_disabled_member_reads_no_enrollment(session, org_id):
    """关闭个性化时连报名表都不读：已学课程是画像数据，退化排序用不上。"""
    member = make_member(session, org_id, name="虚构会员壬", personalization=False, verified=True)
    courses = seed_catalog(session, org_id)
    complete(session, org_id, member, courses[0])
    session.commit()

    result = build_catalog(session, str(member.id), today=TODAY)

    assert result.branch == BRANCH_DEGRADED
    assert result.enrollment_reads == 0
    assert result.tag_calls == 0


def test_control_run_does_query_tags(session, org_id):
    """对照组：同一批数据、个性化开着时，标签确实被查了（否则主断言没意义）。"""
    member = make_member(session, org_id, name="虚构会员丙", personalization=True, verified=True)
    courses = seed_catalog(session, org_id, count=2)
    link_tags(session, org_id, kind="member", subject_id=member.id, tags=[("industry", "ind_a")])
    for item in courses:
        link_tags(session, org_id, kind="course", subject_id=item.id, tags=[("industry", "ind_a")])
    session.commit()

    result = build_catalog(session, str(member.id), today=TODAY)

    assert result.branch == BRANCH_PERSONALIZED
    assert result.tag_calls == 3
    assert result.member_tag_calls == 1
    assert result.course_tag_calls == 2
    assert result.enrollment_reads == 1


def test_unverified_member_also_degrades(session, org_id):
    """未认证会员走同一条退化路径，同样不查标签。"""
    member = make_member(session, org_id, name="虚构会员丁", personalization=True, verified=False)
    seed_catalog(session, org_id)
    session.commit()

    bomb = BombTagRepository()
    result = build_catalog(session, str(member.id), today=TODAY, tag_repository=bomb)
    assert result.tag_calls == 0
    assert bomb.calls == 0
    assert result.branch == BRANCH_DEGRADED


def test_explicit_degraded_catalog_never_reads_anything_profile_like(session, org_id):
    """兜底入口同样干净：不查标签、不读报名表，只按权重与开课日排序。"""
    from app.service import build_degraded_catalog

    member = make_member(session, org_id, name="虚构会员癸", personalization=True, verified=True)
    courses = seed_catalog(session, org_id)
    complete(session, org_id, member, courses[0])
    link_tags(session, org_id, kind="member", subject_id=member.id, tags=[("industry", "ind_a")])
    for item in courses:
        link_tags(session, org_id, kind="course", subject_id=item.id, tags=[("industry", "ind_a")])
    session.commit()

    result = build_degraded_catalog(session, str(member.id), today=TODAY)
    assert result.branch == BRANCH_DEGRADED
    assert result.tag_calls == 0
    assert result.enrollment_reads == 0
    assert [entry.total for entry in result.entries] == [50, 30, 30]


def test_degraded_order_is_weight_then_start_date(session, org_id):
    """退化排序：权重降序优先，权重相同再按开课时间升序。"""
    member = make_member(session, org_id, name="虚构会员戊", personalization=False)
    first, second, third = seed_catalog(session, org_id)
    session.commit()

    result = build_catalog(session, str(member.id), today=TODAY)
    order = [entry.course_id for entry in result.entries]
    assert order == [str(third.id), str(second.id), str(first.id)]


def test_degraded_total_equals_sort_weight(session, org_id):
    """退化分支的总分就是 sort_weight，没有任何画像加分混进来。"""
    member = make_member(session, org_id, name="虚构会员己", personalization=False)
    courses = seed_catalog(session, org_id)
    link_tags(session, org_id, kind="member", subject_id=member.id, tags=[("industry", "ind_a")])
    for item in courses:
        link_tags(session, org_id, kind="course", subject_id=item.id, tags=[("industry", "ind_a")])
    session.commit()

    result = build_catalog(session, str(member.id), today=TODAY)
    weights = {str(item.id): item.sort_weight for item in courses}
    assert all(entry.total == weights[entry.course_id] for entry in result.entries)
    assert all(entry.hits == () for entry in result.entries)


def test_degraded_ignores_profile_tags_entirely(session, org_id):
    """即便库里堆满标签，退化分支的分数也与标签无关：加更多标签结果不变。"""
    member = make_member(session, org_id, name="虚构会员庚", personalization=False)
    courses = seed_catalog(session, org_id)
    session.commit()
    before = [(e.course_id, e.total) for e in build_catalog(session, str(member.id), today=TODAY).entries]

    link_tags(session, org_id, kind="member", subject_id=member.id, tags=[("track", "trk_a")])
    for item in courses:
        link_tags(session, org_id, kind="course", subject_id=item.id, tags=[("track", "trk_a")])
    session.commit()
    after = [(e.course_id, e.total) for e in build_catalog(session, str(member.id), today=TODAY).entries]

    assert before == after


def test_counting_repository_counts_each_call():
    """计数器本身要准：调用多少次就记多少次，不吞异常也不虚增。"""
    inner = fake_tag_repo()
    counter = CountingTagRepository(inner=inner)
    assert counter.call_count == 0
    counter.tags_for_member("member-a")
    counter.tags_for_course("course-a")
    counter.tags_for_course("course-b")
    assert counter.member_calls == 1
    assert counter.course_calls == 2
    assert counter.call_count == 3


def test_trailing_whitespace_or_extra_tag_link_rows_do_not_leak(session, org_id):
    """未确认标签不参与匹配：库里放着待确认标签，分数也不该变。"""
    member = make_member(session, org_id, name="虚构会员辛", personalization=True)
    course = make_course(session, org_id, title="课程丁", category="growth", weight=0, start=TODAY + timedelta(days=3))
    link_tags(session, org_id, kind="member", subject_id=member.id, tags=[("industry", "ind_a")])
    link_tags(session, org_id, kind="course", subject_id=course.id, tags=[("industry", "ind_a")])
    link_tags(
        session,
        org_id,
        kind="course",
        subject_id=course.id,
        tags=[("industry", "ind_b")],
        review="待确认",
    )
    session.commit()

    result = build_catalog(session, str(member.id), today=TODAY)
    hit = result.entries[0].hits[0]
    assert "ind_b" not in hit["detail"]
    assert hit["delta"] == 10


def fake_tag_repo():
    """最小可用的标签仓库替身，只回固定标签。"""
    from app.recommend import TagRef

    class _Fake:
        def tags_for_member(self, member_id):
            return [TagRef(dimension="industry", tag_id="ind_a")]

        def tags_for_course(self, course_id):
            return [TagRef(dimension="industry", tag_id="ind_a")]

    return _Fake()