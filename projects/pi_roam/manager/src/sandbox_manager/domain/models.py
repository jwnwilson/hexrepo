from dataclasses import dataclass


class Refused(Exception):
    """The request is wrong. Its text is for whoever asked."""


class Unavailable(Exception):
    """The cluster didn't do it. Its text is for whoever asked."""


@dataclass(frozen=True)
class Settings:
    """How many sandboxes there are, and what the agent's container in each may use."""

    number: int
    memory_gb: int
    cpus: int


@dataclass(frozen=True)
class Pod:
    """A sandbox as it runs now. Megabytes are None until the cluster has measured."""

    is_ready: bool
    memory: str
    cpu: str
    memory_used_mb: int | None = None
    docker_memory_used_mb: int | None = None


@dataclass(frozen=True)
class Sandbox:
    name: str
    is_ready: bool
    is_up_to_date: bool
    memory_gb: int | None  # None while it isn't there
    memory_used_mb: int | None
    docker_memory_used_mb: int | None
