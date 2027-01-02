"""Which project a task belongs to, for a tool that groups its sessions by project."""

from collections.abc import Iterable, Mapping

MAX_PROJECT = 100  # As long as an option in Notion can be


def default_for(repository: str) -> str:
    """Until the owner chooses another on the task board."""
    name = repository.rsplit("/", 1)[-1]
    return name[:1].upper() + name[1:]


def tidy(name: str) -> str:
    return " ".join(name.split())


def _key(name: str) -> str:
    """Capitals don't matter, as when Pi Roam looks for the project."""
    return name.casefold()


class Projects:
    """The projects of some tasks, with one spelling for each."""

    def __init__(self, names: Iterable[str], default: str) -> None:
        self.default = default
        # The first one wins, so the default's spelling does
        spellings: Mapping[str, str] = {
            _key(name): name for name in (*reversed([*filter(None, names)]), default)
        }
        self._spellings = spellings

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(self._spellings[key] for key in sorted(self._spellings))

    def of(self, name: str) -> str:
        """The default for a task without one."""
        return self._spellings[_key(name or self.default)]
