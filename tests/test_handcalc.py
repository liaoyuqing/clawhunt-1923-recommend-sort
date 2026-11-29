"""AC3：3 门虚构课程 + 1 个虚构会员，排序与总分必须与 README 手算表逐格一致。"""

from __future__ import annotations

from datetime import date, timedelta

from app.service import build_catalog

from tests.conftest import complete, link_tags, make_course, make_member

# 手算基准日：README 的算例就是按这一天写的，测试与文档共用同一个日子。
TODAY = date(2026, 11, 30)


def build_fixture(session, org_id):
    """按 README 手算表造数：1 个会员 + 3 门课。"""
    member = make_member(session, org_id, name="虚构会员手算", personalization=True, verified=True)
    link_tags(session, org_id, kind="member", subject_id=member.id, tags=[
        ("industry", "ind_a"),
        ("industry", "ind_b"),
        ("track", "trk_a"),
    ])

    course_a = make_course(
        session, org_id,
        title="课程 A 供应链对接",
        category="growth",
        weight=10,
        start=TODAY + timedelta(days=7),
    )
    link_tags(session, org_id, kind="course", subject_id=course_a.id, tags=[
        ("industry", "ind_a"),
        ("industry", "ind_b"),
    ])

    course_b = make_course(
        session, org_id,
        title="课程 B 赛道选品",
        category="operation",
        weight=8,
        start=TODAY + timedelta(days=40),
    )
    link_tags(session, org_id, kind="course", subject_id=course_b.id, tags=[
        ("track", "trk_a"),
    ])

    course_c = make_course(
        session, org_id,
        title="课程 C 基础合规",
        category="basic",
        weight=5,
        start=TODAY + timedelta(days=3),
    )
    link_tags(session, org_id, kind="course", subject_id=course_c.id, tags=[
        ("interest_topic", "itp_x"),
    ])
    complete(session, org_id, member, course_c)
    session.commit()
    return member, course_a, course_b, course_c


def test_handcalc_totals_match_readme(session, org_id):
    """三门课的总分等于 README 手算表：A=43 / B=23 / C=−87。"""
    member, course_a, course_b, course_c = build_fixture(session, org_id)
    result = build_catalog(session, str(member.id), today=TODAY)
    totals = {entry.course_id: entry.total for entry in result.entries}

    assert totals[str(course_a.id)] == 43
    assert totals[str(course_b.id)] == 23
    assert totals[str(course_c.id)] == -87


def test_handcalc_order_matches_readme(session, org_id):
    """排序结果与 README 手算表一致：A、B、C。"""
    member, course_a, course_b, course_c = build_fixture(session, org_id)
    result = build_catalog(session, str(member.id), today=TODAY)
    order = [entry.course_id for entry in result.entries]
    assert order == [str(course_a.id), str(course_b.id), str(course_c.id)]


def test_handcalc_hit_breakdown_matches_readme(session, org_id):
    """逐条校对命中明细，任何一条规则的增量写错都会在这里露出来。"""
    member, course_a, course_b, course_c = build_fixture(session, org_id)
    result = build_catalog(session, str(member.id), today=TODAY)
    by_course = {entry.course_id: entry for entry in result.entries}

    detail_a = {hit["rule"]: hit["delta"] for hit in by_course[str(course_a.id)].hits}
    assert detail_a == {"tag_overlap": 20, "new_category": 5, "upcoming_start": 8, "sort_weight": 10}

    detail_b = {hit["rule"]: hit["delta"] for hit in by_course[str(course_b.id)].hits}
    assert detail_b == {"tag_overlap": 10, "new_category": 5, "sort_weight": 8}

    detail_c = {hit["rule"]: hit["delta"] for hit in by_course[str(course_c.id)].hits}
    assert detail_c == {"completed_course": -100, "upcoming_start": 8, "sort_weight": 5}


def test_handcalc_total_equals_sum_of_hits(session, org_id):
    """自洽检查：总分必须等于明细各项之和，不允许有「暗分」。"""
    member, _, _, _ = build_fixture(session, org_id)
    for entry in build_catalog(session, str(member.id), today=TODAY).entries:
        assert entry.total == sum(hit["delta"] for hit in entry.hits)


def test_handcalc_count_of_rows(session, org_id):
    """目录共 3 行，不多不少。"""
    member, _, _, _ = build_fixture(session, org_id)
    assert len(build_catalog(session, str(member.id), today=TODAY).entries) == 3