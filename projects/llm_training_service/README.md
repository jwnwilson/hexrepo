# LLM Training Service

LLM training and hosting service. Train lightweight models on a Raspberry Pi 5 k8s cluster or on 3rd party services like kaggle, runpod and vastai, manage them via a React web UI, and expose them for inference via a per-user API key.

The web UI (`ui/`) lets users log in with Auth0, upload training and eval datasets, trigger training runs on remote GPU backends (RunPod, Vast.ai, Kaggle, SSH), monitor pipeline progress, review eval metrics, and manage inference instances. New users require admin approval before accessing the app.

The first supported model type is an AI pet companion — takes a 3D scene + pet stats and returns a valid action + target object.

## Stack

- Python 3.12+, `uv`, FastAPI + uvicorn
- Inference: llama-cpp-python (GGUF, no GPU, ARM64) or OpenRouter
- Training: HuggingFace Transformers + Datasets + PyTorch (dev dep)
- Orchestration: Temporal
- Auth: Auth0 JWT
- Storage: AWS S3
- Compute backends: RunPod, Vast.ai, Kaggle, SSH
- Tests: pytest + httpx + pytest-asyncio

## Quick start

```bash
uv sync
make serve          # uvicorn on :8000 with hot-reload
make request        # POST a test /infer request
```

## Architecture

Three-layer hexagonal design:

| Layer | Path | Role |
|-------|------|------|
| Interactors | `src/interactors/` | Entry points — wire adapters + domain, no business logic |
| Domain | `src/domain/` | Pure business logic, no I/O |
| Adapters | `src/adapters/` | Concrete port implementations (DB, storage, compute, auth) |

### S3 path structure

| Prefix | Contents |
|--------|----------|
| `workflow/{run_id}/` | Per-run artefacts: status, logs, checkpoint, data, GGUF |
| `model/{model_id}/model_name.gguf` | Named GGUF exports |
| `dataset/{dataset_id}/` | Shared datasets (`train.jsonl`, `eval.jsonl`) |

`run_id` is always a UUID hex string. Adapters must not prefix it with backend name.

## Training pipeline

Run the full dataset → train → evaluate → export lifecycle as a Temporal workflow.

```bash
# Start infrastructure
docker compose up temporal -d        # Temporal + web UI on :8233
docker compose up temporal-worker    # activity worker

# Trigger a run (via API or CLI)
python -m src.cli.trigger_training --experiment-name run-001 --epochs 10 --patience 3
python -m src.cli.trigger_training --experiment-name sweep-lr --epochs 5 --skip-generate
```

Pipeline stages:

| Stage | Activity | Timeout | Retries |
|-------|----------|---------|---------|
| Generate dataset | `generate_dataset_activity` | 30 min | 3 |
| Fine-tune | `train_activity` | 6 h | 1 |
| Evaluate | `evaluate_activity` | 30 min | 3 |
| Export GGUF | `export_activity` | 1 h | 1 (only if eval passes) |

Workflow UI: http://localhost:8233

### Laya decision models

A model whose base model is a Laya checkpoint (`laya-typed-decisions`, `laya`, `laya-multilingual`)
trains through the same workflow with Laya-specific stages. Create one in the UI with
**New model → Model type: Laya decision model**.

| Stage | Laya behaviour |
|-------|----------------|
| Generate dataset | Laya typed-decision rows (`domain.laya_decisions.to_laya_row`), gold spread over equivalent actions |
| Fine-tune | `laya.train.finetune` on 90% of the rows; the checkpoint is scored on the held-out 10% → `laya_eval.json` |
| Evaluate | `laya_eval_activity` reports held-out group accuracy as the run's score |
| Export GGUF | Only if group accuracy ≥ 0.85 and ECE ≤ 0.15; converted to q8_0 with `/llama.cpp-laya` |
| Inference | Instances run upstream `llama-server` (`/v1/systemone`); `/api/inferences/{id}/infer` keeps the pet contract |

Laya fine-tunes a ~400M-parameter encoder, so train on a GPU backend (`runpod` or `vastai`).
`k8s` works but runs on the Pi CPUs; other backends are rejected. To use a trained model in the
aipet, start its inference instance and point `AIPET_LLM_INFER_PATH` at
`/api/inferences/{instance_id}/infer`.

## Manual training commands

```bash
make data                      # generate 2000 train + 200 eval examples
make train                     # fine-tune SmolLM-360M
make train DRY_RUN=1           # 1-step smoke test
make evaluate                  # score HF checkpoint (target: ≥ 95% parse rate)
make setup-llama               # clone + build llama.cpp
make export                    # convert checkpoint → models/model.gguf (Q4_K_M)
make evaluate-gguf             # score the GGUF model
```

## Deployment

| Part | Runs on | Address |
|---|---|---|
| API, Temporal and databases | K3s, `default` namespace, from [infra/k3s/app](infra/k3s/app) | `llm-api.jwnwilson.co.uk`, `temporal.jwnwilson.co.uk` |
| Web UI | S3 and CloudFront | `llm.jwnwilson.co.uk` |
| AWS and DNS | [infra/tf/aws/environment](infra/tf/aws/environment), applied by hand with `make tf-plan` and `make tf-apply` | |

Two workflows test every pull request, and deploy `main` after each merge that changes what they cover:

- [llm_training_service.yaml](../../.github/workflows/llm_training_service.yaml) builds the images, updates the cluster, then trains a small model on each backend to check it. That takes about half an hour and rents GPUs.
- [llm_ui.yaml](../../.github/workflows/llm_ui.yaml) deploys only the web UI.

See what a deploy would change on the cluster, without changing it:

```bash
scripts/deploy.sh <registry> <version> --render | kubectl diff -f -
```

**On a new cluster,** choose **Run workflow** under **Actions**. Tick **Don't train on rented GPUs at the end** to only install it. The first deploy also creates the login for private images, so `aipet` can only be deployed after it.

The deploy needs these in GitHub's `production` environment, and stops if one is blank:

- `KUBE_CONFIG`: a kubeconfig for the cluster, in base64. It stops working when its Rancher token expires.
- `LLM_*`: one for each key of the cluster's `llm-api-secrets` and `llm-api-db-secret`. `TEMPORAL_UI_*` is the same for `temporal-ui-auth`, the login of Temporal's page. To copy them from the cluster without showing them, from the root of the repo:

```bash
projects/raspberry_kube/scripts/app-secret.sh to-github llm-api-secrets LLM
projects/raspberry_kube/scripts/app-secret.sh to-github llm-api-db-secret LLM
projects/raspberry_kube/scripts/app-secret.sh to-github temporal-ui-auth TEMPORAL_UI
```

After changing one on GitHub, start the deploy by hand to use it. The database keeps the password it was created with, so changing `LLM_POSTGRES_PASSWORD` and `LLM_DATABASE_URL` alone locks the app out.

## Run it on one Raspberry Pi, without the cluster

### Prerequisites

```bash
docker buildx create --use
docker run --privileged --rm tonistiigi/binfmt --install arm64
```

SSH access to the RPi as `pi` (default: `raspberrypi.local`).

### Deploy

```bash
make docker-deploy RPI_HOST=raspberrypi.local

# Step by step:
make docker-build               # build linux/arm64 image
make docker-export              # save as llm-api.tar.gz
scp llm-api.tar.gz pi@raspberrypi.local:~/

# On the RPi:
docker load -i ~/llm-api.tar.gz
docker compose up -d
```

### Verify

```bash
curl http://raspberrypi.local:8000/health
```

### Hot-swap model without rebuilding

`models/` is a mounted volume:

```bash
scp models/model.gguf pi@raspberrypi.local:~/models/
ssh pi@raspberrypi.local "docker compose restart"
```

## Web UI (`ui/`)

React + TypeScript frontend served alongside the API.

**Stack:** Vite, React 19, React Router, TanStack Query, Auth0, Tailwind CSS, Radix UI, Zod

**Pages:**

| Route | Page |
|-------|------|
| `/models` | List and create models |
| `/models/:id` | Model detail — trigger runs, upload datasets, run inference |
| `/datasets` | Upload and manage training/eval datasets |
| `/runs` | List all runs with status |
| `/runs/:id` | Run detail — pipeline stages, logs, eval metrics |
| `/inferences` | Manage inference instances (start/stop, status) |
| `/admin/users` | User approval (admin only) |

Auth0 login is required. New users land on an "access pending" screen until approved by an admin. In local dev (`APP_ENV=development`) auth is bypassed entirely.

### Run the UI locally

```bash
cd ui
npm install
npm run dev             # Vite dev server on :5173
npm test                # Vitest unit tests
npm run test:coverage   # coverage report
npm run build           # production build → ui/dist/
```

The UI expects the API at `http://localhost:8000` by default. Set `VITE_API_BASE_URL` to override.

### Auth0 environment variables (UI)

| Variable | Description |
|----------|-------------|
| `VITE_AUTH0_DOMAIN` | Auth0 tenant domain |
| `VITE_AUTH0_CLIENT_ID` | Auth0 SPA client ID |
| `VITE_AUTH0_AUDIENCE` | Auth0 API audience |

Copy `ui/.env.local.example` to `ui/.env.local` and fill in values for local development.

---

## Development

```bash
make help              # list all make targets
uv run pytest          # run tests
uv run pytest tests/unit/
uv run pytest tests/integration/
```

Local dev auth is bypassed when `APP_ENV=development` (uses `FakeAuthAdapter`).
