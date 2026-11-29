"""运行期配置：只从环境变量读取，不落盘、不进代码。"""

from __future__ import annotations

import os
from dataclasses import dataclass

DEFAULT_DATABASE_URL = "postgresql+psycopg://academy_app@db:5432/clawhunt1923"


@dataclass(frozen=True)
class Settings:
    """服务配置。端口、库名、窗口天数全部来自环境变量。"""

    database_url: str
    recommend_window_days: int
    page_size_default: int
    page_size_max: int


def load_settings(env: dict[str, str] | None = None) -> Settings:
    """从环境变量装载配置；缺省值只用于本地演示，生产必须显式注入。"""
    source = os.environ if env is None else env
    return Settings(
        database_url=source.get("ACADEMY_DATABASE_URL", DEFAULT_DATABASE_URL),
        recommend_window_days=int(source.get("ACADEMY_RECOMMEND_WINDOW_DAYS", "14")),
        page_size_default=int(source.get("ACADEMY_PAGE_SIZE", "20")),
        page_size_max=int(source.get("ACADEMY_PAGE_SIZE_MAX", "100")),
    )