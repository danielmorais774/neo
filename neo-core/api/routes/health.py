"""Health check routes."""

import os

from fastapi import APIRouter

from shared.config import get_settings

router = APIRouter(tags=["health"])


@router.get("/health")
async def health_check() -> dict[str, str]:
    """Health check endpoint."""
    status = {"status": "healthy", "service": "neo-core", "environment": get_settings().neo_environment}
    if revision := os.environ.get("NEO_CORE_REVISION"):
        status["revision"] = revision
    return status


@router.get("/")
async def root() -> dict[str, str]:
    """Root endpoint."""
    return {
        "service": "Neo Core API",
        "version": "2.0.0",
        "description": "Modular AI Agent orchestration engineeyuuuuuyyyyyyyyeiiiiiiiiiiieee",
    }
