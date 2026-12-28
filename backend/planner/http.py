"""One HTTP helper for all upstream services: timeouts, one retry, no leaked details."""

import logging

import requests

from .errors import UpstreamError

logger = logging.getLogger(__name__)
HEADERS = {"User-Agent": "weather-aware-truck-routing/1.0", "Accept": "application/json"}


def request_json(method: str, url: str, *, service: str, timeout: float, retries: int = 1, **kwargs):
    """Return ``(status_code, json)``.

    4xx responses are returned so that callers can read the provider's error code.
    Network failures, 429 and 5xx raise UpstreamError.
    """
    for attempt in range(retries + 1):
        try:
            response = requests.request(
                method, url, headers=HEADERS, timeout=(5, timeout), allow_redirects=False, **kwargs
            )
            if response.status_code == 429:
                logger.warning("%s rate limited us", service)
                when = "tomorrow" if "daily" in response.text.lower() else "in a minute"
                raise UpstreamError(f"The {service} service has reached its request limit. Please try again {when}.")
            if response.status_code < 500:
                return response.status_code, response.json()
            logger.warning("%s returned %s (attempt %s)", service, response.status_code, attempt + 1)
        except (requests.RequestException, ValueError) as exc:
            logger.warning("%s failed (attempt %s): %s", service, attempt + 1, type(exc).__name__)
    raise UpstreamError(f"The {service} service did not answer. Please try again.")
