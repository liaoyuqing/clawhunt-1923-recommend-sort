"""AC2：已完成过的课程必须排在结果最后一位。"""

from __future__ import annotations

from datetime import date, timedelta

from app.service import build_catalog

from tests.conftest import complete, link_tags, make_course, make_member

TODAY = date(2026, 11, 30)


def seed_five(session, org_id):
    """5 门课，其中 1 门会员已完成；已完成那门各项权重故意给得很高。"""
    member = make_member(session, org_id, name="虚构会员完成", personalization=True, verified=True)
    link_tags(session, org_id, kind="member", subject_id=member.id, tags=[("industry", "ind_a")])
    courses = []
    for index, (title, weight, offset) in enumerate(
        [
            ("课程 1", 50, 5),
            ("课程 2", 40, 6),
            ("课程 3", 30, 7),
            ("课程 4", 20, 8),
            ("课程 5 已学", 60, 9),
        ]
    ):
        item = make_course(
            session,
            org_id,
            title=title,
            category="basic" if index == 0 else "growth",
            weight=weight,
            start=TODAY + timedelta(days=offset),
        )
        link_tags(session, org_id, kind="course", subject_id=item.id, tags=[("industry", "ind_a")])
        courses.append(item)
    complete(session, org_id, member, courses[-1])
    session.commit()
    return member, courses


def test_completed_course_is_last(session, org_id):
    """AC2 主断言：已完成课程落在数组最后一位。"""
    member, courses = seed_five(session, org_id)
    result = build_catalog(session, str(member.id), today=TODAY)
    order = [entry.course_id for entry in result.entries]
    assert order[-1] == str(courses[-1].id)
    assert order.index(str(courses[-1].id)) == len(order) - 1


def test_completed_course_last_even_with_highest_weight(session, org_id):
    """已完成那门课的 sort_weight 最高（60），仍然必须排到最后。"""
    member, courses = seed_five(session, org_id)
    result = build_catalog(session, str(member.id), today=TODAY)
    last = result.entries[-1]
    assert last.total < 0
    rules = {hit["rule"] for hit in last.hits}
    assert "completed_course" in rules
    assert any(hit["delta"] == -100 for hit in last.hits)


def test_completed_course_others_keep_positive_scores(session, org_id):
    """其余四门都为正值，说明最后一位不是「碰巧」排出来的。"""
    member, courses = seed_five(session, org_id)
    result = build_catalog(session, str(member.id), today=TODAY)
    assert all(entry.total > 0 for entry in result.entries[:-1])


def test_two_completed_courses_tie_break_is_deterministic(session, org_id):
    """两门都完成时按课程 id 升序排，翻页不会重复或漏课。"""
    member = make_member(session, org_id, name="虚构会员并列", personalization=True, verified=True)
    first = make_course(session, org_id, title="课程 X", category="growth", weight=10, start=TODAY + timedelta(days=2))
    second = make_course(session, org_id, title="课程 Y", category="growth", weight=10, start=TODAY + timedelta(days=2))
    complete(session, org_id, member, first)
    complete(session, org_id, member, second)
    session.commit()

    order = [entry.course_id for entry in build_catalog(session, str(member.id), today=TODAY).entries]
    assert order == sorted([str(first.id), str(second.id)])
    again = [entry.course_id for entry in build_catalog(session, str(member.id), today=TODAY).entries]
    assert order == again


def test_completed_last_when_weight_exceeds_penalty(session, org_id):
    """回归：sort_weight 可以到 120，光靠 −100 压不住，必须有 completed 分区。"""
    member = make_member(session, org_id, name="虚构会员高权重", personalization=True, verified=True)
    done = make_course(session, org_id, title="课程高权重已学", category="growth", weight=120, start=TODAY + timedelta(days=1))
    fresh = make_course(session, org_id, title="课程普通", category="growth", weight=1, start=TODAY + timedelta(days=90))
    complete(session, org_id, member, done)
    session.commit()

    entries = build_catalog(session, str(member.id), today=TODAY).entries
    assert [entry.course_id for entry in entries] == [str(fresh.id), str(done.id)]
    # 分数确实为正，证明置底是靠分区而不是靠分数
    assert entries[-1].total > 0
    assert entries[-1].completed is True


def test_completed_state_registered_is_not_completed(session, org_id):
    """只有 state=completed 才算学过，registered 不算。"""
    member = make_member(session, org_id, name="虚构会员未完成", personalization=True, verified=True)
    item = make_course(session, org_id, title="课程 Z", category="growth", weight=0, start=TODAY + timedelta(days=30))
    from tests.conftest import Enrollment
    import uuid

    session.add(
        Enrollment(
            org_id=uuid.UUID(org_id),
            site_id=uuid.UUID(org_id),
            member_id=member.id,
            course_id=item.id,
            state="registered",
        )
    )
    session.commit()

    entry = build_catalog(session, str(member.id), today=TODAY).entries[0]
    assert entry.total > 0
    assert "completed_course" not in {hit["rule"] for hit in entry.hits}