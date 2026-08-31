def test_health_reports_the_database(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["services"]["database"] is True
    assert body["status"] in {"ok", "degraded"}
