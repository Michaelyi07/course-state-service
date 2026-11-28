"""配置只从环境变量读取（订单统一技术约定）。"""

import os


def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is required (environment-only configuration)")
    return url
