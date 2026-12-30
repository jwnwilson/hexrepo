"""One way to call every service, with errors that never contain a secret."""

from typing import Any

import httpx


class ServiceError(Exception):
    """A service failed. Never contains a token or a response body."""


class NotFound(ServiceError):
    pass


class BadRequest(ServiceError):
    pass


class Refused(ServiceError):
    """Trying again won't help."""


class Busy(ServiceError):
    pass


class Full(ServiceError):
    pass


ERRORS: dict[int, type[ServiceError]] = {
    400: BadRequest,
    403: Refused,
    404: NotFound,
    405: Refused,
    409: Busy,
    422: Refused,
    429: Full,
}


def call(
    client: httpx.Client, service: str, method: str, path: str, **options: Any
) -> Any:
    try:
        response = client.request(method, path, **options)
    except httpx.HTTPError as error:
        raise ServiceError(
            f"{service} is unreachable: {type(error).__name__}"
        ) from None
    if not response.is_success:
        kind = ERRORS.get(response.status_code, ServiceError)
        raise kind(f"{service} answered {response.status_code}")
    try:
        return response.json()
    except ValueError:
        raise ServiceError(f"{service} sent an unexpected response") from None
