def test_health_reports_the_database(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["services"]["database"] is True
    assert body["status"] in {"ok", "degraded"}


def test_health_redis_down_returns_degraded(client, monkeypatch):
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    monkeypatch.setenv("REDIS_PORT", "6380")
    import redis

    def mock_from_url(*args, **kwargs):
        class BrokenClient:
            def ping(self):
                raise redis.ConnectionError("Connection refused")
        return BrokenClient()

    monkeypatch.setattr(redis, "from_url", mock_from_url)

    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["services"]["redis"] is False
    assert body["status"] == "degraded"

