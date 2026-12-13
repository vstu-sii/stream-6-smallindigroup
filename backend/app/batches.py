import hashlib
import os
import secrets
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Path, Request, Response

from .reviews_csv import MAX_BYTES, CSVError, parse_reviews

router = APIRouter(prefix="/api/v1/batches", tags=["batches"])
BatchID = Annotated[int, Path(ge=1, le=2**63 - 1)]
COOKIE = "seller_session"


async def file_bytes(request: Request):
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > MAX_BYTES:
            raise HTTPException(413, "CSV должен занимать не больше 1 МиБ.")
        content.extend(chunk)
    return bytes(content)


def parse_upload(content):
    try:
        return parse_reviews(content)
    except CSVError as exc:
        raise HTTPException(422, str(exc)) from exc


def owner(request, response=None):
    session = request.cookies.get(COOKIE)
    if not session or len(session) != 43:
        if response is None:
            raise HTTPException(401, "Откройте страницу загрузки в том же браузере.")
        session = secrets.token_urlsafe(32)
        response.set_cookie(
            COOKIE,
            session,
            httponly=True,
            samesite="strict",
            secure=os.getenv("SESSION_COOKIE_SECURE") == "1",
            max_age=7 * 86400,
        )
    return hashlib.sha256(session.encode()).hexdigest()


def storage(method, path, session, data=None):
    try:
        result = httpx.request(
            method,
            os.environ["STORAGE_URL"].rstrip("/") + "/internal/batches" + path,
            headers={"X-Seller-Session": session},
            json=data,
            timeout=10,
        )
    except httpx.RequestError as exc:
        raise HTTPException(503, "Хранилище временно недоступно.") from exc
    if result.status_code in {404, 409}:
        raise HTTPException(result.status_code, result.json()["detail"])
    if not result.is_success:
        raise HTTPException(503, "Хранилище временно недоступно.")
    return result.json()


@router.post("/validate")
def validate(
    request: Request, response: Response, content: Annotated[bytes, Depends(file_bytes)]
):
    preview = parse_upload(content)
    owner(request, response)
    return preview.summary()


@router.post("", status_code=201)
def confirm(
    request: Request,
    content: Annotated[bytes, Depends(file_bytes)],
    x_confirmation_key: Annotated[UUID, Header()],
):
    preview = parse_upload(content)
    if not preview.reviews:
        raise HTTPException(422, "В файле нет корректных строк.")
    return storage(
        "POST",
        "",
        owner(request),
        {
            "reviews": preview.reviews,
            "confirmation_key": str(x_confirmation_key),
            "digest": hashlib.sha256(content).hexdigest(),
        },
    )


@router.get("/{batch_id}")
def get_batch(batch_id: BatchID, request: Request):
    return storage("GET", f"/{batch_id}", owner(request))


@router.post("/{batch_id}/start", status_code=202)
def start_batch(batch_id: BatchID, request: Request):
    return storage("POST", f"/{batch_id}/start", owner(request))


@router.get("/{batch_id}/report")
def get_report(batch_id: BatchID, request: Request):
    return storage("GET", f"/{batch_id}/report", owner(request))
