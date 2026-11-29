"""接口层：GET /api/academy/courses 各分支行为，以及既有 sort 不被改坏。"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.api import app
from app.db import get_session
from app.service import BRANCH_DEGRADED, BRANCH_PERSONALIZED

from tests.conftest import complete, link_tags, make_course, make_member

TODAY = date(2026, 11, 30)


@pytest.fixture()
def client(session):
    """把测试会话塞进依赖，接口层与真实路由一致，但库是测试库。"""

    def override():
        yield session

    app.dependency_overrides[get_session] = override
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def seed(session, org_id):
    """两门课、一个开着个性化的会员。"""
    member = make_member(session, org_id, name="虚构会员接口", personalization=True, verified=True)
    link_tags(session, org_id, kind="member", subject_id=member.id, tags=[("industry", "ind_a")])
    hot = make_course(session, org_id, title="课程热", category="growth", weight=20, start=TODAY + timedelta(days=5))
    cold = make_course(session, org_id, title="课程冷", category="basic", weight=1, start=TODAY + timedelta(days=60))
    link_tags(session, org_id, kind="course", subject_id=hot.id, tags=[("industry", "ind_a")])
    session.commit()
    return member, hot, cold


def test_recommended_returns_branch_and_items(client, session, org_id):
    """recommended 返回 branch、总分与明细。"""
    member, hot, _ = seed(session, org_id)
    response = client.get("/api/academy/courses", params={"member_id": str(member.id), "sort": "recommended"})
    assert response.status_code == 200
    body = response.json()
    assert body["sort"] == "recommended"
    assert body["branch"] == BRANCH_PERSONALIZED
    assert body["total"] == 2
    assert body["items"][0]["course_id"] == str(hot.id)
    assert isinstance(body["items"][0]["hits"], list)


def test_recommended_reports_zero_tag_calls_when_disabled(client, session, org_id):
    """关闭个性化的会员走接口时，响应里的 tag_calls 必须是 0。"""
    member = make_member(session, org_id, name="虚构会员接口关", personalization=False)
    make_course(session, org_id, title="课程甲", category="growth", weight=3, start=TODAY + timedelta(days=9))
    session.commit()

    response = client.get("/api/academy/courses", params={"member_id": str(member.id)})
    assert response.status_code == 200
    assert response.json()["branch"] == BRANCH_DEGRADED
    assert response.json()["tag_calls"] == 0


def test_newest_keeps_original_behaviour(client, session, org_id):
    """newest 仍然按开课时间倒序，不受推荐改造影响。"""
    member, hot, cold = seed(session, org_id)
    response = client.get("/api/academy/courses", params={"member_id": str(member.id), "sort": "newest"})
    body = response.json()
    assert body["sort"] == "newest"
    assert body["branch"] == "plain"
    assert [item["course_id"] for item in body["items"]] == [str(cold.id), str(hot.id)]


def test_hot_keeps_original_behaviour(client, session, org_id):
    """hot 仍然按运营权重倒序。"""
    member, hot, cold = seed(session, org_id)
    response = client.get("/api/academy/courses", params={"member_id": str(member.id), "sort": "hot"})
    body = response.json()
    assert [item["course_id"] for item in body["items"]] == [str(hot.id), str(cold.id)]


def test_unknown_sort_is_rejected(client, session, org_id):
    """未知 sort 返回 422，而不是悄悄回落成推荐。"""
    member, _, _ = seed(session, org_id)
    response = client.get("/api/academy/courses", params={"member_id": str(member.id), "sort": "price"})
    assert response.status_code == 422


def test_unknown_member_is_404(client, session, org_id):
    """会员不存在返回 404。"""
    response = client.get(
        "/api/academy/courses",
        params={"member_id": str(uuid.uuid4()), "sort": "recommended"},
    )
    assert response.status_code == 404


def test_pagination_slices_the_same_order(client, session, org_id):
    """分页只切窗口，不改顺序；两页拼起来等于完整序列。"""
    member = make_member(session, org_id, name="虚构会员翻页", personalization=True)
    for index in range(4):
        make_course(
            session, org_id,
            title="课程 %d" % index,
            category="growth",
            weight=10 - index,
            start=TODAY + timedelta(days=index + 1),
        )
    session.commit()

    full = client.get("/api/academy/courses", params={"member_id": str(member.id), "page_size": 4}).json()
    first = client.get("/api/academy/courses", params={"member_id": str(member.id), "page": 1, "page_size": 2}).json()
    second = client.get("/api/academy/courses", params={"member_id": str(member.id), "page": 2, "page_size": 2}).json()
    merged = [item["course_id"] for item in first["items"]] + [item["course_id"] for item in second["items"]]
    assert merged == [item["course_id"] for item in full["items"]]


def test_healthz(client):
    """存活探针不查库，直接 200。"""
    assert client.get("/healthz").json() == {"status": "ok"}


def test_completed_course_is_last_through_api(client, session, org_id):
    """AC2 走接口也成立：已完成课程出现在 items 最后。"""
    member = make_member(session, org_id, name="虚构会员接口完成", personalization=True)
    target = make_course(session, org_id, title="课程已学", category="growth", weight=99, start=TODAY + timedelta(days=4))
    other = make_course(session, org_id, title="课程未学", category="growth", weight=1, start=TODAY + timedelta(days=90))
    complete(session, org_id, member, target)
    session.commit()

    body = client.get("/api/academy/courses", params={"member_id": str(member.id)}).json()
    assert body["items"][-1]["course_id"] == str(target.id)
    assert body["items"][0]["course_id"] == str(other.id)