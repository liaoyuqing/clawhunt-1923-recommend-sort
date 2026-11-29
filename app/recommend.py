"""「为你推荐」的纯规则打分：不引入任何模型、不读取画像之外的信号。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

# --- 规则常量：集中一处，代码、测试与 README 手算共用同一组值 ---
DIMENSION_ORDER = ("industry", "track", "target_market", "interest_topic")
DIMENSION_LABELS = {
    "industry": "行业",
    "track": "赛道",
    "target_market": "目标市场",
    "interest_topic": "兴趣话题",
}
TAG_OVERLAP_POINTS = 10
TAG_OVERLAP_MAX_PER_DIMENSION = 3
NEW_CATEGORY_POINTS = 5
COMPLETED_PENALTY = -100
UPCOMING_WINDOW_POINTS = 8
DEFAULT_WINDOW_DAYS = 14


class PersonalizationDisabledError(RuntimeError):
    """会员不具备个性化条件却调用了打分函数——这是编排层的错误。"""


@dataclass(frozen=True, slots=True)
class TagRef:
    """一条已确认标签：维度 + 标签 id。"""

    dimension: str
    tag_id: str


@dataclass(frozen=True, slots=True)
class CourseInput:
    """课程的打分输入视图（与 ORM 解耦，纯函数可独立测试）。"""

    course_id: str
    category_code: str
    sort_weight: int
    start_date: date


@dataclass(frozen=True, slots=True)
class MemberContext:
    """会员的推荐上下文：隐私开关、认证态、已学课程与已学类别。"""

    member_id: str
    personalization_enabled: bool
    is_verified: bool
    completed_course_ids: frozenset[str] = field(default_factory=frozenset)
    learned_categories: frozenset[str] = field(default_factory=frozenset)

    @property
    def personalized(self) -> bool:
        """个性化是否可用：既要认证通过，又要会员没关开关。"""
        return bool(self.is_verified and self.personalization_enabled)


@dataclass(frozen=True, slots=True)
class RuleHit:
    """一条命中明细：规则名、分值增量、人能读的原因。"""

    rule: str
    delta: int
    detail: str


@dataclass(frozen=True, slots=True)
class ScoreResult:
    """打分结果：总分 + 命中明细，明细直接进日志。"""

    total: int
    hits: tuple[RuleHit, ...]

def tag_overlap_score(
    member_tags: list[TagRef],
    course_tags: list[TagRef],
) -> tuple[int, list[RuleHit]]:
    """标签重合：每个重合标签 +10，同一维度最多计 3 个。

    同一维度超过 3 个重合时按标签 id 升序取前 3，保证同一份数据每次算出同一个分；
    这里绝不能用 set 迭代顺序，否则不同进程的结果会漂。
    """
    member_by_dim: dict[str, set[str]] = {}
    for tag in member_tags:
        member_by_dim.setdefault(tag.dimension, set()).add(tag.tag_id)

    course_by_dim: dict[str, set[str]] = {}
    for tag in course_tags:
        course_by_dim.setdefault(tag.dimension, set()).add(tag.tag_id)

    total = 0
    hits: list[RuleHit] = []
    for dimension in DIMENSION_ORDER:
        shared = member_by_dim.get(dimension, set()) & course_by_dim.get(dimension, set())
        if not shared:
            continue
        # 确定性截断：先排序再取前 3，第 4 个及以后一律不计分。
        counted = sorted(shared)[:TAG_OVERLAP_MAX_PER_DIMENSION]
        dropped = len(shared) - len(counted)
        delta = TAG_OVERLAP_POINTS * len(counted)
        total += delta
        detail = "%s 重合 %d 个：%s" % (DIMENSION_LABELS[dimension], len(counted), ",".join(counted))
        if dropped > 0:
            detail += "（另有 %d 个超出单维度上限未计分）" % dropped
        hits.append(RuleHit(rule="tag_overlap", delta=delta, detail=detail))
    return total, hits


def new_category_score(
    course: CourseInput,
    member: MemberContext,
) -> tuple[int, list[RuleHit]]:
    """课程类别是会员尚未学过的类别 +5。"""
    if course.category_code in member.learned_categories:
        return 0, []
    return NEW_CATEGORY_POINTS, [
        RuleHit(
            rule="new_category",
            delta=NEW_CATEGORY_POINTS,
            detail="类别 %s 尚未学过" % course.category_code,
        )
    ]


def completed_penalty(
    course: CourseInput,
    member: MemberContext,
) -> tuple[int, list[RuleHit]]:
    """已完成同一课程 −100，用来把它压到列表最后。"""
    if course.course_id not in member.completed_course_ids:
        return 0, []
    return COMPLETED_PENALTY, [
        RuleHit(
            rule="completed_course",
            delta=COMPLETED_PENALTY,
            detail="会员已完成该课程 %s" % course.course_id,
        )
    ]


def upcoming_window_score(
    course: CourseInput,
    today: date,
    window_days: int = DEFAULT_WINDOW_DAYS,
) -> tuple[int, list[RuleHit]]:
    """最近课期在 14 天内开课 +8；已开课的不算，第 14 天仍算窗口内。"""
    days_until_start = (course.start_date - today).days
    if 0 <= days_until_start <= window_days:
        return UPCOMING_WINDOW_POINTS, [
            RuleHit(
                rule="upcoming_start",
                delta=UPCOMING_WINDOW_POINTS,
                detail="距开课 %d 天（窗口 %d 天）" % (days_until_start, window_days),
            )
        ]
    return 0, []


def sort_weight_score(course: CourseInput) -> tuple[int, list[RuleHit]]:
    """课程自身运营权重，原样进入总分。"""
    if course.sort_weight == 0:
        return 0, []
    return course.sort_weight, [
        RuleHit(
            rule="sort_weight",
            delta=course.sort_weight,
            detail="运营权重 %d" % course.sort_weight,
        )
    ]

def recommend_score(
    course: CourseInput,
    member: MemberContext,
    member_tags: list[TagRef],
    course_tags: list[TagRef],
    today: date,
    window_days: int = DEFAULT_WINDOW_DAYS,
) -> ScoreResult:
    """个性化召回的总分：五条规则相加，返回总分与命中明细。

    调用前必须确认 member.personalized 为真；退化路径不经过本函数，
    因此关闭个性化的会员根本不会走到标签匹配这一步。
    """
    if not member.personalized:
        raise PersonalizationDisabledError("关闭个性化或未认证的会员不得打分：" + member.member_id)

    hits: list[RuleHit] = []
    total = 0
    for value, part in (
        tag_overlap_score(member_tags, course_tags),
        new_category_score(course, member),
        completed_penalty(course, member),
        upcoming_window_score(course, today, window_days),
        sort_weight_score(course),
    ):
        total += value
        hits.extend(part)
    return ScoreResult(total=total, hits=tuple(hits))


@dataclass(frozen=True, slots=True)
class RankedCourse:
    """排序后的一行：课程 id、总分、命中明细与「已学完」标记。"""

    course_id: str
    total: int
    hits: tuple[RuleHit, ...]
    completed: bool = False


def degraded_sort(
    courses: list[CourseInput],
) -> list[RankedCourse]:
    """退化排序：只按 sort_weight 降序、开课时间升序，不碰任何画像数据。"""
    ordered = sorted(courses, key=lambda item: (-item.sort_weight, item.start_date, item.course_id))
    return [RankedCourse(course_id=item.course_id, total=item.sort_weight, hits=()) for item in ordered]


def personalized_sort(
    courses: list[CourseInput],
    member: MemberContext,
    tags_for_course,
    member_tags: list[TagRef],
    today: date,
    window_days: int = DEFAULT_WINDOW_DAYS,
) -> list[RankedCourse]:
    """个性化排序：已学完的课强制置底，其余按 (−总分, 课程 id) 稳定排序。

    为什么不是只靠 −100：sort_weight 由运营填写，可以到 100 以上，
    「−100 + 高分权重」照样能翻到前面，AC 要求的「已完成排最后」就不成立。
    所以排序键显式带上 completed 分区：先按是否已学完分组，组内再比总分。
    同组内的第二键用课程 id，保证两门同分时时序唯一，翻页不会重复或漏课。
    """
    ranked: list[RankedCourse] = []
    for course in courses:
        result = recommend_score(course, member, member_tags, tags_for_course(course.course_id), today, window_days)
        ranked.append(
            RankedCourse(
                course_id=course.course_id,
                total=result.total,
                hits=result.hits,
                completed=course.course_id in member.completed_course_ids,
            )
        )
    ranked.sort(key=lambda row: (row.completed, -row.total, row.course_id))
    return ranked