"""刻意做坏的孪生实现：只给反向对照用例用，不进生产路径。

这两个类复刻了两种常见的错误写法，用来证明 test_reverse_control.py 里的断言
确实会变红。它们不被 app 中任何模块引用，也不出现在接口路径上。
"""

from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy.orm import Session

from app.models import Member
from app.recommend import degraded_sort, personalized_sort
from app.repository import SqlCourseRepository, SqlTagRepository
from app.service import (
    BRANCH_DEGRADED,
    BRANCH_PERSONALIZED,
    CatalogEntry,
    CatalogResult,
    load_member_context,
)


class LoopholeService:
    """错误写法一：在分支判断之前就把会员标签查出来。

    等价于「先 member.tags = load_tags() 再进打分函数」。会员明明关了个性化，
    标签也已经查过一次库，AC1 要求的 0 次调用当场不成立。
    """

    def __init__(self, session: Session) -> None:
        self._session = session

    def build(self, member_id: str, *, today: date) -> CatalogResult:
        context = load_member_context(self._session, member_id)
        tag_repo = SqlTagRepository(self._session)
        # 漏洞就在这一行：标签在判断分支之前就被无条件取出。
        member_tags = tag_repo.tags_for_member(member_id)
        member = self._session.get(Member, uuid.UUID(str(member_id)))
        courses = SqlCourseRepository(self._session).list_courses(str(member.org_id))

        if not context.personalized:
            ranked = degraded_sort(courses)
            return CatalogResult(
                entries=[CatalogEntry(course_id=row.course_id, total=row.total) for row in ranked],
                branch=BRANCH_DEGRADED,
                member_tag_calls=1,
            )

        ranked = personalized_sort(courses, context, tag_repo.tags_for_course, member_tags, today)
        return CatalogResult(
            entries=[CatalogEntry(course_id=row.course_id, total=row.total) for row in ranked],
            branch=BRANCH_PERSONALIZED,
            member_tag_calls=1,
            course_tag_calls=len(courses),
        )


class ScoreOnlyRanker:
    """错误写法二：只按总分排序，不给已完成单独分区。

    运营权重可以填到 100 以上，「−100 + 高分」仍是正数，已学完的课会重新翻到
    前面，AC2 要求的「已完成排最后」当场不成立。
    """

    def rank(self, rows: list[tuple[str, int]]) -> list[str]:
        """rows 为 (课程 id, 总分)；只按总分降序，完全忽略「已完成」这一层。"""
        return [course_id for course_id, _total in sorted(rows, key=lambda row: (-row[1], row[0]))]