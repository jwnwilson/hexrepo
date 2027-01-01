import threading

from sandbox_manager.domain.interfaces import Cluster
from sandbox_manager.domain.models import Refused, Sandbox, Settings
from sandbox_manager.domain.rules import as_saved, from_saved, limits_of, names_of


class Manager:
    """It doesn't know who uses a sandbox. Pi Roam does, and asks only when it may."""

    def __init__(self, cluster: Cluster) -> None:
        self._cluster = cluster
        self._one_at_a_time = threading.Lock()

    def look(self) -> tuple[Settings, list[Sandbox]]:
        settings = self._settings()
        # What it would get, not what was saved: before that is applied, a restart
        # changes nothing
        _, *limits = self._cluster.read_size()
        sandboxes = [self._sandbox(name, limits) for name in names_of(settings)]
        return settings, sandboxes

    def configure(self, settings: Settings) -> None:
        """A sandbox that runs keeps its size until it restarts."""
        with self._one_at_a_time:
            # First, so that `apply` finishes it if this stops halfway
            self._cluster.save_settings(as_saved(settings))
            self._apply(settings)

    def apply(self) -> None:
        """Does what the saved settings say, if that isn't done yet."""
        with self._one_at_a_time:
            self._apply(self._settings())

    def restart(self, name: str) -> None:
        if name not in names_of(self._settings()):
            raise Refused("There is no such sandbox.")
        self._cluster.delete_pod(name)

    def _apply(self, settings: Settings) -> None:
        wanted = (settings.number, *limits_of(settings))
        if self._cluster.read_size() != wanted:
            self._cluster.change_size(*wanted)

    def _settings(self) -> Settings:
        return from_saved(self._cluster.read_settings())

    def _sandbox(self, name: str, limits: list[str]) -> Sandbox:
        pod = self._cluster.read_pod(name)
        if pod is None:  # It is about to start, with the size that was asked for
            return Sandbox(name, False, True, None, None, None)
        return Sandbox(
            name,
            pod.is_ready,
            [pod.memory, pod.cpu] == limits,
            int(pod.memory.removesuffix("Gi")),
            pod.memory_used_mb,
            pod.docker_memory_used_mb,
        )
