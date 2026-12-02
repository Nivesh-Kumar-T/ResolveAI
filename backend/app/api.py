from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/api/v1", tags=["api"])


class ApiStatus(BaseModel):
    service: Literal["resolveai-api"] = "resolveai-api"
    api_version: Literal["v1"] = "v1"


@router.get("/status", response_model=ApiStatus)
def api_status() -> ApiStatus:
    return ApiStatus()
