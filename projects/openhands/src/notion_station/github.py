"""Finds the pull request for a task, instead of trusting what the agent says."""

from functools import cached_property
from itertools import count
from pathlib import Path
from typing import Any

import httpx

from notion_station.calls import ServiceError, call

PAGE_SIZE = 100  # GitHub's maximum


class PullRequests:
    def __init__(self, client: httpx.Client, name: str, token_path: Path) -> None:
        self._client = client
        self._name = name
        self._token_path = token_path

    def _get(self, path: str, **params: str) -> Any:
        try:
            token = self._token_path.read_text().strip()
        except OSError as error:
            raise ServiceError(
                f"Cannot read the GitHub token: {type(error).__name__}"
            ) from None
        headers = {"Authorization": f"Bearer {token}"}
        return call(self._client, "GitHub", "GET", path, headers=headers, params=params)

    @cached_property
    def _full_name(self) -> str:
        for page in count(1):
            found = self._get(
                "/installation/repositories", per_page=str(PAGE_SIZE), page=str(page)
            )["repositories"]
            for repository in found:
                full_name = str(repository["full_name"])
                if full_name.split("/")[1] == self._name:
                    return full_name
            if len(found) < PAGE_SIZE:
                break
        raise ServiceError(f"The GitHub App cannot reach {self._name}")

    def repository(self) -> str:
        return self._full_name

    def find(self, branch: str) -> str | None:
        # Naming the owner leaves out forks, where anyone can use the same branch
        owner = self._full_name.split("/")[0]
        path = f"/repos/{self._full_name}/pulls"
        pulls = self._get(path, head=f"{owner}:{branch}", state="open")
        return str(pulls[0]["html_url"]) if pulls else None
