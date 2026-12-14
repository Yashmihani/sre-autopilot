import pytest_asyncio
from sqlalchemy import select

from app.api.routes.reports import get_report_service
from app.database.models import RcaReport
from app.main import app
from app.rca.service import ReportService
from tests.test_orchestrator import build, detect, make_incident


@pytest_asyncio.fixture
async def env(factory):
    e = build(factory)
    e.reports = ReportService(factory, settle_seconds=0)
    app.dependency_overrides[get_report_service] = lambda: e.reports
    return e


async def reports_in_db(factory):
    async with factory() as s:
        return list((await s.scalars(select(RcaReport))).all())


async def test_sweep_builds_one_report_for_a_resolved_incident(env):
    inc = await detect(env, "database-service", "db_connection_timeout")
    assert inc.status == "resolved"
    assert await env.reports.sweep() == 1 and await env.reports.sweep() == 0
    (report,) = await reports_in_db(env.factory)
    d = report.data
    assert d["outcome"]["kind"] == "auto_remediated" and d["incident"]["public_id"] == inc.public_id
    assert d["hypotheses"][0]["source"] == "rule-based engine" and report.used_fallback
    ids = {e["id"] for e in d["evidence"]}
    assert {"M1", "R1"} <= ids and set(d["hypotheses"][0]["evidence_ids"]) <= ids
    assert report.markdown.startswith("# Root Cause Analysis") and report.prevention


async def test_open_incidents_get_no_report(env):
    inc_id = await make_incident(env.factory)
    assert await env.reports.sweep() == 0 and await env.reports.generate(inc_id) is None
    assert await reports_in_db(env.factory) == []


async def test_read_endpoints_downloads_and_audit(env, client, make_user):
    viewer, admin = await make_user("viewer"), await make_user("admin")
    inc = await detect(env, "database-service", "db_connection_timeout")
    await env.reports.sweep()

    assert (await client.get("/api/reports")).status_code == 401
    items = (await client.get("/api/reports", headers=viewer.headers)).json()
    assert len(items) == 1 and items[0]["outcome"] == "auto_remediated"
    assert items[0]["incident_public_id"] == inc.public_id and items[0]["time_to_resolve_seconds"] > 0
    rid = items[0]["id"]

    detail = (await client.get(f"/api/reports/{rid}", headers=viewer.headers)).json()
    assert detail["data"]["version"] == 1 and detail["markdown"] and detail["summary"]
    by_inc = (await client.get(f"/api/reports/by-incident/{inc.public_id}", headers=viewer.headers)).json()
    assert by_inc["id"] == rid
    assert (await client.get("/api/reports/99999", headers=viewer.headers)).status_code == 404
    assert (await client.get("/api/reports/by-incident/INC-9999", headers=viewer.headers)).status_code == 404

    pdf = await client.get(f"/api/reports/{rid}/download", headers=viewer.headers)
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")
    assert f'RCA-{inc.public_id}.pdf' in pdf.headers["content-disposition"]
    md = await client.get(f"/api/reports/{rid}/download?format=md", headers=viewer.headers)
    assert md.status_code == 200 and "# Root Cause Analysis" in md.text
    assert (await client.get(f"/api/reports/{rid}/download?format=docx", headers=viewer.headers)).status_code == 422

    audit = (await client.get("/api/audit?action=report.download", headers=admin.headers)).json()
    assert audit["total"] == 2

    assert len((await client.get(f"/api/reports?q={inc.public_id}", headers=viewer.headers)).json()) == 1
    assert (await client.get("/api/reports?q=zzz-none", headers=viewer.headers)).json() == []


async def test_report_is_regenerated_when_the_incident_changes(env, client, make_user):
    op = await make_user("operator")
    inc_id = await make_incident(env.factory)
    url = f"/api/incidents/{inc_id}"
    await client.patch(url, json={"status": "escalated"}, headers=op.headers)
    assert await env.reports.sweep() == 1
    first = (await client.get("/api/reports", headers=op.headers)).json()[0]
    assert first["outcome"] == "escalated"

    await client.patch(url, json={"status": "resolved"}, headers=op.headers)
    assert await env.reports.sweep() == 1
    second = (await client.get("/api/reports", headers=op.headers)).json()
    assert len(second) == 1 and second[0]["id"] == first["id"] and second[0]["outcome"] == "manual"


async def test_manual_generate_endpoint(env, client, make_user):
    viewer, op = await make_user("viewer"), await make_user("operator")
    inc_id = await make_incident(env.factory)
    url = f"/api/reports/generate/{inc_id}"
    assert (await client.post(url, headers=viewer.headers)).status_code == 403
    assert (await client.post(url, headers=op.headers)).status_code == 409  # still open
    assert (await client.post("/api/reports/generate/INC-9999", headers=op.headers)).status_code == 404
    await client.patch(f"/api/incidents/{inc_id}", json={"status": "resolved"}, headers=op.headers)
    r = await client.post(url, headers=op.headers)
    assert r.status_code == 200 and r.json()["outcome"] == "manual"
    assert "No automated investigation" in r.json()["summary"]