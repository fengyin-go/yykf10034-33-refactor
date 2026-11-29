"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import handover, resource

# handover 为固定前缀 /api/_handover，必须先于含 /api/{module} 的
# 通用资源路由注册，避免动态路径抢先匹配。
ROUTERS = [handover, resource]
