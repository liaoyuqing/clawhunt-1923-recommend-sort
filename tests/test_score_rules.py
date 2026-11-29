"""逐条规则的单测：标签重合、新类别、已完成、开课窗口、运营权重。"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.recommend import (
    COMPLETED_PENALTY,
    NEW_CATEGORY_POINTS,
    TAG_OVERLAP_MAX_PER_DIMENSION,
    TAG_OVERLAP_POINTS,
    UPCOMING_WINDOW_POINTS,
    CourseInput,
    MemberContext,
    PersonalizationDisabledError,
    TagRef,
    completed_penalty,
    new_category_score,
    recommend_score,
    sort_weight_score,
    tag_overlap_score,
    upcoming_window_score,
)

TODAY = date(2026, 11, 30)


def course(cid="course-a", category="growth", weight=0, start=None) -> CourseInput:
    """构造一门课的输入视图。"""
    return CourseInput(
        course_id=cid,
        category_code=category,
        sort_weight=weight,
        start_date=start or (TODAY + timedelta(days=7)),
    )


def member(**kwargs) -> MemberContext:
    """构造会员上下文；默认已认证且开着个性化。"""
    base = dict(member_id="member-a", personalization_enabled=True, is_verified=True)
    base.update(kwargs)
    return MemberContext(**base)


def tags(dimension: str, *ids: str) -> list[TagRef]:
    """一维标签列表的简写。"""
    return [TagRef(dimension=dimension, tag_id=tag_id) for tag_id in ids]


def test_single_overlap_adds_ten_points():
    """一个重合标签 +10。"""
    total, hits = tag_overlap_score(tags("industry", "ind_a"), tags("industry", "ind_a"))
    assert total == TAG_OVERLAP_POINTS == 10
    assert len(hits) == 1
    assert hits[0].rule == "tag_overlap"
    assert hits[0].delta == 10


def test_non_overlapping_tags_score_zero():
    """标签不重合不计分，也不产生明细。"""
    total, hits = tag_overlap_score(tags("industry", "ind_a"), tags("industry", "ind_b"))
    assert total == 0
    assert hits == []


def test_same_dimension_caps_at_three():
    """同一维度 4 个重合只计 3 个，第 4 个不带来任何分。"""
    four = tags("industry", "ind_a", "ind_b", "ind_c", "ind_d")
    total, hits = tag_overlap_score(four, four)
    assert total == TAG_OVERLAP_POINTS * TAG_OVERLAP_MAX_PER_DIMENSION == 30
    assert "ind_d" not in hits[0].detail
    assert "超出单维度上限" in hits[0].detail


def test_cap_keeps_lowest_tag_ids_deterministically():
    """超出上限时按标签 id 升序取前 3，多次调用结果完全一致。"""
    member_tags = tags("industry", "ind_z", "ind_a", "ind_m", "ind_b")
    course_tags = tags("industry", "ind_z", "ind_a", "ind_m", "ind_b")
    first = tag_overlap_score(member_tags, course_tags)
    second = tag_overlap_score(list(reversed(member_tags)), list(reversed(course_tags)))
    assert first == second
    for tag_id in ("ind_a", "ind_b", "ind_m"):
        assert tag_id in first[1][0].detail
    assert first[0] == 30


def test_dimensions_are_counted_separately():
    """四个维度各计各的，互不共享 3 个配额。"""
    member_tags = (
        tags("industry", "ind_a", "ind_b", "ind_c", "ind_d")
        + tags("track", "trk_a", "trk_b", "trk_c", "trk_d")
    )
    total, hits = tag_overlap_score(member_tags, member_tags)
    assert total == 60
    assert len(hits) == 2


def test_new_category_adds_five():
    """课程类别没学过 +5。"""
    score, hits = new_category_score(course(category="growth"), member(learned_categories=frozenset({"basic"})))
    assert score == NEW_CATEGORY_POINTS == 5
    assert hits[0].rule == "new_category"


def test_learned_category_scores_zero():
    """已学过的类别不再加分，也不产生明细。"""
    score, hits = new_category_score(course(category="basic"), member(learned_categories=frozenset({"basic"})))
    assert score == 0
    assert hits == []


def test_completed_course_penalty_is_minus_hundred():
    """已完成同一课程 −100。"""
    score, hits = completed_penalty(course(cid="course-c"), member(completed_course_ids=frozenset({"course-c"})))
    assert score == COMPLETED_PENALTY == -100
    assert hits[0].delta == -100


def test_uncompleted_course_has_no_penalty():
    """没学过就不扣分。"""
    score, hits = completed_penalty(course(cid="course-a"), member(completed_course_ids=frozenset({"course-c"})))
    assert score == 0
    assert hits == []


@pytest.mark.parametrize(
    ("offset", "expected"),
    [(0, 8), (7, 8), (14, 8), (15, 0), (-1, 0), (-30, 0)],
)
def test_upcoming_window_boundaries(offset, expected):
    """第 0 天到第 14 天算窗口内，第 15 天与已开课都不算。"""
    score, _ = upcoming_window_score(course(start=TODAY + timedelta(days=offset)), TODAY)
    assert score == expected
    assert score in (0, UPCOMING_WINDOW_POINTS)


def test_window_length_is_configurable():
    """窗口天数由配置注入，21 天时不按 14 天算。"""
    start = TODAY + timedelta(days=20)
    assert upcoming_window_score(course(start=start), TODAY, 14)[0] == 0
    assert upcoming_window_score(course(start=start), TODAY, 21)[0] == 8


def test_sort_weight_is_added_as_is():
    """运营权重原样进总分。"""
    assert sort_weight_score(course(weight=35))[0] == 35
    assert sort_weight_score(course(weight=0))[1] == []


def test_recommend_score_sums_all_rules():
    """五条规则相加，总分等于各部分之和。"""
    ctx = member(learned_categories=frozenset({"basic"}))
    target = course(cid="course-a", category="growth", weight=10)
    member_tags = tags("industry", "ind_a", "ind_b")
    course_tags = tags("industry", "ind_a", "ind_b")
    result = recommend_score(target, ctx, member_tags, course_tags, TODAY)
    assert result.total == 20 + 5 + 0 + 8 + 10 == 43
    rules = {hit.rule for hit in result.hits}
    assert rules == {"tag_overlap", "new_category", "upcoming_start", "sort_weight"}


def test_recommend_score_returns_hit_detail():
    """每条命中都要带规则名、增量与人能读的原因，供日志排查。"""
    ctx = member()
    result = recommend_score(course(), ctx, tags("industry", "ind_a"), tags("industry", "ind_a"), TODAY)
    assert result.hits
    for hit in result.hits:
        assert hit.rule and isinstance(hit.delta, int) and hit.detail


def test_recommend_score_refuses_disabled_member():
    """关闭个性化的会员不该进打分函数，进来就是编排层写错了。"""
    with pytest.raises(PersonalizationDisabledError):
        recommend_score(course(), member(personalization_enabled=False), [], [], TODAY)


def test_recommend_score_refuses_unverified_member():
    """未认证会员同样不能进打分函数。"""
    with pytest.raises(PersonalizationDisabledError):
        recommend_score(course(), member(is_verified=False), [], [], TODAY)