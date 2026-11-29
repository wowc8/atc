# ATC

A hierarchical AI orchestration platform that manages multiple Codex sessions through a Tower → Leader → Ace chain of command. The Tower governs resources and goals, Leaders own context and planning within a project, and Aces execute tasks in isolated sessions — all visible from a single desktop application.

## Release Runtime Scope

This release supports **Codex only** in the user-facing workflow. Install and
authenticate the Codex CLI before starting sessions. Settings expose the Codex
command and tmux session, not a provider switch; new projects select Codex.
Internal adapters and compatibility APIs remain, but are not a supported
multi-provider release workflow.

**Existing installations:** saved non-Codex defaults are preserved, not silently
rewritten. Settings display a legacy-runtime warning. New sessions still honor
that saved runtime until you migrate explicitly. Back up data, finish and stop
all Tower/Leader/Ace sessions, quit ATC, then set `agent_provider.default: codex`
in `config.local.yaml` in your runtime configuration directory and restart.
Packaged desktop builds use HOME for that directory. Existing session records,
historical usage, and project metadata are not converted. See the
[release scope decision](docs/design_logs/019-codex-only-release.md).

## Supported Platforms

- **macOS 12+** — full support including Tauri desktop app
- **Linux** (Ubuntu 20.04+, Debian 11+, Fedora 36+) — full support
- **Windows via WSL2** — web UI only; no desktop app

## Quick Start

### macOS / Linux

```bash
# Prerequisites: Python 3.12+, Node.js 20+, tmux, gh CLI

git clone <repo-url>
cd atc
make setup
make dev
```

Open http://127.0.0.1:5173

### Windows (WSL2)

See [docs/setup/windows-wsl2.md](docs/setup/windows-wsl2.md) for detailed instructions.

```bash
# Inside WSL2 (Ubuntu)
cd ~ && git clone <repo-url> && cd atc
make setup
make dev
```

Open http://localhost:5173 in any Windows browser.

## Prerequisites

| Dependency | macOS | Linux | WSL2 |
|---|---|---|---|
| Python 3.12+ | `brew install python` | `apt install python3` | `apt install python3` |
| Node.js 20+ | `brew install node` | `apt install nodejs` | `apt install nodejs` |
| tmux | `brew install tmux` | `apt install tmux` | pre-installed |
| gh CLI | `brew install gh` | `apt install gh` | `apt install gh` |

## Development Setup

```bash
# Start backend + frontend in dev mode
./scripts/dev.sh

# Or run them separately:
# Backend (port 8420)
python3 -m uvicorn atc.api.app:create_app --factory --reload --port 8420

# Frontend (port 5173, proxies API to 8420)
cd frontend && npm run dev
```

## MCP Entry Point

ATC now includes a thin MCP-oriented stdio entrypoint on top of the orchestration boundary:

```bash
atc-mcp
```

It currently supports line-delimited JSON requests for `tools/list` and `tools/call`.

Example:

```bash
printf '{"id":1,"method":"tools/list"}\n' | atc-mcp
```

See [docs/mcp.md](docs/mcp.md) for request/response examples and the current tool surface.

## Configuration

Runtime config lives in `config.yaml`. Override locally with `config.local.yaml` (gitignored).

See `config.yaml` for all available options.

### Packaged desktop runtime

The desktop app starts its bundled backend with the user's **HOME directory** as
its working directory, independent of Finder's launch directory or shell PATH.
This deliberately preserves the compatible `~/atc.db`, `~/config.yaml`, and
`~/config.local.yaml` locations (including configured relative database paths).
There is no automatic copy, rename, or migration to an empty application-data
store. Data from a source checkout stays in that checkout; back it up and select
its absolute database path in `~/config.local.yaml` if needed.

Backend stdout/stderr are captured in `~/.atc/logs/desktop-backend.log`, replaced
on each launch. Spawn failures and early backend exits appear in the startup UI
with diagnostic details instead of waiting silently for the readiness timeout.
Normal app exit stops only the backend child it owns. Do not run a second/manual
backend on port 8420 while validating automatic desktop startup.

For an isolated packaged-sidecar reproduction (refuses an occupied port):

```bash
python3 scripts/verify_desktop_cwd.py /absolute/path/to/ATC.app/Contents/MacOS/atc-server \
  --output /tmp/atc-desktop-cwd-evidence
```

This checks the original `/` launch failure, HOME startup, and retention of a
pre-existing disposable database/config. It is sidecar evidence, not a native
webview acceptance test.

## Testing

```bash
pytest                      # all tests
pytest tests/unit           # fast unit tests
pytest tests/integration    # integration tests
pytest -x -q               # stop on first failure
```

## Project Structure

```
src/atc/        → Python backend (FastAPI + SQLite + tmux)
frontend/       → React 19 + TypeScript UI
src-tauri/      → Tauri 2 desktop shell
docs/           → Architecture, patterns, API reference
scripts/        → Dev + build utilities
tests/          → Unit, integration, e2e tests
```

## Documentation

- [CLAUDE.md](CLAUDE.md) — AI agent guide (read first)
- [CODE_STRUCTURE.md](CODE_STRUCTURE.md) — high-level code structure, provider-agnostic architecture, and hygiene rules
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — System architecture
- [docs/runtime_truth_recovery_plan.md](docs/runtime_truth_recovery_plan.md) — phased plan for provider-neutral runtime truth, delivery verification, health, and recovery
- [docs/provider_onboarding.md](docs/provider_onboarding.md) — checklist for adding a new CLI provider/platform
- [docs/provider_interface_contract.md](docs/provider_interface_contract.md) — provider-neutral orchestration, terminal, token, and runtime contracts
- [docs/provider_acceptance_checklist.md](docs/provider_acceptance_checklist.md) — PR acceptance checklist for new CLI providers
- [docs/provider_implementation_map.md](docs/provider_implementation_map.md) — source map for provider integration points
- [docs/provider_subagent_contract.md](docs/provider_subagent_contract.md) — provider-native helper subagent contract and audit model
- [docs/design_logs/014-provider-runtime-consolidation-audit.md](docs/design_logs/014-provider-runtime-consolidation-audit.md) — current provider runtime path audit and cleanup plan
- [docs/FEATURES.md](docs/FEATURES.md) — Feature guide
- [docs/API.md](docs/API.md) — REST API + WebSocket reference
- [docs/PATTERNS.md](docs/PATTERNS.md) — Code patterns
- [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) — How to contribute

### Adding a New CLI Provider

Start with [docs/provider_onboarding.md](docs/provider_onboarding.md). Every new CLI-backed provider must satisfy the provider boundary lock, provider-neutral interface contract, Tower/Leader/Ace orchestration contract, terminal contract, token usage contract, and acceptance checklist before being considered supported. Provider-specific logic belongs in the provider module; shared interfaces should not change inside a provider onboarding PR unless a separate design log justifies a generic ATC need.

## Upgrading

Migrations run automatically on startup. After pulling new code, restart the server
and any new database migrations will be applied.
