from datetime import datetime, timedelta, timezone

from app.database.models import SystemMetric

SEEDED = {"order-service", "inventory-service", "warehouse-service", "database-service", "shipment-service"}


async def _services(client, headers):
    return (await client.get("/api/services", headers=headers)).json()


async def test_requires_auth(client):
    for path in ("/api/services", "/api/dashboard/overview", "/api/dashboard/metrics", "/api/monitoring/metrics"):
        assert (await client.get(path)).status_code == 401


async def test_seeded_services_start_unknown(client, make_user):
    v = await make_user("viewer")
    services = await _services(client, v.headers)
    assert {s["name"] for s in services} == SEEDED
    assert all(s["health"] == "unknown" and s["cpu_percent"] is None for s in services)
    assert all(s["managed"] for s in services)


async def test_overview_with_no_data(client, make_user):
    v = await make_user("viewer")
    o = (await client.get("/api/dashboard/overview", headers=v.headers)).json()
    assert o["total_incidents"] == 0 and o["active_incidents"] == 0 and o["resolved_incidents"] == 0
    assert o["monitored_services"] == 5
    assert o["health_overall"] == "unknown" and o["health_score"] is None
    assert o["environment"]["simulated_infrastructure"] is False
    assert o["recent_incidents"] == []


async def test_overview_counts_and_trend(client, make_user):
    op = await make_user("operator")
    sid = (await _services(client, op.headers))[0]["id"]
    ids = []
    for sev in ("high", "critical", "low"):
        r = await client.post(
            "/api/incidents",
            json={"title": f"{sev} incident", "service_id": sid, "severity": sev, "category": "cpu_high"},
            headers=op.headers,
        )
        ids.append(r.json()["id"])
    await client.patch(f"/api/incidents/{ids[2]}", json={"status": "resolved"}, headers=op.headers)

    o = (await client.get("/api/dashboard/overview", headers=op.headers)).json()
    assert (o["total_incidents"], o["active_incidents"], o["resolved_incidents"]) == (3, 2, 1)
    assert o["active_by_severity"] == {"low": 0, "medium": 0, "high": 1, "critical": 1}
    assert len(o["recent_incidents"]) == 3

    m = (await client.get("/api/dashboard/metrics?days=7", headers=op.headers)).json()
    assert len(m["trend"]) == 7
    today = m["trend"][-1]
    assert today["total"] == 3 and today["high"] == 1 and today["critical"] == 1 and today["low"] == 1
    assert m["mttr_seconds"] is not None and m["mttr_seconds"] >= 0
    assert m["top_categories"] == [{"category": "cpu_high", "count": 3}]


async def test_metrics_days_validation(client, make_user):
    v = await make_user("viewer")
    assert (await client.get("/api/dashboard/metrics?days=0", headers=v.headers)).status_code == 422
    assert (await client.get("/api/dashboard/metrics?days=91", headers=v.headers)).status_code == 422


async def test_health_from_metrics_and_staleness(client, factory, make_user):
    v = await make_user("viewer")
    services = {s["name"]: s["id"] for s in await _services(client, v.headers)}
    now = datetime.now(timezone.utc)
    async with factory() as s:
        s.add_all(
            [
                SystemMetric(service_id=services["order-service"], ts=now, cpu_percent=95, memory_percent=40,
                             error_rate=0.5, p95_ms=2200, request_count=100, health="unhealthy"),
                SystemMetric(service_id=services["inventory-service"], ts=now, cpu_percent=20, memory_percent=30,
                             error_rate=0.0, p95_ms=90, request_count=100, health="healthy"),
                SystemMetric(service_id=services["warehouse-service"], ts=now - timedelta(hours=2),
                             cpu_percent=10, memory_percent=10, error_rate=0.0, p95_ms=50,
                             request_count=10, health="healthy"),  # stale
            ]
        )
        await s.commit()

    by_name = {s["name"]: s for s in await _services(client, v.headers)}
    assert by_name["order-service"]["health"] == "unhealthy"
    assert by_name["inventory-service"]["health"] == "healthy"
    assert by_name["warehouse-service"]["health"] == "unknown"  # stale sample is not trusted

    o = (await client.get("/api/dashboard/overview", headers=v.headers)).json()
    assert o["health_overall"] == "unhealthy"
    assert o["health_counts"]["healthy"] == 1 and o["health_counts"]["unknown"] == 3

    mm = (await client.get("/api/monitoring/metrics", headers=v.headers)).json()
    assert mm["avg_cpu_percent"] == 57.5  # mean of the two live services only


async def test_service_health_and_metrics_endpoints(client, factory, make_user):
    v = await make_user("viewer")
    sid = (await _services(client, v.headers))[0]["id"]
    now = datetime.now(timezone.utc)
    async with factory() as s:
        s.add_all(
            SystemMetric(service_id=sid, ts=now - timedelta(minutes=i), cpu_percent=10 + i,
                         memory_percent=20, error_rate=0.0, p95_ms=100, request_count=5, health="healthy")
            for i in range(3)
        )
        s.add(SystemMetric(service_id=sid, ts=now - timedelta(hours=3), cpu_percent=1,
                           memory_percent=1, error_rate=0, p95_ms=1, request_count=1, health="healthy"))
        await s.commit()

    h = (await client.get(f"/api/services/{sid}/health", headers=v.headers)).json()
    assert h["service"]["health"] == "healthy" and h["open_incidents"] == 0
    assert len(h["recent"]) == 4 and h["recent"][-1]["cpu_percent"] == 10  # oldest first, newest last

    one_hour = (await client.get(f"/api/services/{sid}/metrics?range=1h", headers=v.headers)).json()
    six_hour = (await client.get(f"/api/services/{sid}/metrics?range=6h", headers=v.headers)).json()
    assert len(one_hour) == 3 and len(six_hour) == 4

    assert (await client.get(f"/api/services/{sid}/metrics?range=2d", headers=v.headers)).status_code == 422
    assert (await client.get("/api/services/99999/health", headers=v.headers)).status_code == 404