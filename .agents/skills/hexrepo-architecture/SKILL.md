---
name: hexrepo-architecture
description: Use when adding, moving or reviewing code in hexrepo, deciding between libs and a project, adding an endpoint, model, migration, task or adaptor, creating a project or library from a template, using the hextech CLI, or working out which CI jobs a change runs or why one was skipped.
---

# Hexrepo architecture

Python monorepo with hexagonal architecture. Domain logic knows interfaces, never databases, clouds or frameworks. **This holds for all new Python code**, not only for APIs: also a background job, a command or a small service.

`aipet_be`, `monitor` and the shared AWS network are retired: read "Retired" in [AGENTS.md](../../../AGENTS.md) before touching their code or any Terraform.

## Where code goes

| You are adding | Put it in |
|---|---|
| Logic for one app | `projects/<app>` |
| Adaptor or helper that two apps use now | `libs/<name>/hexrepo_<name>`. Used by one app: keep it in the project |
| Shared Terraform | `infra/tf/aws/modules`. One app's: `projects/<app>/infra/tf/aws/{shared,environment}` |
| Shared Dockerfile | `infra/docker` |
| Repo-wide command | `tools/hextech` (CLI), with a target in the root `Makefile` |
| CI selection logic | `tools/ci/changed_targets.py` |

Check the libraries before writing a helper:

| Library | Has |
|---|---|
| `api` | `CrudRouter`, `AsyncCrudRouter`, Lambda wrapper |
| `db` | `Repository` and `UOW` interfaces; SQL, Mongo, Dynamo and stub versions; Alembic helpers |
| `cloud` | AWS storage, secrets, Cognito auth, compute |
| `task` | Task queue: SQS, Celery |
| `log` | Logger and FastAPI log middleware |
| `cache`, `search` | Redis, Elasticsearch. No tests, not in CI |

Libraries never import from `projects/`. They depend on each other as `api -> db -> cloud`, `api -> log`, `task -> db`: don't create a cycle.

## Inside a project

**FastAPI** (`fastapi_admin` is the model; `monitor` is a small Lambda version). Under `src/app`:

| Layer | Holds | May import |
|---|---|---|
| `domain/` | Pydantic DTOs and business logic | `adaptor/db/interface.py`, `hexrepo_*` interfaces and exceptions |
| `adaptor/` | SQL tables, repositories, `uow.py`, storage | `domain` DTOs, `hexrepo_*` |
| `interactor/` | API routes, CLI, Celery, Lambda, Temporal | Everything. Wires adaptors in `dependencies.py` |

**Django Ninja** (`aipet_be`, `job_finder_9000`). Under `src/apps/<app>`: `controllers/` (HTTP only) -> `services/` -> `domain/`, with `models/` and `migrations/`. External clients go in `src/adaptor/`. Register controllers in `src/main/api.py`.

Others: `aipet_fe` is React, Vite and Babylon.js. `aipet` is a newer, separate game: a pnpm workspace with a Colyseus server on K3s and a Babylon.js client, and its own workflow. `llm_training_service` trains and serves models: FastAPI, Temporal and a React UI, with `domain`, `adapters` and `interactors` directly under `src`, and two workflows of its own. `openhands`, `pi_roam` and `raspberry_kube` have their own skills. The Python that runs around their agents is in `openhands/src/harness_helper`, in the layers below. `job_finder_9000` isn't deployed or in CI, and its tests fail.

**Anything else in Python**, such as a job, command or service without a database (`openhands/src/harness_helper` is the model). Three folders in the package, and no loose modules beside them:

| Layer | Holds | May import |
|---|---|---|
| `domain/` | Dataclasses, rules, errors, and the interfaces they need, as a `Protocol` in `interfaces.py` | The standard library, without files, network or environment variables |
| `adaptor/` | One module for each thing outside: an API, files, a queue | `domain`, client libraries |
| `interactor/` | What gets started: a command, a loop, an API. Reads the settings, and gives the adaptors to the rules | Everything |

Before you write code, decide which layer each part belongs in:

- Does it decide something? `domain`. It gets the time, settings and clients as arguments.
- Does it know a URL, a status code, a file's path or a JSON field? `adaptor`. It turns them into `domain` types and errors.
- Does it read the environment or create a client? `interactor`.
- Don't put a rule in an adaptor or interactor because it's only one `if`. Test rules with stand-ins for the interfaces, without HTTP.

Older code that isn't in layers, such as `openhands/src/harness`, can stay. Don't add rules to it, and don't move it in a pull request about something else.

A new package gets a test for this: copy `projects/openhands/tests/test_helper_layers.py`. If that fails, move the code, not the test.

### Add a CRUD resource to a FastAPI project

Copy how `company` does it, in this order:

1. DTOs in `domain/`
2. Table and `SQLRepository` in `adaptor/db/sql/models/`
3. Property on `SqlUOW` in `adaptor/db/sql/uow.py`, imported between `make_versioned` and `configure_mappers`, and on the interface in `adaptor/db/interface.py`
4. Migration in `adaptor/db/sql/alembic/versions/`, numbered after the last one. `env $(cat env/local.env | xargs) uv run alembic revision --autogenerate -m "..."` (in bash, with the database running and migrated) names the file by date, so rename it
5. `CrudRouter` in `interactor/api/fastapi/api_versions/api_v1/routes/`, included in `api_v1/api.py`
6. One entry in `API_ENDPOINT_TEST_DATA` (`test_crud_endpoints.py`) and a factory in `factory.py`. That tests all the CRUD routes, so don't write them out again

`CrudRouter` lists return **every row** unless the caller sends `page_size`.

## Change a library

- Raise `version` in its `pyproject.toml`, or CI's `check_version_bump` fails. Then run `uv lock` in the library.
- Projects use it as an editable path, so the change reaches all of them at once. Run the tests of each project that uses it.
- To use a library in another project: `uv add --editable ../../libs/<name>`, from the project.

## Create a project or library

Templates use Copier. Libraries: `templates/library`. Projects: two GitHub repos, also submodules in `templates/`, so change a project template there, not here.

`make create_library` and `make create_project` ask questions. Without a terminal:

```bash
uvx copier copy --defaults -d project_name=billing -d description=Billing -d full_name="$(git config user.name)" \
  https://github.com/jwnwilson/fastapi_project_template.git projects/billing   # or ninja_project_template
```

Answer **no** to setting up infrastructure: it runs `terraform apply`. The templates' Terraform needs the shared AWS network, which is retired, so deploy to the home cluster instead.

A new backend project also needs:
- `PROJECTS` in `tools/ci/changed_targets.py`, and the count in `test_changed_targets.py`
- both `paths` lists in `.github/workflows/be_projects.yaml`
- its name in the `paths` of `.gitleaks.toml`, for the development signing secrets in `docker.env` and `local.env`
- `JWT_SECRET` and `SESSION_SECRET` removed from `env/default.env` and `env/dev.env`. The template puts them there, and deployed apps must never use them
- the leftover `copier.yml` deleted
- a committed `uv.lock`
- `terraform validate` passing in both Terraform folders. Compare with `fastapi_admin`: the template refers to modules it doesn't declare

## hextech CLI

`make hextech` installs it; `hextech --help` lists every command. It finds the root by `.hexroot`. Most root `make` targets call it.

- Need no terminal: `make test_tools`, `hextech --help`
- `make check_library_bump` only works in CI. In a full clone it always says the version is valid, so check the diff yourself
- Ask questions: `create_project`, `create_library`, `add_library`, `bump_library_version`
- **Change AWS, so only the owner runs them:** `setup`, `infra_apply_project`, `deploy_projects`, `start_infra`, `stop_infra`
- **No longer work on AWS**, because what they used is retired and its Terraform is locked: `shared_infra_*`, `env_infra_*`, `deploy_libs`, `bastion`, `start_bastion`, `stop_bastion`. `migrate_db`, `create_user` and `create_permissions` only work with `ENV=local`
- Avoid the root `make lint` and `test_projects`: they cover every project, and the second deletes Docker containers. Run the ones you changed

## Test locally

**`make test`, `db`, `run` and `down` in `aipet_be`, `fastapi_admin`, `job_finder_9000` and `libs/task` stop and delete every Docker container on the computer.** Start only what you need, under a name of your own:

```bash
cd projects/fastapi_admin
docker compose -p mytask up -d db      # aipet_be also needs redis
docker compose -p mytask exec -T db timeout 60 sh -c 'until pg_isready -q -h 127.0.0.1; do sleep 1; done'
uv sync --all-extras --all-groups
uv run pytest                          # aipet_be: IS_TESTING=true uv run pytest
make lint                              # fixes files as well as checking them
docker compose -p mytask down -v       # deletes only what -p mytask created
```

The Compose files fix port 5432 and the container names. If they are taken, `code-workflow` says what to do.

`libs/db`, `task` and `cloud` need LocalStack. For `cloud`, copy the LocalStack steps in `libs.yaml`: without `AWS_ENDPOINT_URL`, its test uses the real bucket that holds Terraform state.

## What CI runs

Each workflow has a `paths` filter, then `changed_targets.py` picks the projects, libraries and Terraform folders, following library dependencies. See what your commits will run:

```bash
python3 tools/ci/changed_targets.py origin/main HEAD
```

| Change | Runs on the pull request |
|---|---|
| `projects/<backend>` | That project's lint and tests |
| `libs/<name>` | That library, the libraries and projects that use it, and the version check |
| `infra/docker/<file>` | Projects whose Compose file uses it |
| `*.tf` | `terraform validate` on that folder, or all of them for a shared module |
| `projects/aipet_fe` | Build only. It has no tests |
| `projects/aipet` | Server and client tests and builds |
| `projects/llm_training_service` | Unit and integration tests, or only the UI's tests for a change in `ui`. A deploy of the service trains models on rented GPUs |
| `tools/hextech`, `templates` | The CLI and template tests |
| `tools/ci`, `.github/actions`, `tools/bash_scripts` | Everything that depends on them. Keep these in their own pull request, except when adding a project |
| Docs and skills | Only what runs on every pull request: the secret scan, and the check of its description |

- Keep a pull request to one project or library where you can. It runs less and is easier to review.
- CI only tests the backend projects and libraries. It doesn't deploy them, publish libraries or apply the shared Terraform in `infra/tf`: `aipet_be`, `monitor` and that network are retired, and `fastapi_admin` isn't deployed.
- Jobs that need secrets use the `production` environment. GitHub only lets `main` use it, which keeps the secrets from every other branch: never loosen that. Limit those jobs to `main` too, or they fail on a pull request.
- **A merge to `main` deploys at once, with no approval**, and `llm_training_service` rents GPUs each time. Steps the owner must do before a deploy go before the merge: say so at the top of the pull request.
