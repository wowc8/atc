"""Independent authority/capability lifecycle regression without secret diagnostics."""

import httpx

from atc.core.review_http_boundary import ReviewHTTPBoundary


async def test_spawn_scope_and_revocation():
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"inventory"})

    first = ReviewHTTPBoundary(app, 12345, "instance", "generation")
    second = ReviewHTTPBoundary(app, 12345, "instance", "generation")
    headers = {
        "Authorization": "Bearer " + first.capability,
        "X-ATC-Instance": "instance",
        "X-ATC-Generation": "generation",
    }
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=second), base_url="http://127.0.0.1:12345"
    ) as client:
        assert (await client.get("/api/review", headers=headers)).status_code == 401
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=first), base_url="http://127.0.0.1:12345"
    ) as client:
        assert (await client.get("/api/review", headers=headers)).status_code == 200
        for host in ("localhost:12345", "127.0.0.1", "127.0.0.1:12346", "evil.invalid"):
            assert (
                await client.get("/api/review", headers={**headers, "Host": host})
            ).status_code == 403
        for origin in ("tauri://localhost", "http://tauri.localhost", "https://tauri.localhost"):
            response = await client.get("/api/review", headers={**headers, "Origin": origin})
            assert response.status_code == 200
            assert response.headers["access-control-allow-origin"] == origin
        first.revoke()
        assert (await client.get("/api/review", headers=headers)).status_code == 401
