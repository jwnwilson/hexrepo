from collections.abc import Mapping
from typing import Protocol

from sandbox_manager.domain.models import Pod


class Cluster(Protocol):
    """Every method raises Unavailable if the cluster refuses or doesn't answer."""

    def read_settings(self) -> Mapping[str, str]: ...

    def save_settings(self, values: Mapping[str, str]) -> None: ...

    def read_size(self) -> tuple[int, str, str]:
        """The number of sandboxes, and the memory and CPU limits of each."""
        ...

    def change_size(self, number: int, memory: str, cpu: str) -> None: ...

    def read_pod(self, name: str) -> Pod | None: ...

    def delete_pod(self, name: str) -> None: ...
