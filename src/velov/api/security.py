import os
import secrets

from fastapi import Header, HTTPException


def require_key(x_api_key: str | None = Header(default=None)) -> None:
    expected = os.environ["API_KEY"]
    if x_api_key is None or not secrets.compare_digest(
        x_api_key.encode("utf-8"), expected.encode("utf-8")
    ):
        raise HTTPException(status_code=401, detail="clé absente ou invalide")
