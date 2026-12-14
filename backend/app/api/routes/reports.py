"""RCA report routes."""

import asyncio
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_permission
from app.api.routes.incidents import _find
from app.core.audit import write_audit
from app.database.models import Incident, RcaReport, User
from app.database.models.enums import ActorType, IncidentStatus
from app.database.session import get_session
from app.rca.builder import TERMINAL_STATUSES
from app.rca.pdf import render_pdf
from app.rca.service import ReportService
from app.schemas.reports import ReportOut, ReportSummaryOut

router = APIRouter(tags=["reports"])

_BASE = select(RcaReport, Incident).join(Incident, RcaReport.incident_id == Incident.id)


def get_report_service(request: Request) -> ReportService:
    svc = getattr(request.app.state, "reports", None)
    if svc is None:
        raise HTTPException(status_code=503, detail="Report service is not available")
    return svc


def _summary_fields(r: RcaReport, i: Incident) -> dict:
    outcome = (r.data or {}).get("outcome", {})
    return dict(
        id=r.id, incident_id=i.id, incident_public_id=i.public_id, title=i.title, service=i.service.name,
        severity=i.severity, incident_status=i.status, category=i.category, outcome=outcome.get("kind"),
        generated_at=r.updated_at, used_fallback=r.used_fallback,
        time_to_resolve_seconds=outcome.get("time_to_resolve_seconds"),
    )


def _full(r: RcaReport, i: Incident) -> ReportOut:
    return ReportOut(**_summary_fields(r, i), summary=r.summary, created_at=r.created_at,
                     data=r.data or {}, markdown=r.markdown)


async def _row(session: AsyncSession, *conds):
    row = (await session.execute(_BASE.where(*conds).execution_options(populate_existing=True))).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Report not found")
    return row


@router.get("/api/reports", response_model=list[ReportSummaryOut])
async def list_reports(
    response: Response,
    status: IncidentStatus | None = None,
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_permission("read:reports")),
    session: AsyncSession = Depends(get_session),
) -> list[ReportSummaryOut]:
    conds = []
    if status:
        conds.append(Incident.status == status.value)
    if q and q.strip():
        esc = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{esc}%"
        conds.append(Incident.title.ilike(pattern, escape="\\") | Incident.public_id.ilike(pattern, escape="\\"))
    total = await session.scalar(
        select(func.count()).select_from(RcaReport).join(Incident, RcaReport.incident_id == Incident.id).where(*conds))
    response.headers["X-Total-Count"] = str(total or 0)
    rows = (await session.execute(
        _BASE.where(*conds).order_by(RcaReport.updated_at.desc(), RcaReport.id.desc())
        .limit(limit).offset(offset))).all()
    return [ReportSummaryOut(**_summary_fields(r, i)) for r, i in rows]


@router.get("/api/reports/by-incident/{ident}", response_model=ReportOut)
async def report_for_incident(
    ident: str,
    _: User = Depends(require_permission("read:reports")),
    session: AsyncSession = Depends(get_session),
) -> ReportOut:
    incident = await _find(session, ident)
    r, i = await _row(session, RcaReport.incident_id == incident.id)
    return _full(r, i)


@router.get("/api/reports/{report_id}", response_model=ReportOut)
async def get_report(
    report_id: int,
    _: User = Depends(require_permission("read:reports")),
    session: AsyncSession = Depends(get_session),
) -> ReportOut:
    r, i = await _row(session, RcaReport.id == report_id)
    return _full(r, i)


@router.get("/api/reports/{report_id}/download")
async def download_report(
    report_id: int,
    fmt: Literal["pdf", "md"] = Query(default="pdf", alias="format"),
    user: User = Depends(require_permission("read:reports")),
    session: AsyncSession = Depends(get_session),
) -> Response:
    r, i = await _row(session, RcaReport.id == report_id)
    if not r.data:
        raise HTTPException(status_code=409, detail="Report data is not available; regenerate the report")
    name = f"RCA-{i.public_id or i.id}"
    if fmt == "pdf":
        body, media = await asyncio.to_thread(render_pdf, r.data), "application/pdf"
    else:
        body, media = (r.markdown or "").encode("utf-8"), "text/markdown; charset=utf-8"
    await write_audit(session, actor_type=ActorType.USER, actor_id=str(user.id), action="report.download",
                      entity_type="incident", entity_id=str(i.id), details={"report_id": r.id, "format": fmt})
    await session.commit()
    return Response(content=body, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="{name}.{fmt}"'})


@router.post("/api/reports/generate/{ident}", response_model=ReportOut)
async def generate_report(
    ident: str,
    _: User = Depends(require_permission("run:investigation")),
    session: AsyncSession = Depends(get_session),
    service: ReportService = Depends(get_report_service),
) -> ReportOut:
    incident = await _find(session, ident)
    if incident.status not in TERMINAL_STATUSES:
        raise HTTPException(status_code=409, detail="Reports are generated once an incident is resolved or escalated")
    report_id = await service.generate(incident.id)
    if report_id is None:
        raise HTTPException(status_code=409, detail="Report could not be generated")
    r, i = await _row(session, RcaReport.id == report_id)
    return _full(r, i)