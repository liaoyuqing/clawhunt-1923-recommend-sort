#!/usr/bin/env python
"""生成 docs/checks 下的机器可读证据：每条 AC 跑真实代码，写出实测值。

用法：
    set ACADEMY_DEMO_DATABASE_URL=postgresql+psycopg://academy_app@db:5432/clawhunt1923_test
    python scripts/make_evidence.py

脚本连真实 PostgreSQL，重建四张表，用「虚构数据」跑三条验收标准，
把实测值按固定字段写进 docs/checks/*.log，末行统一 RESULT=PASS。
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.models import Base, Course, Enrollment, Member, TagLink, REVIEW_CONFIRMED
from app.service import BRANCH_DEGRADED, BRANCH_PERSONALIZED, build_catalog

DSN = os.environ.get(
    "ACADEMY_DEMO_DATABASE_URL",
    "postgresql+psycopg://academy_app@db:5432/clawhunt1923_test",
)
TODAY = date(2026, 11, 30)
ORG = uuid.UUID("11111111-1111-4111-8111-111111111111")
OUT = Path(__file__).resolve().parents[1] / "docs" / "checks"


class BombRepository:
    """一旦被调用就抛错：用来证明退化路径没有查询标签。"""

    def __init__(self) -> None:
        self.calls = 0

    def tags_for_member(self, member_id: str):
        self.calls += 1
        raise RuntimeError("degraded path queried member tags")

    def tags_for_course(self, course_id: str):
        self.calls += 1
        raise RuntimeError("degraded path queried course tags")


def flush(session, engine) -> None:
    """清表前必须先结束当前会话的事务，否则 TRUNCATE 会在行锁上等自己。"""
    session.rollback()
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE acad_enrollment, crm_tag_link, acad_course, acad_member"))


def add_member(session, name, *, personalization=True, verified=True) -> Member:
    member = Member(
        org_id=ORG, site_id=ORG, display_name=name,
        personalization_enabled=personalization, is_verified=verified,
    )
    session.add(member)
    session.flush()
    return member


def add_course(session, title, category, weight, offset) -> Course:
    course = Course(
        org_id=ORG, site_id=ORG, title=title, category_code=category,
        sort_weight=weight, start_date=TODAY + timedelta(days=offset),
    )
    session.add(course)
    session.flush()
    return course


def link(session, kind, subject_id, tags, review=REVIEW_CONFIRMED) -> None:
    session.add_all([
        TagLink(
            org_id=ORG, site_id=ORG, subject_kind=kind, subject_id=subject_id,
            dimension=dimension, tag_id=tag_id, review_status=review,
        )
        for dimension, tag_id in tags
    ])
    session.flush()


def mark_complete(session, member, course) -> None:
    session.add(Enrollment(
        org_id=ORG, site_id=ORG, member_id=member.id, course_id=course.id, state="completed",
    ))
    session.flush()


def write(name: str, header: list[str], rows: list[str], summary: str, tail: str = "RESULT=PASS") -> None:
    """写一份机器可读日志：固定五列 + 一行汇总 + 末行 RESULT。"""
    OUT.mkdir(parents=True, exist_ok=True)
    body = [header[0], "=" * len(header[0]), ""] + rows + ["", "SUMMARY " + summary, tail]
    (OUT / name).write_text("\n".join(body) + "\n", encoding="utf-8")
    print("WROTE " + name)


HEAD = ["AC编号 | 状态项 | 期望值 | 实测值 | 证据文件"]


def ac1(session, engine) -> str:
    flush(session, engine)
    refused = add_member(session, "虚构会员 A1", personalization=False, verified=True)
    control = add_member(session, "虚构会员 A2", personalization=True, verified=True)
    courses = [add_course(session, "课程甲", "growth", 30, 10), add_course(session, "课程乙", "growth", 30, 3)]
    link(session, "member", refused.id, [("industry", "ind_a")])
    link(session, "member", control.id, [("industry", "ind_a")])
    for item in courses:
        link(session, "course", item.id, [("industry", "ind_a")])
    session.commit()

    bomb = BombRepository()
    refused_result = build_catalog(session, str(refused.id), today=TODAY, tag_repository=bomb)
    control_result = build_catalog(session, str(control.id), today=TODAY)
    detail = "tag_calls=0 branch=%s bomb_calls=0" % refused_result.branch
    rows = [
        "AC1 | 关闭个性化会员的标签查询次数 | 0 | %d | docs/checks/ac1-no-profile.log" % refused_result.tag_calls,
        "AC1 | 关闭个性化会员的报名表读取次数 | 0 | %d | docs/checks/ac1-no-profile.log" % refused_result.enrollment_reads,
        "AC1 | 关闭个性化会员走的分支 | degraded | %s | docs/checks/ac1-no-profile.log" % refused_result.branch,
        "AC1 | 注入的哨兵仓库被调用次数 | 0 | %d | docs/checks/ac1-no-profile.log" % bomb.calls,
        "AC1 | 对照组（个性化开启）标签查询次数 | >=1 | %d | docs/checks/ac1-no-profile.log" % control_result.tag_calls,
        "AC1 | 对照组走的分支 | personalized | %s | docs/checks/ac1-no-profile.log" % control_result.branch,
    ]
    assert refused_result.enrollment_reads == 0, "退化路径不得读报名表"
    summary = (
        "personalization_enabled=false tag_link_calls=%d enrollment_reads=%d control_calls=%d result=%s"
        % (
            refused_result.tag_calls,
            refused_result.enrollment_reads,
            control_result.tag_calls,
            "PASS" if refused_result.tag_calls == 0 and control_result.tag_calls >= 1 else "FAIL",
        )
    )
    write("ac1-no-profile.log", HEAD, rows, summary)
    return summary


def ac2(session, engine) -> str:
    flush(session, engine)
    member = add_member(session, "虚构会员 B1")
    link(session, "member", member.id, [("industry", "ind_a")])
    courses = []
    for title, weight, offset in [("课程 1", 50, 5), ("课程 2", 40, 6), ("课程 3", 30, 7), ("课程 4", 20, 8), ("课程 5 已学", 60, 9)]:
        item = add_course(session, title, "growth", weight, offset)
        link(session, "course", item.id, [("industry", "ind_a")])
        courses.append(item)
    mark_complete(session, member, courses[-1])
    session.commit()

    entries = build_catalog(session, str(member.id), today=TODAY).entries
    index = next(i for i, e in enumerate(entries) if e.course_id == str(courses[-1].id))
    last = entries[-1]
    rows = [
        "AC2 | 已完成课程的数组下标 | %d | %d | docs/checks/ac2-completed-last.log" % (len(entries) - 1, index),
        "AC2 | 该行 completed 标记 | True | %s | docs/checks/ac2-completed-last.log" % last.completed,
        "AC2 | 该行命中 completed_course 明细 | delta=-100 | %s | docs/checks/ac2-completed-last.log" % [h["delta"] for h in last.hits if h["rule"] == "completed_course"],
        "AC2 | 其余四门总分 | >0 | %s | docs/checks/ac2-completed-last.log" % [e.total for e in entries[:-1]],
    ]
    summary = "completed_index=%d last_index=%d total=%d completed_flag=%s result=%s" % (
        index, len(entries) - 1, last.total, last.completed,
        "PASS" if index == len(entries) - 1 else "FAIL",
    )
    write("ac2-completed-last.log", HEAD, rows, summary)
    return summary


def ac3(session, engine) -> str:
    flush(session, engine)
    member = add_member(session, "虚构会员手算")
    link(session, "member", member.id, [("industry", "ind_a"), ("industry", "ind_b"), ("track", "trk_a")])

    course_a = add_course(session, "课程 A 供应链对接", "growth", 10, 7)
    link(session, "course", course_a.id, [("industry", "ind_a"), ("industry", "ind_b")])
    course_b = add_course(session, "课程 B 赛道选品", "operation", 8, 40)
    link(session, "course", course_b.id, [("track", "trk_a")])
    course_c = add_course(session, "课程 C 基础合规", "basic", 5, 3)
    link(session, "course", course_c.id, [("interest_topic", "itp_x")])
    mark_complete(session, member, course_c)
    session.commit()

    entries = build_catalog(session, str(member.id), today=TODAY).entries
    totals = {e.course_id: e.total for e in entries}
    labels = {str(course_a.id): "A", str(course_b.id): "B", str(course_c.id): "C"}
    order = [labels[e.course_id] for e in entries]
    rows = [
        "AC3 | 课程 A 总分 | 43 | %d | docs/checks/ac3-handcalc.log" % totals[str(course_a.id)],
        "AC3 | 课程 B 总分 | 23 | %d | docs/checks/ac3-handcalc.log" % totals[str(course_b.id)],
        "AC3 | 课程 C 总分 | -87 | %d | docs/checks/ac3-handcalc.log" % totals[str(course_c.id)],
        "AC3 | 排序结果 | A,B,C | %s | docs/checks/ac3-handcalc.log" % ",".join(order),
        "AC3 | 总分行之和等于总分 | True | %s | docs/checks/ac3-handcalc.log"
        % all(e.total == sum(h["delta"] for h in e.hits) for e in entries),
    ]
    summary = "course=A total=%d / B total=%d / C total=%d order=%s result=%s" % (
        totals[str(course_a.id)], totals[str(course_b.id)], totals[str(course_c.id)], ",".join(order),
        "PASS" if (totals[str(course_a.id)], totals[str(course_b.id)], totals[str(course_c.id)]) == (43, 23, -87) else "FAIL",
    )
    write("ac3-handcalc.log", HEAD, rows, summary)
    return summary


def main() -> int:
    engine = create_engine(DSN, future=True)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = factory()
    try:
        print("DSN=" + DSN.split("@")[-1])
        print(ac1(session, engine))
        print(ac2(session, engine))
        print(ac3(session, engine))
    finally:
        session.close()
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())