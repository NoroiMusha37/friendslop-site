"""Octo client: sends Instagram reels to be parsed into recipes and asks for a job's state. Every failure says what
went wrong. The contract lives in Octo's `docs/recipe-api.md`."""

import logging
from uuid import UUID

import requests
from django.conf import settings
from pydantic import BaseModel
from rest_framework import serializers
from rest_framework.exceptions import APIException

from recipes.schemas import OctoAccepted, OctoResult

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 10
UNAVAILABLE = "Octo is unavailable right now. Try again later."


class OctoError(APIException):
    status_code = 503


def _request[T: BaseModel](schema: type[T], method: str, path: str, json: dict | None = None) -> T | None:
    """The parsed reply, or None if Octo has no such job. Logs never include the headers: they hold the key."""
    try:
        response = requests.request(
            method,
            f"{settings.OCTO_BASE_URL.rstrip('/')}/api/recipes/{path}",
            json=json,
            headers={"X-API-Key": settings.OCTO_API_KEY},
            timeout=TIMEOUT_SECONDS,
        )
    except requests.Timeout as e:
        logger.warning("Octo timed out (%s)", type(e).__name__)
        raise OctoError("Octo took too long to answer. Try again.") from e
    except requests.RequestException as e:
        logger.warning("Octo unreachable (%s)", type(e).__name__)
        raise OctoError(UNAVAILABLE) from e

    if response.status_code == 404:
        return None
    if response.status_code == 422:
        raise _url_error(response)
    if response.status_code == 401:
        logger.error("Octo rejected the API key")
        raise OctoError("Octo rejected the API key. Check OCTO_API_KEY.")
    if response.status_code not in (200, 202):
        logger.warning("Octo unavailable: HTTP %s", response.status_code)
        raise OctoError(UNAVAILABLE)

    try:
        return schema.model_validate(response.json())
    except ValueError as e:  # not JSON, or not the expected shape
        logger.warning("Octo sent an unexpected reply (%s)", type(e).__name__)
        raise OctoError(UNAVAILABLE) from e


def _url_error(response) -> Exception:
    """Octo refuses urls it can't parse (FastAPI's 422). Anything else it refuses is our own setup, not the admin's
    input."""
    try:
        details = response.json()["detail"]
        messages = [d["msg"].removeprefix("Value error, ") for d in details if d["loc"][-1] == "url"]
    except (ValueError, KeyError, TypeError, IndexError):
        messages = []
    if messages:
        return serializers.ValidationError({"url": messages})
    logger.error("Octo refused the request: %s", response.text[:500])
    return OctoError("Octo refused the request. Check the OCTO_* settings.")


def submit(url: str) -> UUID:
    """Queues a parse; Octo POSTs the result to OCTO_CALLBACK_URL when it ends."""
    accepted = _request(
        OctoAccepted,
        "POST",
        "parse",
        {"url": url, "callback_url": settings.OCTO_CALLBACK_URL},
    )
    if accepted is None:  # 404 on the parse route itself: OCTO_BASE_URL points elsewhere
        logger.error("Octo parse route not found: check OCTO_BASE_URL")
        raise OctoError(UNAVAILABLE)
    return accepted.job_id


def get_job(job_id: UUID) -> OctoResult | None:
    return _request(OctoResult, "GET", f"parse/{job_id}")
