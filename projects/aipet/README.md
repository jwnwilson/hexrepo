# AI Pet (Bunny World)

A 3D AI pet sandbox where a player walks around a peaceful meadow and interacts with an AI-powered bunny NPC. Built on top of a stripped-down MMORPG engine (Babylon.js + Colyseus).

The bunny has two AI modes running in parallel:
1. **Autonomous behaviour** — a local LLM (`aipet_llm`) polls every few seconds with scene state + pet stats and returns an action for the bunny to execute (EAT, SLEEP, SOCIAL, EXPLORE, etc.)
2. **Chat / dialogue** — when a player clicks the bunny a dialog panel opens; the player can type messages and the bunny responds via Claude API

The bunny can also interact with other players and (eventually) other bunnies.

## Tech Stack

| Layer | Tech |
|---|---|
| 3D engine | Babylon.js 6 (WebGL, WebXR-ready) |
| Multiplayer sync | Colyseus 0.15 (WebSocket rooms + schema state) |
| Backend | Express + TypeScript, Node 18+ |
| Database | SQLite3 (via a thin wrapper at `apps/server/src/database/`) |
| Behaviour AI | Local LLM service (`aipet_llm`, FastAPI, GGUF model) — see API contract below |
| Chat AI | `@anthropic-ai/sdk` — Claude Haiku 4.5 with prompt caching (`LLMService`) |
| Build | Turborepo + pnpm workspaces; Webpack (client), ts-node-dev (server) |

## Monorepo Structure

```
apps/
  client/     Babylon.js frontend (Webpack)
  server/     Express + Colyseus backend
  shared/     Types shared between client and server
packages/
  ui/                 (unused for now)
  eslint-config/
  typescript-config/
```

The behaviour model is served by a separate Python FastAPI service, [llm_training_service](../llm_training_service/README.md). Not related to `projects/aipet_be` and `projects/aipet_fe`, which are an earlier version.

## Running the Project

This project needs pnpm 8.15.6, as set in `packageManager` in [package.json](package.json).

```bash
make install
pnpm dev          # starts both client (port 8080) and server (port 3000) via Turbo
```

Copy `apps/server/.env.example` to `apps/server/.env`. The main settings:
- `ANTHROPIC_API_KEY` — for the Claude chat service
- `AIPET_LLM_URL` — URL of the aipet_llm service (default: `http://localhost:8000`)
- `AIPET_LLM_INFER_PATH` — which inference instance answers. Production uses the Laya decision model, `/api/inferences/5331c633-2c86-4525-afaf-021c1c293d56/infer`. It comes from the GitHub secret of the same name, so changing the model means changing that secret and deploying again

## aipet_llm API Contract

The behaviour LLM is accessed at `POST /infer`. The game server is responsible for building the request and executing the returned action.

### Request — `InferenceRequest`

```typescript
{
  scene: {
    objects: Array<{
      id: string;            // unique id of the game entity / object
      type: "bowl" | "bed" | "toy" | "player" | "pet";
      distance: number;      // metres from the bunny (no position coords)
    }>;
    tick: number;            // monotonically increasing game tick
  };
  pet_stats: {
    hunger:    number;       // 0.0–1.0 (1.0 = very hungry)
    boredom:   number;
    social:    number;       // 1.0 = craving social interaction
    toilet:    number;
    tiredness: number;
  };
}
```

### Response — `InferenceResponse`

```typescript
{
  action: Action;                    // see enum below
  target_object_id: string | null;   // id from scene.objects, or null
  confidence: number | null;
}
```

### Action Enum

| Action  | Target required | Valid target types |
|---------|-----------------|--------------------|
| EAT     | Yes             | bowl               |
| DRINK   | Yes             | bowl               |
| PLAY    | Yes             | toy                |
| FETCH   | Yes             | toy                |
| SLEEP   | Yes             | bed                |
| SOCIAL  | Yes             | player, pet        |
| FOLLOW  | Yes             | player, pet        |
| TOILET  | No              | —                  |
| IDLE    | No              | —                  |
| EXPLORE | No              | —                  |

The LLM only returns actions whose required target type is present in the scene. If it returns an action with a missing or invalid target, the game server must fall back to `IDLE`.

### Health check

`GET /health` → `{ "status": "ok", "model": "<path>" }`

---

## Key Server Architecture (`apps/server/src/`)

### Rooms (`rooms/`)

- `GameRoom.ts` — Colyseus room; one instance per game session
- `state/GameRoomState.ts` — message handlers (onMessage switch). Active messages: `PLAYER_MOVE`, `PLAYER_MOVE_TO`, `PLAYER_INTERACT`
- `controllers/` — spawning, movement, stats
- `brain/` — NPC state machine (only `IdleState` + `PatrolState` active)

### Services (`services/`)

- `LLMService.ts` — Claude-powered chat. `chat(characterId, playerName, message) → string`. Uses SQLite for history persistence + in-memory cache per character.
- `AIBehaviourService.ts` — behaviour tick loop. Collects scene state around each bunny, calls the inference service, and dispatches the returned action.

---

## Key Client Architecture (`apps/client/src/`)

- `Controllers/UserInterface.ts` — mounts all UI panels
- `Controllers/UI/Panels/Panel_Dialog.ts` — dialog panel 
- `Controllers/UI/ChatBox.ts` — global chat (not used for bunny dialogue)
- `Entities/Player.ts` — left-click sends `PLAYER_INTERACT` and calls `panelDialog.open(target)`

---

## Shared Types (`apps/shared/types.ts`)

All client↔server message names live here as the `ServerMsg` enum.

---

## What Is Deliberately Disabled

The codebase was stripped from a full MMORPG. These systems exist in code but are disabled:
- Combat, abilities, loot, quests, inventory, equipment
- NPC chase/attack/dead brain states
- Hotbar, resurrect UI, experience bar, casting bar

Do not re-enable these unless explicitly asked.

---

## Deployment

| Part | Runs on | Address |
|---|---|---|
| Server | K3s, `default` namespace, from [infra/k3s/app](infra/k3s/app) | `aipet-api-v2.jwnwilson.co.uk` |
| Client | S3 and CloudFront | `aipet-v2.jwnwilson.co.uk`, `pet-simulator.co.uk` |
| AWS and DNS | [infra/tf/aws/environment](infra/tf/aws/environment), applied by hand with `make tf-plan` and `make tf-apply`. DNS points at the cluster's [tunnel](../raspberry_kube/README.md) | |

[aipet.yaml](../../.github/workflows/aipet.yaml) tests every pull request, and deploys `main` after the owner approves. To deploy again without a change, start it by hand.

**Players and chats are kept inside the server's pod, so every deploy or restart deletes them.** It has always worked this way. `DATABASE_PATH` can point to a volume to keep them.

The deploy needs these in GitHub's `production` environment, and stops if one is blank:

- `KUBE_CONFIG`: a kubeconfig for the cluster, in base64. It stops working when its Rancher token expires.
- `AIPET_*`: one for each key of the cluster's `aipet-server-secrets`. To copy them from the cluster without showing them, from the root of the repo:

```bash
projects/raspberry_kube/scripts/app-secret.sh to-github aipet-server-secrets AIPET
```

After changing one on GitHub, start the deploy by hand to use it.
