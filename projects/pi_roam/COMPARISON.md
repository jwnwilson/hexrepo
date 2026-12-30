# Pi Roam and OpenHands compared

Not started.

**Rules:** the same three tasks on `hexrepo`, with the same words, Claude model and starting commit. Run one at a time, because both share one computer. Swap which goes first. Start branch names with `roam/` or `openhands/`, because both open pull requests as the same GitHub App.

| | Task | Goes first |
|---|---|---|
| 1 | Small: fix a documentation mistake | OpenHands |
| 2 | Medium: add a small feature with tests to a library in `libs` | Pi Roam |
| 3 | With Docker: fix a bug that needs a database to reproduce | OpenHands |

Don't use `aipet_be`, `fastapi_admin` or `job_finder_9000` for task 3. Some of their `make` commands remove every container.

Judge each pull request before you look at its time or cost.

| Record for each task | OpenHands 1 | Pi Roam 1 | OpenHands 2 | Pi Roam 2 | OpenHands 3 | Pi Roam 3 |
|---|---|---|---|---|---|---|
| Finished? | | | | | | |
| Would you merge it? | | | | | | |
| Times you had to step in | | | | | | |
| Minutes to the pull request | | | | | | |
| Tokens used, where shown | | | | | | |
| Cost (Pi Roam), or share of the Pro limit (OpenHands) | | | | | | |
| Peak memory, from `kubectl top pod --containers` | | | | | | |

| Record once | OpenHands | Pi Roam |
|---|---|---|
| Using it from your phone, 1 to 5 | | |
| Following and correcting the work, 1 to 5 | | |
| Memory when idle | | |
| What was lost when its pod was deleted mid-task | | |

**Decision:** keep OpenHands, switch, or keep both?
