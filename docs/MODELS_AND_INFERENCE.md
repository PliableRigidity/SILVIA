# Models and inference

SILVIA uses three model roles. Each is served by a separate local inference
server that speaks the OpenAI chat-completions API. SILVIA only connects to
these servers. Their installation and lifecycle are outside SILVIA
(`silvia models serve` merely launches the Windows scripts).

## Model roles

Defined in `silvia/inference/model_registry.py` (`build_default_registry`):

| Role | Display name | Backend | Default endpoint | Context | Tools | Status |
|---|---|---|---|---|---|---|
| `orchestrator` | Ornith 1.5 35B-A3B (APEX-I-COMPACT) | PolyStrata | `http://127.0.0.1:8080/v1` | 131,072 | yes | Working |
| `worker` | LFM2.5-8B-A1B (Q4_K_M) | llama.cpp | `http://127.0.0.1:8081/v1` | `CTX_WORKER` (16,384) or the server's real `n_ctx` | yes | Working |
| `router` | LFM2.5-350M (Q8_0) | llama.cpp, the worker's service | `http://127.0.0.1:8081/v1` (`LLAMACPP_ROUTER_URL` = `LLAMACPP_WORKER_URL`) | `CTX_ROUTER` (4,096) | no | Working; spot-checked, not benchmarked |

- **Worker:** most requests, file and command tasks. Fast. It is sensitive to
  prompt length and layout, and is not offered `delegate`.
- **Orchestrator:** complex or long requests, escalations, fallback when the
  worker is offline, and the only tier that delegates to subagents. Slower.
- **Router:** request classifier, served by the worker's llama service (see
  [ORCHESTRATION.md](ORCHESTRATION.md)). With it offline, or with
  `/route rules`, the deterministic rules route.

`InferenceBackend` has two values, `polystrata` and `llamacpp`. Ollama is
used only by the separate CMD-CTR backend.

## Clients

`silvia/inference/base.py` defines the common types and the
`InferenceClient` interface:

| Method | Purpose |
|---|---|
| `chat(messages, tools=None, temperature, max_tokens, on_token=None)` | one completion → `CompletionResult` (content, tool calls, finish reason, token counts, latency, time to first token) |
| `stream_chat(messages, ...)` | text-only streaming iterator (used by `chat --stream`) |
| `health_check()` | is a model loaded and serving |
| `list_models()` | models the server reports |
| `close()` | close the HTTP client |

| Client | File | Specifics |
|---|---|---|
| `LlamaCppClient` | `inference/llamacpp.py` | sends the model name in every request (`llama.exe` router mode needs the exact cached name). Reads the real context size from `/props` (`default_generation_settings.n_ctx`) |
| `PolyStrataClient` | `inference/polystrata.py` | health check: `/v1/models` (model status `loaded`), falling back to the root `/health` |

**Streaming with tools.** With `on_token`, `chat()` uses `stream_completion()`:
- it sends `stream: true` and `stream_options.include_usage`;
- it calls `on_token(text, reasoning)` for `content` and `reasoning_content`
  deltas;
- it joins tool-call fragments by `index`;
- it takes token counts from `usage` or, failing that, from llama.cpp's
  `timings` (`prompt_n + cache_n`, `predicted_n`);
- it raises the same error messages as the non-streaming path.

Live comparison on both models gave identical tool calls, finish reasons and
token counts streamed and non-streamed.

## Availability and context

`ModelManager` (`inference/model_manager.py`) creates one client per role
lazily.
- `check_all()` health-checks every role, with a 5 s timeout each.
- `best_available_client()` and `is_available(role)` drive routing and
  fallback.
- For llama.cpp roles the reported `n_ctx` overrides the configured context.
  That matters: `llama.exe` router mode defaults to 4 slots × 4,096 tokens
  unless the service was started with `-c 16384`. `silvia status` shows the
  real value.

The harness sizes each request from this context:
- `max_tokens` (the reply budget) is what the window leaves after the
  estimated prompt, between 1,024 and 4,096 tokens;
- before a call, once the prompt passes 85% of the window minus 1,024 tokens,
  older tool outputs are clipped in up to three steps. The newest exchange is
  kept first; outputs are cut to 2,000, then 800, then 300 characters;
- a server "context exceeded" error triggers one prune-and-retry.

## Configuring the models

| Setting | Default | Notes |
|---|---|---|
| `POLYSTRATA_BASE_URL`, `LLAMACPP_WORKER_URL`, `LLAMACPP_ROUTER_URL` | ports 8080 / 8081 / 8081 on 127.0.0.1 | point at another host (for example from WSL) |
| `MODEL_ORCHESTRATOR`, `MODEL_WORKER`, `MODEL_ROUTER` | see table above | must match the served model name |
| `CTX_WORKER`, `CTX_ROUTER` | 16384, 4096 | fallback when the server doesn't report `n_ctx` |
| `SILVIA_TEMPERATURE` | 0.6 | after a cut-off or malformed tool call the next sample uses at least 0.7, to break repetition loops |

To use a different model for a role, serve it on that role's endpoint and set
the matching `MODEL_*` name. The display names in the registry are fixed
strings and will still show the default model. The 131,072 context for the
orchestrator is also fixed in the registry.

## Server setup

### llama.cpp worker (Windows `llama.exe`)

`scripts/start_worker.bat`:
1. stops any running `llama.exe` service;
2. tries to delete a stale `%APPDATA%\llama.cpp\service.sock` (it blocks
   binding; see [TROUBLESHOOTING.md](TROUBLESHOOTING.md) when it can't);
3. runs:

```bat
llama.exe service restart -hf LiquidAI/LFM2.5-8B-A1B-GGUF:Q4_K_M --port 8081 -ngl 35 -c 16384 --host 127.0.0.1
```

and falls back to `llama.exe serve` with the same arguments. The model is
downloaded from Hugging Face into `~/.cache/llama` on first run.

The `llama.exe` Windows app runs **one service at a time**, in router mode:
one port, several models, chosen by the `model` name in each request (up to
4 loaded at once, `--models-max`). So the router model is served by the
worker's service on 8081, not by a second service (starting one stops the
other). `scripts/llama_models.ini` (`--models-preset`) gives each model its
settings. Once a preset file is given, the service starts each model with its
preset section only, not with `-ngl` / `-c`, so the worker is listed there too:

| Model | Preset | Measured (2027-01-01) |
|---|---|---|
| LFM2.5-8B-A1B (worker) | `n-gpu-layers = 35`, `ctx-size = 16384` | 4 slots × 16,384 |
| LFM2.5-350M (router) | `n-gpu-layers = 0`, `ctx-size = 4096` | 4 slots × 4,096, on the CPU. With llama.cpp's defaults it took about 1.6 GB of VRAM and 4 × 128,000 tokens |

`silvia models serve --wait` loads the router model after the worker is up
(one 1-token request, about 2 s). Otherwise the first routed request loads it.

On Linux, any llama.cpp `llama-server` with the same model, port and `-c`
works.

### PolyStrata orchestrator

`scripts/start_polystrata.bat` runs PolyStrata's own server from its own venv:

```bat
%POLYSTRATA_ROOT%\terminal\.venv\Scripts\python.exe %POLYSTRATA_ROOT%\terminal\serve\server.py --engine strata --config %POLYSTRATA_ROOT%\terminal\strata-ornith-apex-i-compact.json --port 8080
```

PolyStrata is a separate project. Its installation and the Ornith GGUF file
are not part of this repository.

### Machine-specific paths

The `.bat` scripts and some `config.py` defaults hold this development
machine's paths: `llama.exe` under `%LOCALAPPDATA%\Microsoft\WindowsApps`, and
PolyStrata under `C:\Users\IshaanV\PolyStrata-main`. On another machine, edit
the `set` lines of the scripts. SILVIA itself reaches the servers only over
HTTP (`POLYSTRATA_BASE_URL`, `LLAMACPP_WORKER_URL`, `LLAMACPP_ROUTER_URL`).

## Adding an inference backend

1. Subclass `InferenceClient` (see `llamacpp.py` as the template). Implement
   `chat` with `on_token` support, using `stream_completion()` if the server
   is OpenAI-compatible, plus `stream_chat`, `health_check`, `list_models`
   and `close`.
2. Add a value to `InferenceBackend` and a branch in
   `ModelManager._make_client`.
3. Point a role's `ModelSpec` at it in `build_default_registry`.
4. Add a test with a mock transport (see `test_tui.py::test_stream_*` and
   `test_inference.py`), then run the benchmark on that tier.
