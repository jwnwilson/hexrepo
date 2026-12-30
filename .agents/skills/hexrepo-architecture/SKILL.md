---
name: hexrepo-architecture
description: Use when adding, moving or reviewing code in hexrepo, deciding between libs and a project, adding an endpoint, model, migration, task or adaptor, creating a project or library from a template, using the hextech CLI, or working out which CI jobs a change runs or why one was skipped.
---

# Hexrepo architecture

Python monorepo with hexagonal architecture. Domain logic knows interfaces, never databases, clouds or frameworks.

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

Others: `aipet_fe` is React, Vite and Babylon.js. `aipet` is a newer, separate game: a pnpm workspace with a Colyseus server on K3s and a Babylon.js client, and its own workflow. `llm_training_service` trains and serves models: FastAPI, Temporal and a React UI, with `domain`, `adapters` and `interactors` directly under `src`, and two workflows of its own. `openhands`, `pi_roam` and `raspberry_kube` have their own skills. `job_finder_9000` isn't deployed or in CI, and its tests fail.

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

Answer **no** to setting up infrastructure: it runs `terraform apply`.

A new backend project also needs:
- `PROJECTS` in `tools/ci/changed_targets.py`, and the count in `test_changed_targets.py`
- `DEPLOYED_PROJECTS` in the same file, only if CI should deploy it. `monitor` and `fastapi_admin` are left out because the owner disabled them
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
- **Change AWS, so only the owner runs them:** `setup`, `*_apply`, `deploy_*`, `migrate_db`, `create_user`, `create_permissions`, `start_infra`, `stop_infra`, `start_bastion`, `stop_bastion`, `destroy_infra`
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
| Docs and skills | Secret scan only |

- Keep a pull request to one project or library where you can. It runs less and is easier to review.
- To deploy without a code change, for example after changing a GitHub secret, the owner starts "Backend Projects Test & Deploy" by hand on `main`. It covers every project in `DEPLOYED_PROJECTS`. Approve one run at a time: nothing stops two deploys overlapping.
- The bastion is kept off to save money. A deploy starts it for the database migration and always stops it afterwards. For other work, the owner runs `make start_bastion ENV=default`, then `make stop_bastion ENV=default`. Never use `stop_infra` for this: it stops every server, including the NAT that `aipet_be` needs.
- Jobs that need secrets use the `production` environment, which waits for the owner. Limit them to `main`, so a pull request never waits.
- **Never approve a waiting plan or deploy job.** An approval can create AWS resources that cost money.
