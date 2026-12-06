from __future__ import annotations

import os
from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse

from common.db import check_db_readiness
from common.redis_client import check_redis_readiness
from guard.metrics import render_prometheus_metrics

router = APIRouter()


@router.get("/health")
async def health_check():
    return {"status": "ok"}


@router.get("/healthz")
async def liveness_check():
    return {"status": "alive"}


@router.get("/readyz")
async def readiness_check():
    db_status = await check_db_readiness("guard.db")
    redis_status = await check_redis_readiness()
    firebase_configured = bool(
        os.getenv("FIREBASE_PROJECT_ID") or os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    )
    ready = bool(db_status.get("ok")) and bool(redis_status.get("ok"))
    payload = {
        "status": "ready" if ready else "degraded",
        "checks": {
            "database": db_status,
            "redis": redis_status,
            "firebase": {"configured": firebase_configured},
        },
    }
    return JSONResponse(content=payload, status_code=200 if ready else 503)


@router.get("/metrics")
async def prometheus_metrics():
    data, content_type = render_prometheus_metrics()
    return Response(content=data, media_type=content_type)

