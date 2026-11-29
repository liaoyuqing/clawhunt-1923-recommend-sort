"""反向对照：证明 AC1 / AC2 的检查在错误实现下确实会变红。

这两条用例断言的是「坏实现确实坏了」，不是「好实现对」。它们让正向用例的
通过变得有意义：如果改成错误的写法，正向那批用例照样全绿，而这两条会响。
"""

from __future__ import annotations

from datetime import date, timedelta

from app.service import build_catalog

from tests.conftest import complete, link_tags, make_course, make_member
from tests.twin_impl import LoopholeService, ScoreOnlyRanker

TODAY = date(2026, 11, 30)


def test_preloading_tags_breaks_ac1(session, org_id):
    """坏写法把标签查在分支之前，标签调用次数立刻不再是 0。"""
    member = make_member(session, org_id, name="虚构会员反例一", personalization=False, verified=True)
    course = make_course(session, org_id, title="课程反例一", category="growth", weight=10, start=TODAY + timedelta(days=3))
    link_tags(session, org_id, kind="member", subject_id=member.id, tags=[("industry", "ind_a")])
    link_tags(session, org_id, kind="course", subject_id=course.id, tags=[("industry", "ind_a")])
    session.commit()

    good = build_catalog(session, str(member.id), today=TODAY)
    bad = LoopholeService(session).build(str(member.id), today=TODAY)

    assert good.tag_calls == 0
    assert bad.tag_calls >= 1
    assert good.tag_calls != bad.tag_calls


def test_score_only_ranking_breaks_ac2(session, org_id):
    """坏写法只按总分排序，高权重的已完成课程被排到第一位。"""
    member = make_member(session, org_id, name="虚构会员反例二", personalization=True, verified=True)
    done = make_course(session, org_id, title="课程高权重已学", category="growth", weight=120, start=TODAY + timedelta(days=1))
    fresh = make_course(session, org_id, title="课程普通未学", category="growth", weight=1, start=TODAY + timedelta(days=90))
    complete(session, org_id, member, done)
    session.commit()

    entries = build_catalog(session, str(member.id), today=TODAY).entries
    correct_order = [entry.course_id for entry in entries]
    assert correct_order[-1] == str(done.id)
    assert correct_order[0] == str(fresh.id)

    rows = [(entry.course_id, entry.total) for entry in entries]
    broken_order = ScoreOnlyRanker().rank(rows)
    assert broken_order[0] == str(done.id)
    assert broken_order != correct_order