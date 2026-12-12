from httpx import ASGITransport, AsyncClient


async def test_health_probes_follow_application_lifespan(test_settings):
    from app.main import create_app

    app = create_app(test_settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        live = await client.get("/health/live")
        ready = await client.get("/health/ready")
        assert live.status_code == 200
        assert live.json() == {"status": "ok"}
        assert ready.status_code == 503
        assert ready.json() == {"status": "not_ready"}

        async with app.router.lifespan_context(app):
            assert (await client.get("/health/live")).status_code == 200
            ready = await client.get("/health/ready")
            assert ready.status_code == 200
            assert ready.json() == {"status": "ready"}

        assert (await client.get("/health/live")).status_code == 200
        ready = await client.get("/health/ready")
        assert ready.status_code == 503
        assert ready.json() == {"status": "not_ready"}
