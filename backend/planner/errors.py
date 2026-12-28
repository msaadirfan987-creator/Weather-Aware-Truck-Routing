"""Errors that are safe to show to the driver. Internal details only go to the log."""

import logging

from rest_framework import status
from rest_framework.exceptions import APIException, Throttled, ValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

logger = logging.getLogger(__name__)


class UpstreamError(APIException):
    """A routing, geocoding or weather provider failed."""

    status_code = status.HTTP_502_BAD_GATEWAY
    default_detail = "A map or weather service did not answer. Please try again."


class RouteNotFound(APIException):
    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    default_detail = "No truck route was found between these places."


def _first_message(detail) -> str:
    """Flatten DRF's nested validation detail to one readable sentence."""
    if isinstance(detail, dict):
        field, value = next(iter(detail.items()))
        message = _first_message(value)
        if field == "non_field_errors" or isinstance(field, int):  # list fields use the item's index
            return message
        return f"{field.replace('_', ' ').capitalize()}: {message}"
    if isinstance(detail, list):
        return _first_message(next((item for item in detail if item), "Invalid value."))
    return str(detail)


def exception_handler(exc, context):
    """Give every API error the same shape: {"error": "<sentence>"}."""
    response = drf_exception_handler(exc, context)
    if response is None:
        logger.exception("Unhandled error in %s", context["view"].__class__.__name__)
        return Response({"error": "Something went wrong on our side."}, status=500)
    if isinstance(exc, Throttled):
        message = f"Too many requests. Please wait {int(exc.wait or 60)} seconds."
    elif isinstance(exc, ValidationError):
        message = _first_message(exc.detail)
    else:
        message = str(getattr(exc, "detail", "Request failed."))
    response.data = {"error": message}
    return response
