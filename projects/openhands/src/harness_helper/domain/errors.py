"""What can go wrong. Never with a secret in the message."""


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


class NoSandbox(ServiceError):
    """Someone else took the last free one."""


class StateError(Exception):
    """The saved state can't be trusted, so nothing should start."""


class ViewGone(ServiceError):
    """The view was deleted, or the connection may not open it."""


class PageGone(ServiceError):
    """Someone deleted or archived the task."""
