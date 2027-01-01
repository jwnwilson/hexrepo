"""What may be asked for. The page checks too, but nothing that it sent is trusted."""

from collections.abc import Mapping

from sandbox_manager.domain.models import Refused, Settings, Unavailable

NUMBERS = range(1, 6)  # DNS and Auth0 have five addresses
MEMORY_GB = range(2, 9)
CPUS = range(1, 7)
LIMITS = {"number": NUMBERS, "memoryGb": MEMORY_GB, "cpus": CPUS}


def check_settings(asked: object) -> Settings:
    if not isinstance(asked, dict) or set(asked) != set(LIMITS):
        raise Refused(f"Give exactly these: {', '.join(LIMITS)}.")
    for name, limits in LIMITS.items():
        # Not isinstance, because True is an int as well
        if type(asked[name]) is not int or asked[name] not in limits:
            raise Refused(
                f"{name} must be a whole number from {limits[0]} to {limits[-1]}."
            )
    return Settings(asked["number"], asked["memoryGb"], asked["cpus"])


def as_saved(settings: Settings) -> dict[str, str]:
    return {name: str(value) for name, value in as_shown(settings).items()}


def as_shown(settings: Settings) -> dict[str, int]:
    return {
        "number": settings.number,
        "memoryGb": settings.memory_gb,
        "cpus": settings.cpus,
    }


def from_saved(values: Mapping[str, str]) -> Settings:
    """Never a default: a wrong number here would remove sandboxes."""
    try:
        return check_settings({name: int(value) for name, value in values.items()})
    except (ValueError, Refused):
        raise Unavailable("The saved settings of the sandboxes are wrong.") from None


def limits_of(settings: Settings) -> tuple[str, str]:
    """Memory and CPU, as Kubernetes writes them."""
    return f"{settings.memory_gb}Gi", str(settings.cpus)


def names_of(settings: Settings) -> list[str]:
    return [f"sandbox-{index}" for index in range(settings.number)]
