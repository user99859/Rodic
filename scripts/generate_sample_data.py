"""Generate ~25 realistic fictional road-project PDFs and data/manifest.yaml.

Covers contract conditions, technical specifications with numbered clauses,
a quality manual with bordered tables, 6 amending circulars with effective dates,
8 sets of meeting minutes (some scoped to PKG-1 or PKG-2), and 2 image-only
scanned pages requiring OCR.
"""

from __future__ import annotations

import pathlib
from dataclasses import dataclass, field
from typing import Any

import fitz
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
PDF_DIR = ROOT / "data" / "sample_pdfs"
MANIFEST_PATH = ROOT / "data" / "manifest.yaml"

PAGE_W, PAGE_H = 595, 842  # A4 portrait in PDF points
MARGIN_X = 50
MARGIN_TOP = 55
MARGIN_BOTTOM = 55


@dataclass
class AmendmentMeta:
    target_doc_group_id: str
    target_clause: str
    effective_date: str
    change_summary: str


@dataclass
class DocSpec:
    filename: str
    doc_group_id: str
    title: str
    doc_type: str
    issue_date: str
    effective_date: str
    package: str  # "all", "PKG-1", or "PKG-2"
    pages: list[list[dict[str, Any]]] = field(default_factory=list)
    amendment: AmendmentMeta | None = None


def _draw_wrapped_text(
    page: fitz.Page,
    x: float,
    y: float,
    text: str,
    fontsize: float = 10.5,
    fontname: str = "helv",
    max_width: float = PAGE_W - 2 * MARGIN_X,
    line_height: float = 14.5,
) -> float:
    """Draw wrapped paragraph text and return the updated Y coordinate."""
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if fitz.get_text_length(candidate, fontname=fontname, fontsize=fontsize) <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)

    for line in lines:
        page.insert_text((x, y), line, fontname=fontname, fontsize=fontsize, color=(0.1, 0.1, 0.1))
        y += line_height
    return y


def _draw_table(
    page: fitz.Page,
    x: float,
    y: float,
    headers: list[str],
    rows: list[list[str]],
    col_widths: list[float],
) -> float:
    """Draw a bordered grid table so PyMuPDF find_tables() detects it reliably."""
    row_h = 24
    all_rows = [headers] + rows
    total_w = sum(col_widths)

    for r_idx, row in enumerate(all_rows):
        cur_x = x
        is_header = r_idx == 0
        for c_idx, cell in enumerate(row):
            w = col_widths[c_idx]
            rect = fitz.Rect(cur_x, y, cur_x + w, y + row_h)
            if is_header:
                page.draw_rect(rect, color=(0.2, 0.2, 0.2), fill=(0.90, 0.93, 0.98), width=0.8)
            else:
                page.draw_rect(rect, color=(0.3, 0.3, 0.3), width=0.6)
            page.insert_text(
                (cur_x + 5, y + 15),
                cell,
                fontname="hebo" if is_header else "helv",
                fontsize=8.5,
                color=(0.05, 0.05, 0.05),
            )
            cur_x += w
        y += row_h
    page.draw_line((x, y), (x + total_w, y), color=(0.2, 0.2, 0.2), width=0.8)
    return y + 12


def _make_scanned_page_png(title: str, paragraphs: list[str]) -> bytes:
    """Render a temporary page to a 300 DPI PNG so the target page has zero text layer."""
    tmp_doc = fitz.open()
    tmp_page = tmp_doc.new_page(width=PAGE_W, height=PAGE_H)
    y = 80.0
    tmp_page.insert_text((60, y), title, fontname="hebo", fontsize=16, color=(0, 0, 0))
    y += 32
    for para in paragraphs:
        y = _draw_wrapped_text(
            tmp_page,
            60,
            y,
            para,
            fontsize=12.5,
            max_width=PAGE_W - 120,
            line_height=19,
        )
        y += 14
    pix = tmp_page.get_pixmap(dpi=300)
    png_bytes = pix.tobytes("png")
    tmp_doc.close()
    return png_bytes


def _render_pdf(spec: DocSpec, out_path: pathlib.Path) -> None:
    """Create a PDF file on disk from a DocSpec definition."""
    doc = fitz.open()
    for page_idx, blocks in enumerate(spec.pages, start=1):
        page = doc.new_page(width=PAGE_W, height=PAGE_H)
        if len(blocks) == 1 and blocks[0].get("type") == "scanned":
            png_bytes = _make_scanned_page_png(blocks[0]["title"], blocks[0]["paragraphs"])
            page.insert_image(fitz.Rect(0, 0, PAGE_W, PAGE_H), stream=png_bytes)
            continue

        # Header banner
        page.insert_text(
            (MARGIN_X, 32),
            f"{spec.title} | Page {page_idx}",
            fontname="helv",
            fontsize=8.5,
            color=(0.45, 0.45, 0.45),
        )
        y = MARGIN_TOP
        for block in blocks:
            btype = block["type"]
            if btype == "heading":
                page.insert_text(
                    (MARGIN_X, y),
                    block["text"],
                    fontname="hebo",
                    fontsize=12.5,
                    color=(0.05, 0.15, 0.35),
                )
                y += 20
            elif btype == "paragraph":
                y = _draw_wrapped_text(page, MARGIN_X, y, block["text"])
                y += 10
            elif btype == "table":
                y = _draw_table(
                    page,
                    MARGIN_X,
                    y,
                    block["headers"],
                    block["rows"],
                    block["col_widths"],
                )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out_path)
    doc.close()


def _build_doc_specs() -> list[DocSpec]:
    """Return the 25 fictional road-project PDF definitions."""
    specs: list[DocSpec] = []

    # 1. Contract Conditions (6 pages with rich numbered clauses)
    specs.append(
        DocSpec(
            filename="01_contract_conditions.pdf",
            doc_group_id="grp-contract-01",
            title="Conditions of Contract - National Highway Project",
            doc_type="contract",
            issue_date="2025-01-05",
            effective_date="2025-01-15",
            package="all",
            pages=[
                [
                    {"type": "heading", "text": "1.1 Definitions and Interpretation"},
                    {
                        "type": "paragraph",
                        "text": (
                            "1.1.1 Contract Definitions: In these Conditions of Contract, 'Employer' means the "
                            "Highway Development Authority, 'Engineer' means the Authority's Engineer appointed "
                            "for supervision of Packages PKG-1 and PKG-2, and 'Contractor' means the civil works "
                            "firm executing the respective road package. Chainage references follow km+m notation "
                            "from Project Start 0+000 to Project End 40+000."
                        ),
                    },
                    {"type": "heading", "text": "4.2.1 Contractor Quality Assurance Plan"},
                    {
                        "type": "paragraph",
                        "text": (
                            "4.2.1 Quality Assurance Submission: Within 28 days of the Commencement Date, the "
                            "Contractor shall submit a comprehensive Quality Assurance Plan covering field testing, "
                            "laboratory calibration, and Request for Inspection (RFI) sign-off workflows prior to "
                            "covering any completed pavement layer."
                        ),
                    },
                ],
                [
                    {"type": "heading", "text": "8.4.2 Extension of Time and Delay Notice"},
                    {
                        "type": "paragraph",
                        "text": (
                            "8.4.2 Notice of Delay: If the Contractor considers that an event entitles them to an "
                            "Extension of Time (EOT), written notice specifying the cause, affected chainage, and "
                            "supporting baseline schedule impact shall be delivered to the Engineer within 21 days "
                            "after the Contractor became aware of the event."
                        ),
                    },
                    {"type": "heading", "text": "10.3.1 Defect Liability Period"},
                    {
                        "type": "paragraph",
                        "text": (
                            "10.3.1 Duration of Defect Liability: The Defect Liability Period (DLP) for flexible "
                            "and rigid pavement works shall be 365 days from the date stated in the Taking-Over "
                            "Certificate for the whole of the Works or the relevant Section."
                        ),
                    },
                ],
                [
                    {"type": "heading", "text": "13.3 Retention Money"},
                    {
                        "type": "paragraph",
                        "text": (
                            "13.3 Retention Money Deduction and Release: Five percent (5%) of each Interim Payment "
                            "Certificate (IPC) shall be deducted as Retention Money up to a maximum limit of 5% of "
                            "the Accepted Contract Amount. Upon issue of the Taking-Over Certificate, the first half "
                            "(50%) of the Retention Money shall be certified for release. The remaining second half "
                            "(50%) shall be released within 14 days after the issue of the Defect Liability Certificate."
                        ),
                    },
                ],
                [
                    {"type": "heading", "text": "14.6.2 Interim Payment Processing"},
                    {
                        "type": "paragraph",
                        "text": (
                            "14.6.2 Payment Timeline: The Engineer shall verify and certify each monthly IPC within "
                            "14 working days of receipt of complete measurement sheets and approved RFIs, and the "
                            "Employer shall disburse certified payment within 28 calendar days thereafter."
                        ),
                    },
                    {"type": "heading", "text": "15.2.1 Price Adjustment Formula"},
                    {
                        "type": "paragraph",
                        "text": (
                            "15.2.1 Escalation Indices: Price adjustment for bitumen, cement, reinforcement steel, "
                            "and high-speed diesel shall be computed monthly using Wholesale Price Index (WPI) "
                            "figures published by the Office of the Economic Adviser, anchored to base indices 28 days "
                            "prior to the bid submission deadline."
                        ),
                    },
                ],
                [
                    {"type": "heading", "text": "17.1 Force Majeure Events"},
                    {
                        "type": "paragraph",
                        "text": (
                            "17.1 Force Majeure Scope: Exceptional weather events exceeding a 1-in-50-year return "
                            "period, earthquakes, war, or statutory lockdowns that prevent execution along the site "
                            "shall qualify as Force Majeure provided notice is issued within 14 days."
                        ),
                    },
                    {"type": "heading", "text": "20.2.1 Dispute Resolution Board"},
                    {
                        "type": "paragraph",
                        "text": (
                            "20.2.1 Adjudication: Any unresolved claim exceeding INR 50 lakh shall be referred first "
                            "to the three-member Dispute Avoidance and Adjudication Board (DAAB), which shall issue a "
                            "reasoned decision within 84 days of reference."
                        ),
                    },
                ],
            ],
        )
    )

    # 2. Technical Specifications (7 pages with detailed pavement & concrete clauses)
    specs.append(
        DocSpec(
            filename="02_technical_specifications.pdf",
            doc_group_id="grp-spec-01",
            title="Technical Specifications for Highway Construction",
            doc_type="spec",
            issue_date="2025-01-10",
            effective_date="2025-01-15",
            package="all",
            pages=[
                [
                    {"type": "heading", "text": "3.1.2 Embankment Construction and Compaction"},
                    {
                        "type": "paragraph",
                        "text": (
                            "3.1.2 Embankment Fill: Selected earth free from organic matter, roots, and expansive "
                            "clay (liquid limit <= 50%, plasticity index <= 25%) shall be placed in horizontal layers "
                            "not exceeding 250 mm compacted thickness and compacted to at least 95% of Maximum Dry "
                            "Density (MDD) as determined by heavy compaction test IS:2720 Part 8."
                        ),
                    },
                    {"type": "heading", "text": "3.4.1 Subgrade Strength and Compaction"},
                    {
                        "type": "paragraph",
                        "text": (
                            "3.4.1 Subgrade Top 500 mm: Soil used in the top 500 mm subgrade layer shall achieve a "
                            "minimum soaked California Bearing Ratio (CBR) of 8% after 4 days soaking at 97% of MDD. "
                            "Compaction moisture content shall be maintained within OMC -2% to OMC +1%."
                        ),
                    },
                ],
                [
                    {"type": "heading", "text": "4.1.1 Granular Sub-Base (GSB) Materials"},
                    {
                        "type": "paragraph",
                        "text": (
                            "4.1.1 GSB Grading and Quality: Granular Sub-Base shall conform to Grading V or VI of "
                            "MoRTH Section 401. Aggregate Impact Value (AIV) shall not exceed 40%, and the fraction "
                            "passing 425 micron sieve shall have liquid limit <= 25% and plasticity index <= 6%."
                        ),
                    },
                    {"type": "heading", "text": "4.12.3 Wet Mix Macadam (WMM) Compaction"},
                    {
                        "type": "paragraph",
                        "text": (
                            "4.12.3 WMM Compaction Requirements: Wet Mix Macadam shall be spread uniformly by a "
                            "hydrostatic paver finisher and compacted using a smooth wheeled vibratory roller to a "
                            "minimum dry density of 98% of the Maximum Dry Density (MDD). The compacted thickness of "
                            "a single WMM lift shall not exceed 200 mm, and moisture content at compaction shall stay "
                            "within OMC +/- 1%."
                        ),
                    },
                ],
                [
                    {"type": "heading", "text": "5.1.1 Prime Coat and Tack Coat"},
                    {
                        "type": "paragraph",
                        "text": (
                            "5.1.1 Bituminous Emulsion Application: Over prepared WMM surface, slow-setting cationic "
                            "bitumen emulsion SS-1 shall be applied as prime coat at 0.70 to 1.00 kg/m2 and cured for "
                            "at least 24 hours before laying tack coat RS-1 at 0.20 to 0.25 kg/m2."
                        ),
                    },
                    {"type": "heading", "text": "5.3.2 Dense Bituminous Macadam (DBM)"},
                    {
                        "type": "paragraph",
                        "text": (
                            "5.3.2 DBM Mix and Binder: Dense Bituminous Macadam shall be produced in a hot-mix plant "
                            "using paving bitumen grade VG-30 with minimum binder content 4.5% by weight of total mix. "
                            "Mixing temperature shall be between 150 C and 165 C, laying temperature not below 135 C, "
                            "and field compaction at least 98% of laboratory Marshall bulk density."
                        ),
                    },
                ],
                [
                    {"type": "heading", "text": "5.6.4 Bituminous Concrete (BC) Wearing Course"},
                    {
                        "type": "paragraph",
                        "text": (
                            "5.6.4 Surface Tolerance and Roughness: Completed Bituminous Concrete surface shall not "
                            "deviate by more than 3 mm when checked with a 3-meter straightedge longitudinally or "
                            "transversely. International Roughness Index (IRI) measured by laser profilometer shall "
                            "not exceed 1,800 mm/km."
                        ),
                    },
                    {"type": "heading", "text": "6.2.1 Structural Concrete Curing (M40 Grade)"},
                    {
                        "type": "paragraph",
                        "text": (
                            "6.2.1 Concrete Curing Period: All structural concrete elements of grade M40 for bridges "
                            "and culverts shall be kept continuously moist using wet hessian burlap or ponding for a "
                            "minimum period of 14 days from the date of casting."
                        ),
                    },
                ],
                [
                    {"type": "heading", "text": "7.1.5 Box Culvert Backfill"},
                    {
                        "type": "paragraph",
                        "text": (
                            "7.1.5 Filter Media and Backfill: Behind box culvert abutments and wing walls, 600 mm "
                            "thick granular filter media shall be placed concurrently with selected granular backfill "
                            "compacted in 150 mm lifts using plate compactors to 95% MDD."
                        ),
                    },
                    {"type": "heading", "text": "9.2.1 Road Markings and Thermoplastic Paint"},
                    {
                        "type": "paragraph",
                        "text": (
                            "9.2.1 Retroreflectivity: Hot-applied thermoplastic road markings shall be laid to 2.5 mm "
                            "minimum dry film thickness with drop-on glass beads achieving initial retroreflectivity "
                            "of at least 250 mcd/m2/lux."
                        ),
                    },
                ],
            ],
        )
    )

    # 3. Quality Manual (4 pages with 4 bordered tables)
    specs.append(
        DocSpec(
            filename="03_quality_manual.pdf",
            doc_group_id="grp-qm-01",
            title="Project Quality Control Manual",
            doc_type="quality_manual",
            issue_date="2025-01-12",
            effective_date="2025-01-20",
            package="all",
            pages=[
                [
                    {"type": "heading", "text": "2.1 Quality Control Test Frequency per Layer"},
                    {
                        "type": "paragraph",
                        "text": (
                            "Table 2.1 defines the mandatory minimum field and laboratory test frequencies for each "
                            "roadway pavement layer across all contract packages."
                        ),
                    },
                    {
                        "type": "table",
                        "headers": ["Layer", "Test Name", "Frequency", "Acceptance Criteria"],
                        "rows": [
                            ["Embankment", "Field Dry Density", "1 test per 3000 m2", ">= 95% MDD"],
                            ["Subgrade", "Field Dry Density", "1 test per 2000 m2", ">= 97% MDD"],
                            ["GSB", "Gradation & PI", "1 test per 400 m3", "LL <= 25%, PI <= 6%"],
                            ["WMM", "Field Dry Density", "1 test per 1000 m2", ">= 98% MDD (check circulars)"],
                            ["DBM", "Core Density & Binder", "1 core per 700 m2", ">= 98% Marshall density"],
                            ["BC", "Core Density & Thickness", "1 core per 700 m2", "Thickness >= design -3mm"],
                        ],
                        "col_widths": [80, 130, 130, 155],
                    },
                ],
                [
                    {"type": "heading", "text": "2.2 Compaction Equipment Requirements"},
                    {
                        "type": "paragraph",
                        "text": (
                            "Table 2.2 lists minimum static weight and roller pass counts established during field "
                            "compaction trials."
                        ),
                    },
                    {
                        "type": "table",
                        "headers": ["Layer", "Roller Type", "Min Weight", "Min Passes"],
                        "rows": [
                            ["Embankment", "Padfoot Vibratory", "10 Tonnes", "6 passes"],
                            ["Subgrade", "Smooth Vibratory", "10 Tonnes", "6 passes"],
                            ["GSB", "Smooth Vibratory", "8-10 Tonnes", "8 passes"],
                            ["WMM", "Smooth Vibratory", "10 Tonnes", "8 passes"],
                            ["DBM", "Tandem + Pneumatic", "8-10 Tonnes", "7 passes"],
                            ["BC", "Tandem Vibratory", "8-9 Tonnes", "6 passes"],
                        ],
                        "col_widths": [90, 145, 120, 140],
                    },
                ],
                [
                    {"type": "heading", "text": "3.1 Structural Concrete Mix Acceptance"},
                    {
                        "type": "table",
                        "headers": ["Grade", "Min Cement kg/m3", "Max w/c Ratio", "28-Day MPa", "Cube Frequency"],
                        "rows": [
                            ["M25", "320", "0.48", "25 MPa", "1 set per 30 m3"],
                            ["M35", "360", "0.45", "35 MPa", "1 set per 20 m3"],
                            ["M40", "400", "0.42", "40 MPa", "1 set per 15 m3"],
                            ["M50", "430", "0.38", "50 MPa", "1 set per 15 m3"],
                        ],
                        "col_widths": [65, 110, 95, 95, 130],
                    },
                ],
                [
                    {"type": "heading", "text": "4.1 Bituminous Mix Design Criteria"},
                    {
                        "type": "table",
                        "headers": ["Layer", "Binder Grade", "Air Voids %", "Min VMA %", "Marshall Stability"],
                        "rows": [
                            ["DBM", "VG-30 (check circ.)", "3.0 - 5.0%", "12%", ">= 9.0 kN"],
                            ["BC", "VG-40 / PMB-40", "3.0 - 4.5%", "14%", ">= 12.0 kN"],
                        ],
                        "col_widths": [75, 130, 95, 90, 105],
                    },
                ],
            ],
        )
    )

    # 4-9. Six Circulars (each amending a named clause from an effective date)
    circulars_data = [
        (
            "04_circular_01_wmm_compaction.pdf",
            "grp-circ-01",
            "Circular No. 01/2025 - Amendment to Clause 4.12.3 (WMM Density)",
            "2025-03-20",
            "2025-04-01",
            "grp-spec-01",
            "4.12.3",
            "Raised WMM compaction requirement from 98% to 98.5% MDD with nuclear gauge check every 250 m2.",
            (
                "CIRCULAR NO. 01/2025 (Effective 01 April 2025): In partial modification of Technical "
                "Specifications Clause 4.12.3, the minimum required field dry density for Wet Mix Macadam (WMM) "
                "is hereby increased from 98% to 98.5% of Maximum Dry Density (MDD). In addition to sand "
                "replacement checks, nuclear density gauge verification shall be performed every 250 m2."
            ),
        ),
        (
            "05_circular_02_wmm_compaction_rev.pdf",
            "grp-circ-02",
            "Circular No. 02/2025 - Revised Amendment to Clause 4.12.3 (WMM Lift Thickness)",
            "2025-06-15",
            "2025-07-01",
            "grp-spec-01",
            "4.12.3",
            "Maintains 98.5% MDD and reduces max WMM lift thickness from 200 mm to 175 mm.",
            (
                "CIRCULAR NO. 02/2025 (Effective 01 July 2025): Superseding Circular No. 01/2025 on Technical "
                "Specifications Clause 4.12.3, the minimum WMM field dry density remains 98.5% of MDD, and the "
                "maximum compacted lift thickness of a single WMM layer is reduced from 200 mm to 175 mm. "
                "Compaction shall use a vibratory roller of minimum 10 tonnes static weight."
            ),
        ),
        (
            "06_circular_03_dbm_binder.pdf",
            "grp-circ-03",
            "Circular No. 03/2025 - Amendment to Clause 5.3.2 (DBM Binder Grade)",
            "2025-05-01",
            "2025-05-15",
            "grp-spec-01",
            "5.3.2",
            "Upgrades DBM binder grade from VG-30 to VG-40 and raises minimum laying temperature to 145 C.",
            (
                "CIRCULAR NO. 03/2025 (Effective 15 May 2025): Amending Technical Specifications Clause 5.3.2, "
                "all Dense Bituminous Macadam (DBM) mixes on main carriageway stretches shall use paving bitumen "
                "grade VG-40 instead of VG-30. Minimum laying temperature behind the paver screed is raised from "
                "135 C to 145 C."
            ),
        ),
        (
            "07_circular_04_retention_release.pdf",
            "grp-circ-04",
            "Circular No. 04/2025 - Amendment to Clause 13.3 (Retention Release)",
            "2025-05-20",
            "2025-06-01",
            "grp-contract-01",
            "13.3",
            "Extends second-half retention release window from 14 days to 28 days and permits BG substitution.",
            (
                "CIRCULAR NO. 04/2025 (Effective 01 June 2025): Amending Conditions of Contract Clause 13.3, "
                "the second half (50%) of Retention Money shall be released within 28 days (previously 14 days) "
                "after issue of the Defect Liability Certificate. The Contractor may substitute cash retention "
                "above 2.5% with an unconditional Bank Guarantee valid through DLP + 60 days."
            ),
        ),
        (
            "08_circular_05_curing_period.pdf",
            "grp-circ-05",
            "Circular No. 05/2025 - Amendment to Clause 6.2.1 (M40 Concrete Curing)",
            "2025-07-20",
            "2025-08-01",
            "grp-spec-01",
            "6.2.1",
            "Allows 10-day wet curing (down from 14 days) when ASTM C309 curing compound is applied.",
            (
                "CIRCULAR NO. 05/2025 (Effective 01 August 2025): Amending Technical Specifications Clause 6.2.1, "
                "the mandatory wet-hessian curing duration for M40 structural concrete may be reduced from 14 days "
                "to 10 days provided an approved ASTM C309 white-pigmented curing compound is applied immediately "
                "after initial set."
            ),
        ),
        (
            "09_circular_06_subgrade_cbr.pdf",
            "grp-circ-06",
            "Circular No. 06/2025 - Amendment to Clause 3.4.1 (Subgrade CBR)",
            "2025-09-01",
            "2025-09-15",
            "grp-spec-01",
            "3.4.1",
            "Raises minimum 4-day soaked CBR for top 500 mm subgrade from 8% to 10%.",
            (
                "CIRCULAR NO. 06/2025 (Effective 15 September 2025): Amending Technical Specifications Clause 3.4.1, "
                "the minimum 4-day soaked California Bearing Ratio (CBR) for the top 500 mm subgrade layer is "
                "increased from 8% to 10% across all heavy-axle highway packages."
            ),
        ),
    ]

    for fname, gid, title, idate, edate, tgt_gid, tgt_clause, summary, body in circulars_data:
        specs.append(
            DocSpec(
                filename=fname,
                doc_group_id=gid,
                title=title,
                doc_type="circular",
                issue_date=idate,
                effective_date=edate,
                package="all",
                pages=[
                    [
                        {"type": "heading", "text": title},
                        {"type": "paragraph", "text": f"Target Clause: {tgt_clause} | Effective Date: {edate}"},
                        {"type": "paragraph", "text": body},
                    ]
                ],
                amendment=AmendmentMeta(
                    target_doc_group_id=tgt_gid,
                    target_clause=tgt_clause,
                    effective_date=edate,
                    change_summary=summary,
                ),
            )
        )

    # 10-17. Eight sets of Meeting Minutes (mix of all, PKG-1, PKG-2)
    minutes_data = [
        (
            "10_mom_01_kickoff_all.pdf",
            "grp-mom-01",
            "Minutes of Project Kickoff Meeting (All Packages)",
            "2025-02-01",
            "all",
            "Kickoff Meeting Summary: All packages (PKG-1 and PKG-2) shall submit weekly RFI progress logs every "
            "Saturday by 17:00 IST. Site laboratories shall maintain calibration certificates in the document portal.",
        ),
        (
            "11_mom_02_pkg1_drainage.pdf",
            "grp-mom-02",
            "Minutes of Package 1 Drainage Review Meeting",
            "2025-03-10",
            "PKG-1",
            "PKG-1 Drainage Resolution: Box culvert C-12 at Chainage 4+650 in Package 1 shall have invert level "
            "lowered by 150 mm to tie into the existing agricultural outfall. Submersible dewatering pumps of 25 HP "
            "capacity shall remain standby at Km 4+500 to 9+500 during monsoon.",
        ),
        (
            "12_mom_03_pkg2_land_utility.pdf",
            "grp-mom-03",
            "Minutes of Package 2 Utility Shifting Meeting",
            "2025-04-18",
            "PKG-2",
            "PKG-2 Restricted Action Item: Relocation of the 11 kV overhead power feeder at Chainage 14+200 in "
            "Package 2 is awarded to M/s Apex Power Contractors for an agreed lump-sum budget of INR 42.5 lakh. "
            "Shutdown permit and pole erection must conclude by 20 October 2025.",
        ),
        (
            "13_mom_04_pkg1_quarry.pdf",
            "grp-mom-04",
            "Minutes of Package 1 Aggregate Quarry Approval",
            "2025-05-05",
            "PKG-1",
            "PKG-1 Quarry Approval: Coarse aggregate from Khandala Basalt Quarry (Survey No. 118) is approved for "
            "GSB and WMM works in Package 1 after recording Aggregate Impact Value of 16.5% and Los Angeles "
            "Abrasion Value of 19.2%.",
        ),
        (
            "14_mom_05_pkg2_rob_pier.pdf",
            "grp-mom-05",
            "Minutes of Package 2 ROB Pier P4 Load Test",
            "2025-06-12",
            "PKG-2",
            "PKG-2 Structural Review: Initial vertical static pile load test on Pier P4 of the Package 2 Railway "
            "Over-Bridge (Chainage 18+750) achieved full test load of 450 MT with net elastic settlement of 4.2 mm, "
            "well below the 12 mm permissible limit.",
        ),
        (
            "15_mom_06_safety_all.pdf",
            "grp-mom-06",
            "Minutes of Monthly Joint Safety Review (All Packages)",
            "2025-07-08",
            "all",
            "Joint Safety Directive: Jersey crash barriers with solar-powered amber blinkers spaced every 15 meters "
            "are mandatory along all active diversion stretches in both PKG-1 and PKG-2.",
        ),
        (
            "16_mom_07_pkg1_batching.pdf",
            "grp-mom-07",
            "Minutes of Package 1 Hot-Mix Plant Calibration",
            "2025-08-14",
            "PKG-1",
            "PKG-1 Plant Calibration: Batch-type hot-mix plant (160 TPH) installed at Km 6+800 camp for Package 1 "
            "passed weigh-bridge and bitumen flow-meter calibration within +/- 0.5% tolerance.",
        ),
        (
            "17_mom_08_pkg2_embankment.pdf",
            "grp-mom-08",
            "Minutes of Package 2 Fly-Ash Embankment Trial",
            "2025-09-02",
            "PKG-2",
            "PKG-2 Trial Stretch: A 1.2 km trial embankment using pond ash from Thermal Unit-3 between Chainage "
            "16+000 and 17+200 in Package 2 achieved 96.4% MDD with 1.5 m soil cover on side slopes.",
        ),
    ]

    for fname, gid, title, ddate, pkg, body in minutes_data:
        specs.append(
            DocSpec(
                filename=fname,
                doc_group_id=gid,
                title=title,
                doc_type="minutes",
                issue_date=ddate,
                effective_date=ddate,
                package=pkg,
                pages=[
                    [
                        {"type": "heading", "text": title},
                        {"type": "paragraph", "text": f"Date: {ddate} | Scope: {pkg}"},
                        {"type": "paragraph", "text": body},
                    ]
                ],
            )
        )

    # 18-19. Two Scanned Image-Only Documents (no text layer -> require OCR)
    specs.append(
        DocSpec(
            filename="18_scanned_geotech_appendix.pdf",
            doc_group_id="grp-scan-01",
            title="Geotechnical Field Log Appendix B (Scanned)",
            doc_type="other",
            issue_date="2025-02-15",
            effective_date="2025-02-15",
            package="all",
            pages=[
                [
                    {"type": "heading", "text": "Geotechnical Investigation Summary"},
                    {
                        "type": "paragraph",
                        "text": (
                            "Page 1 provides digital overview metadata. Detailed borehole BH-07 rock-core logging "
                            "sheet was scanned from site field books on Page 2."
                        ),
                    },
                ],
                [
                    {
                        "type": "scanned",
                        "title": "APPENDIX B - SCANNED FIELD LOG (BH-07)",
                        "paragraphs": [
                            "Borehole ID: BH-07 | Location: Chainage 11+400 (Main Carriageway).",
                            "Strata Log: Hard basalt bedrock encountered at 6.8 meters depth below ground level.",
                            "Core Recovery: 91% | Rock Quality Designation (RQD): 78%.",
                            "Recommended Safe Bearing Capacity for Pier Foundation: 420 kPa.",
                        ],
                    }
                ],
            ],
        )
    )

    specs.append(
        DocSpec(
            filename="19_scanned_lab_calibration.pdf",
            doc_group_id="grp-scan-02",
            title="NABL Site Lab Calibration Certificate (Scanned)",
            doc_type="quality_manual",
            issue_date="2025-03-12",
            effective_date="2025-03-12",
            package="all",
            pages=[
                [
                    {
                        "type": "scanned",
                        "title": "NABL CALIBRATION CERTIFICATE NO. LAB-2025-889",
                        "paragraphs": [
                            "Equipment: Digital Compression Testing Machine (2000 kN Capacity) at Site Lab-1.",
                            "Calibration Date: 12 March 2025 | Next Calibration Due: 11 March 2026.",
                            "Observed Load Accuracy: Maximum permissible error +/- 1.0 percent across 200-1800 kN.",
                            "Certified By: Metrology Calibration Services Pvt. Ltd.",
                        ],
                    }
                ]
            ],
        )
    )

    # 20-25. Six additional project manuals/specs to reach 25 PDFs
    extra_docs = [
        (
            "20_safety_manual.pdf",
            "grp-extra-01",
            "Highway Construction Site Safety Manual",
            "other",
            "2025-01-18",
            "5.1 Personal Protective Equipment",
            "All personnel inside active highway work zones shall wear EN ISO 20471 Class-3 high-visibility "
            "vests, IS:2925 safety helmets, and steel-toe boots. Confined-space entry into deep culvert "
            "chambers requires gas-detector clearance and a dedicated standby attendant.",
        ),
        (
            "21_traffic_management_plan.pdf",
            "grp-extra-02",
            "Work Zone Traffic Management Plan",
            "other",
            "2025-01-22",
            "3.2 Diversion Lane Widths",
            "Temporary two-lane traffic diversions shall maintain a minimum paved carriageway width of 7.0 m "
            "with 1.5 m earthen shoulders and advance warning signage placed at 500 m, 300 m, and 100 m "
            "upstream of the taper.",
        ),
        (
            "22_environmental_management_plan.pdf",
            "grp-extra-03",
            "Environmental Management and Dust Control Plan",
            "other",
            "2025-01-25",
            "4.4 Haul Road Dust Suppression",
            "Water tankers shall sprinkle unpaved haul roads and stockpiles at least three times daily during "
            "dry weather so ambient PM10 concentration at nearby habitations stays below 100 ug/m3.",
        ),
        (
            "23_drainage_design_basis.pdf",
            "grp-extra-04",
            "Stormwater Drainage Design Basis Report",
            "spec",
            "2025-01-28",
            "2.3 Longitudinal Drain Sizing",
            "Lined trapezoidal roadside drains shall be designed for a 25-year storm return period with "
            "minimum longitudinal bed slope of 0.30% and Manning roughness coefficient n = 0.015.",
        ),
        (
            "24_bridge_structures_manual.pdf",
            "grp-extra-05",
            "Minor Bridges and Culverts Construction Manual",
            "spec",
            "2025-02-02",
            "6.5.1 Elastomeric Bearing Installation",
            "Elastomeric bearings shall be set on level non-shrink epoxy mortar pedestals with horizontal "
            "tolerance within 2 mm and verified against thermal movement range -5 C to +50 C.",
        ),
        (
            "25_maintenance_operations_manual.pdf",
            "grp-extra-06",
            "Routine Highway Maintenance Manual",
            "other",
            "2025-02-06",
            "7.3 Pothole Repair SLA",
            "Any pavement pothole exceeding 150 mm diameter or 25 mm depth discovered during routine patrol "
            "shall be patched with cold-mix or hot-mix asphalt within 48 hours of logging.",
        ),
    ]

    for fname, gid, title, dtype, ddate, heading, body in extra_docs:
        specs.append(
            DocSpec(
                filename=fname,
                doc_group_id=gid,
                title=title,
                doc_type=dtype,
                issue_date=ddate,
                effective_date=ddate,
                package="all",
                pages=[
                    [
                        {"type": "heading", "text": heading},
                        {"type": "paragraph", "text": body},
                    ]
                ],
            )
        )

    return specs


def generate_all() -> None:
    """Create all 25 PDFs under data/sample_pdfs/ and write data/manifest.yaml."""
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    specs = _build_doc_specs()
    manifest_entries: list[dict[str, Any]] = []

    for spec in specs:
        out_path = PDF_DIR / spec.filename
        _render_pdf(spec, out_path)
        entry: dict[str, Any] = {
            "filename": spec.filename,
            "doc_group_id": spec.doc_group_id,
            "title": spec.title,
            "doc_type": spec.doc_type,
            "issue_date": spec.issue_date,
            "effective_date": spec.effective_date,
            "package": spec.package,
        }
        if spec.amendment is not None:
            entry["amendment"] = {
                "target_doc_group_id": spec.amendment.target_doc_group_id,
                "target_clause": spec.amendment.target_clause,
                "effective_date": spec.amendment.effective_date,
                "change_summary": spec.amendment.change_summary,
            }
        manifest_entries.append(entry)

    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(
        yaml.safe_dump({"documents": manifest_entries}, sort_keys=False),
        encoding="utf-8",
    )
    print(f"Generated {len(specs)} PDFs in {PDF_DIR} and wrote {MANIFEST_PATH}")


if __name__ == "__main__":
    generate_all()
