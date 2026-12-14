"""PDF rendering of an RCA report (reportlab, pure Python)."""

import io
import re
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.rca.builder import PREVENTION_NOTE, approval_text, meta_rows, verification_text

SAGE = colors.HexColor("#52796F")
INK = colors.HexColor("#252B2A")
MUTED = colors.HexColor("#777F7C")
BORDER = colors.HexColor("#E4E8E4")
TINT = colors.HexColor("#F0F2F0")
AMBER = colors.HexColor("#F4EBD3")
WIDTH = A4[0] - 36 * mm
_CTRL = re.compile(r"[\x00-\x1f\x7f]")


def _t(value) -> str:
    """Printable Latin-1 text: standard PDF fonts cannot draw other characters."""
    s = _CTRL.sub(" ", "" if value is None else str(value))
    return s.encode("latin-1", "replace").decode("latin-1")


def _p(value, style) -> Paragraph:
    return Paragraph(escape(_t(value)), style)


def _ts(value) -> str:
    return "n/a" if not value else _t(value)[:19].replace("T", " ") + " UTC"


def _styles() -> dict:
    base = getSampleStyleSheet()["BodyText"]
    body = ParagraphStyle("body", parent=base, fontName="Helvetica", fontSize=9.5, leading=13.5, textColor=INK)
    small = ParagraphStyle("small", parent=body, fontSize=8.5, leading=11.5)
    return {
        "body": body, "small": small,
        "muted": ParagraphStyle("muted", parent=small, textColor=MUTED),
        "muted_keep": ParagraphStyle("muted_keep", parent=small, textColor=MUTED, keepWithNext=1, spaceAfter=4),
        "bold": ParagraphStyle("bold", parent=small, fontName="Helvetica-Bold"),
        "th": ParagraphStyle("th", parent=small, fontName="Helvetica-Bold", textColor=colors.white),
        "h1": ParagraphStyle("h1", parent=body, fontName="Helvetica-Bold", fontSize=20, leading=24, spaceAfter=2),
        "h2": ParagraphStyle("h2", parent=body, fontName="Helvetica-Bold", fontSize=12, leading=16,
                             textColor=SAGE, spaceBefore=14, spaceAfter=5, keepWithNext=1),
    }


def _table(rows, widths, header=True) -> Table:
    t = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
    style = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
             ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
             ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), SAGE))
    t.setStyle(TableStyle(style))
    return t


def _banner(text, st, bg) -> Table:
    t = Table([[_p(text, st["small"])]], colWidths=[WIDTH])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), bg), ("LEFTPADDING", (0, 0), (-1, -1), 8),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 6),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    return t


def _footer(canvas, doc) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(MUTED)
    canvas.drawString(18 * mm, 10 * mm, "SRE-Autopilot: Root Cause Analysis report")
    canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {doc.page}")
    canvas.restoreState()


def render_pdf(d: dict) -> bytes:
    st = _styles()
    inc, outc, inv = d["incident"], d["outcome"], d["investigation"]
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                            bottomMargin=18 * mm, title=_t(f"RCA {inc.get('public_id') or ''}"),
                            author="SRE-Autopilot")
    S = []
    S += [_p("Root Cause Analysis", st["h1"]), _p(f"{inc.get('public_id') or ''}  {inc['title']}", st["body"]),
          Spacer(1, 8)]
    S.append(_table([[_p(k, st["bold"]), _p(v, st["small"])] for k, v in meta_rows(d)],
                    [45 * mm, WIDTH - 45 * mm], header=False))
    S += [Spacer(1, 8), _banner(f"Outcome: {outc['text']}", st, TINT),
          _p("Summary", st["h2"]), _p(d["summary"], st["body"])]
    if inc.get("description"):
        S += [Spacer(1, 4), _p(inc["description"], st["muted"])]

    S += [_p("Confirmed evidence", st["h2"]),
          _p("Observed by the platform: metrics, log lines and recorded actions.", st["muted_keep"])]
    rows = [[_p("ID", st["th"]), _p("Type", st["th"]), _p("Detail", st["th"])]]
    for e in d["evidence"]:
        kind = e.get("level") or e["kind"]
        extra = f"  (x{e['occurrences']})" if e.get("occurrences", 1) > 1 else ""
        rows.append([_p(e["id"], st["small"]), _p(kind, st["small"]), _p(e["text"] + extra, st["small"])])
    S.append(_table(rows, [14 * mm, 22 * mm, WIDTH - 36 * mm]))

    S += [_p("Hypotheses (not confirmed)", st["h2"]),
          _banner("Hypotheses are inferences drawn from the evidence above. They are not established facts.",
                  st, AMBER), Spacer(1, 4)]
    if not d["hypotheses"]:
        S.append(_p("No hypotheses: no automated investigation was recorded.", st["body"]))
    for h in d["hypotheses"]:
        S.append(_p(h["cause"], st["bold"]))
        S.append(_p(f"Confidence {h['confidence']:.0%} | {h['source']} | cites: "
                    f"{', '.join(h['evidence_ids']) or 'none'}", st["muted"]))
        if h.get("corroboration"):
            S.append(_p(h["corroboration"], st["small"]))
        S.append(Spacer(1, 4))
    for c in inv["caveats"]:
        S.append(_p(f"Caveat: {c}", st["muted"]))
    if inv["steps"]:
        S += [_p("Recommended investigation steps", st["h2"])] + [_p(f"- {s}", st["small"]) for s in inv["steps"]]
    if inv["mitigation"]:
        m = inv["mitigation"]
        S += [_p(f"Proposed mitigation ({m['engine']})", st["h2"]), _p(m["summary"], st["small"]),
              _p("Proposed actions: " + ", ".join(m["actions"]), st["muted"])]

    S.append(_p("Recovery actions", st["h2"]))
    if not d["recovery"]:
        S.append(_p("No recovery actions were executed.", st["body"]))
    else:
        rows = [[_p(x, st["th"]) for x in ("Step", "Action", "Status", "Approval", "Verification")]]
        for r in d["recovery"]:
            rows.append([_p(r.get("step_index", ""), st["small"]), _p(r["action"], st["small"]),
                         _p(r["status"], st["small"]), _p(approval_text(r), st["small"]),
                         _p(verification_text(r), st["small"])])
        S.append(_table(rows, [12 * mm, 42 * mm, 24 * mm, 40 * mm, WIDTH - 118 * mm]))

    S.append(_p("Timeline", st["h2"]))
    rows = [[_p("Time", st["th"]), _p("Event", st["th"])]]
    rows += [[_p(_ts(t["ts"]), st["small"]), _p(t["title"], st["small"])] for t in d["timeline"]]
    S.append(_table(rows, [38 * mm, WIDTH - 38 * mm]))

    S += [_p("Prevention recommendations", st["h2"]), _p(PREVENTION_NOTE, st["muted"]), Spacer(1, 3)]
    S += [_p(f"- {p}", st["small"]) for p in d["prevention"]]
    doc.build(S, onFirstPage=_footer, onLaterPages=_footer)
    return buf.getvalue()