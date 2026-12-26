"""Per-spawn review HTTP authority. Secrets only leave over inherited native IPC."""

from __future__ import annotations

import secrets

from starlette.responses import Response

DESKTOP_ORIGINS = frozenset(
    {"tauri://localhost", "http://tauri.localhost", "https://tauri.localhost"}
)


class ReviewHTTPBoundary:
    def __init__(self, app, port: int, instance: str, generation: str):
        self.app = app
        self.authority = f"127.0.0.1:{port}".encode()
        self.instance = instance.encode()
        self.generation = generation.encode()
        self.capability = secrets.token_hex(32)
        self.active = True

    def revoke(self) -> None:
        self.active = False
        self.capability = ""

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            await send({"type": "websocket.close", "code": 1008})
            return
        headers = scope.get("headers", [])

        def values(key):
            return [v for k, v in headers if k == key]

        origin = values(b"origin")
        allowed_origin = len(origin) == 1 and origin[0].decode("latin1") in DESKTOP_ORIGINS
        if values(b"host") != [self.authority] or (origin and not allowed_origin):
            return await Response(status_code=403)(scope, receive, send)
        # Preflight carries no bearer by browser design: it grants no data access.
        if scope["method"] == "OPTIONS":
            requested = values(b"access-control-request-headers")
            names = (
                set(requested[0].decode("latin1").lower().replace(" ", "").split(","))
                if len(requested) == 1
                else set()
            )
            if (
                not allowed_origin
                or values(b"access-control-request-method") != [b"GET"]
                or not names
                or not names <= {"authorization", "x-atc-instance", "x-atc-generation"}
            ):
                return await Response(status_code=403)(scope, receive, send)
            return await Response(
                status_code=204,
                headers={
                    "Access-Control-Allow-Origin": origin[0].decode("latin1"),
                    "Access-Control-Allow-Methods": "GET",
                    "Access-Control-Allow-Headers": (
                        "Authorization, X-ATC-Instance, X-ATC-Generation"
                    ),
                    "Vary": "Origin",
                    "Cache-Control": "no-store",
                },
            )(scope, receive, send)
        auth = values(b"authorization")
        if (
            not self.active
            or len(auth) != 1
            or not secrets.compare_digest(auth[0], ("Bearer " + self.capability).encode())
            or values(b"x-atc-instance") != [self.instance]
            or values(b"x-atc-generation") != [self.generation]
        ):
            return await Response(status_code=401)(scope, receive, send)

        async def cors_send(message):
            if message["type"] == "http.response.start":
                extra = [(b"cache-control", b"no-store"), (b"vary", b"Origin")]
                if allowed_origin:
                    extra.append((b"access-control-allow-origin", origin[0]))
                message["headers"] = list(message.get("headers", [])) + extra
            await send(message)

        await self.app(scope, receive, cors_send)
