from unittest.mock import AsyncMock, patch

import pytest

from atc.providers.codex.runtime import CodexRuntime
from atc.runtime.models import RoleKind, StartRoleRequest
from atc.runtime.tmux.substrate import spawn_window_pane


@pytest.mark.parametrize("role", [RoleKind.TOWER, RoleKind.LEADER, RoleKind.ACE])
async def test_codex_roles_preserve_scrollback(role) -> None:
    with (
        patch("atc.providers.codex.runtime.ensure_tmux_session", new_callable=AsyncMock),
        patch("atc.providers.codex.runtime.spawn_window_pane", new_callable=AsyncMock) as spawn,
    ):
        spawn.return_value = "/synthetic/tmux|123|456|$1|456|%10|789|0"
        await CodexRuntime().start_role(
            StartRoleRequest(
                session_id="history-test",
                provider_name="codex",
                role=role,
            )
        )
        assert "--no-alt-screen" in spawn.call_args.args[1]


async def test_history_limit_set_before_new_pane() -> None:
    with patch("atc.runtime.tmux.substrate.run_tmux", new_callable=AsyncMock) as run:
        await spawn_window_pane("isolated", "true")
        assert run.call_args_list[0].args == (
            "set-option",
            "-t",
            "isolated",
            "history-limit",
            "100000",
        )
        assert run.call_args_list[1].args[0] == "new-window"
