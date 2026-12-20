from typing import Any

from pydantic import BaseModel


class HealthOut(BaseModel):
    status: str
    app: str
    environment: str
    checks: dict[str, Any] = {}
