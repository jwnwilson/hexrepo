# aipet_be Project

> **Retired on 2026-12-30.** It no longer runs on AWS, and its database is gone. Don't deploy it. The code, tests and Terraform stay, but the Terraform is locked. See "Retired" in [AGENTS.md](../../AGENTS.md).


This is a python hexagonal project that is compatible with the hextech monorepo.

This is not intended to be used standalone and is separate to facilitate "copier"s update functionality that relies on using git to create a diff if this template is updated to update existing projects.

## AI Features

This project includes AI-powered pet care recommendations using pydantic_ai and OpenRouter.

### Setup

1. **Get an API key**: `GEMINI_API_KEY` for the default model, or `OPENAI_API_KEY` for GPT models
2. **Configure Environment**: Create `env/secrets.env`, which git and Docker builds ignore. Never put real keys in the other `env/*.env` files, because they are committed:
   ```bash
   GEMINI_API_KEY=your_actual_api_key_here
   LOGFIRE_WRITE_TOKEN=optional_logfire_token
   ```
   `local.env` already has a `SECRET_KEY` for development. With `ENVIRONMENT=dev` or `default`, add your own `SECRET_KEY` here too, or the app won't start. To use Gemini there, also add `AI_DEFAULT_MODEL=gemini-2.5-flash-lite`, because the fallback is a GPT model.
3. **Test the Integration**: Run the integration test:
   ```bash
   cd src
   python apps/aipet/tests/test_openrouter_integration.py
   ```

### Usage

The AI agent provides intelligent recommendations for pet care based on current needs:

```python
from apps.aipet.agents.aipet_agent import AipetAgent, PetNeeds

agent = AipetAgent()
pet_needs = PetNeeds(hungry=80, tiredness=30, boredom=60, toilet=20)
recommendations = await agent.get_recommendations(pet_needs)
```

### API Endpoints

- `POST /api/v1/aipet/recommendations` - Get recommendations with structured input
- `POST /api/v1/aipet/recommendations/dict` - Get recommendations with dictionary input

For detailed setup instructions, see [OpenRouter Setup Documentation](docs/OPENROUTER_SETUP.md).

## Deploying

Don't. CI only tests this project. Terraform refuses to run in `infra/tf/aws/environment`. `infra/tf/aws/shared` still works, because it manages the image repository the owner is keeping.

### Kubernetes

These manifests were for the old deployment and don't match what is live. Both read their secrets from a Kubernetes Secret called `aipet-secrets`. Create it before applying them. Put these in `env/kubernetes-secrets.env` (ignored by git): `DB_URL`, `DB_RO_URL`, `SECRET_KEY`, `JWT_SECRET`, `SESSION_SECRET`, `OPENAI_API_KEY`, `GEMINI_API_KEY` and `LOGFIRE_WRITE_TOKEN`. Every name must be present. `DB_URL` and `SECRET_KEY` need a value, and `SECRET_KEY` must be private and random. The others can be blank if you don't use them. Don't wrap values in quotes, because `kubectl` keeps them.

```bash
kubectl create secret generic aipet-secrets --from-env-file=env/kubernetes-secrets.env
```

### Terraform

Only if the owner brings this project back. `TF_VAR_gemini_api_key` and `TF_VAR_logfire_write_token` are optional. Without the first, pet recommendations fail but the rest of the API works. Without the second, no traces are sent.

## Testing

The project is configured to run tests in parallel using pytest-xdist for improved performance.

### Running Tests

- **Parallel tests (default)**: `make test` - Automatically detects CPU cores and runs tests in parallel

### Parallel Testing Configuration

- Tests use pytest-xdist with `-n auto` to automatically determine the number of workers
- Each worker process gets its own SQLite database to avoid conflicts
- Coverage data is combined from all worker processes automatically
