"""PyMuPDF text/table extraction with 300 DPI Tesseract OCR fallback."""

from __future__ import annotations

import io
from dataclasses import dataclass, field

import fitz
import pytesseract
from PIL import Image


@dataclass
class ExtractedBlock:
    """A text block on a single PDF page with PDF-space bounding box."""

    page: int
    text: str
    bbox: list[float]  # [x0, y0, x1, y1] in PDF points


@dataclass
class ExtractedTable:
    """A detected table on a single PDF page with cleaned headers and rows."""

    page: int
    headers: list[str]
    rows: list[list[str]]
    bbox: list[float]  # [x0, y0, x1, y1] in PDF points


@dataclass
class ExtractedPage:
    """All extracted blocks and tables for one 1-based PDF page."""

    page_number: int
    blocks: list[ExtractedBlock] = field(default_factory=list)
    tables: list[ExtractedTable] = field(default_factory=list)
    used_ocr: bool = False


def _clean_cell(value: object) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())


def _inside_any_rect(block_bbox: tuple[float, float, float, float], rects: list[fitz.Rect]) -> bool:
    """Return True if a block's center sits inside any detected table rectangle."""
    cx = (block_bbox[0] + block_bbox[2]) / 2.0
    cy = (block_bbox[1] + block_bbox[3]) / 2.0
    point = fitz.Point(cx, cy)
    return any(r.contains(point) for r in rects)


def _ocr_page(page: fitz.Page, page_number: int, dpi: int = 300) -> list[ExtractedBlock]:
    """Render an image-only page at 300 DPI and scale Tesseract word boxes to PDF points."""
    pix = page.get_pixmap(dpi=dpi)
    if pix.width <= 0 or pix.height <= 0:
        return []

    img = Image.open(io.BytesIO(pix.tobytes("png")))
    data = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)

    scale_x = page.rect.width / float(pix.width)
    scale_y = page.rect.height / float(pix.height)

    grouped: dict[tuple[int, int], list[tuple[str, list[float]]]] = {}
    n_items = len(data.get("text", []))
    for i in range(n_items):
        word = (data["text"][i] or "").strip()
        if not word:
            continue
        conf_raw = str(data.get("conf", ["-1"])[i])
        try:
            conf = float(conf_raw)
        except ValueError:
            conf = -1.0
        if conf < 0:
            continue

        x0 = float(data["left"][i]) * scale_x
        y0 = float(data["top"][i]) * scale_y
        x1 = (float(data["left"][i]) + float(data["width"][i])) * scale_x
        y1 = (float(data["top"][i]) + float(data["height"][i])) * scale_y
        key = (int(data["block_num"][i]), int(data["par_num"][i]))
        grouped.setdefault(key, []).append((word, [x0, y0, x1, y1]))

    blocks: list[ExtractedBlock] = []
    for _key, items in sorted(grouped.items()):
        text = " ".join(w for w, _ in items).strip()
        if not text:
            continue
        x0 = round(min(b[0] for _, b in items), 2)
        y0 = round(min(b[1] for _, b in items), 2)
        x1 = round(max(b[2] for _, b in items), 2)
        y1 = round(max(b[3] for _, b in items), 2)
        blocks.append(ExtractedBlock(page=page_number, text=text, bbox=[x0, y0, x1, y1]))
    return blocks


def extract_document(file_path: str) -> list[ExtractedPage]:
    """Extract per-page text blocks, tables, and OCR text from a PDF file."""
    try:
        doc = fitz.open(file_path)
    except Exception as exc:
        raise ValueError(f"Corrupt or unreadable PDF: {exc}") from exc

    try:
        if doc.page_count == 0:
            raise ValueError("PDF contains zero pages")

        pages: list[ExtractedPage] = []
        for idx in range(doc.page_count):
            page = doc.load_page(idx)
            page_no = idx + 1

            tables: list[ExtractedTable] = []
            table_rects: list[fitz.Rect] = []
            try:
                found = page.find_tables()
                for tab in found.tables:
                    raw_rows = tab.extract() or []
                    cleaned = [[_clean_cell(c) for c in row] for row in raw_rows]
                    cleaned = [r for r in cleaned if any(r)]
                    if len(cleaned) >= 2:
                        headers = cleaned[0]
                        data_rows = cleaned[1:]
                        bbox = [round(float(v), 2) for v in tab.bbox]
                        tables.append(
                            ExtractedTable(
                                page=page_no,
                                headers=headers,
                                rows=data_rows,
                                bbox=bbox,
                            )
                        )
                        table_rects.append(fitz.Rect(tab.bbox))
            except Exception:
                # Non-fatal if a specific page has malformed vector paths for table detection
                tables = []
                table_rects = []

            blocks: list[ExtractedBlock] = []
            raw_blocks = page.get_text("blocks") or []
            raw_blocks_sorted = sorted(raw_blocks, key=lambda b: (round(b[1], 1), round(b[0], 1)))
            for blk in raw_blocks_sorted:
                x0, y0, x1, y1, text, _bno, btype = blk
                if btype != 0:
                    continue
                cleaned_text = " ".join(str(text).split())
                if not cleaned_text:
                    continue
                if table_rects and _inside_any_rect((x0, y0, x1, y1), table_rects):
                    continue
                blocks.append(
                    ExtractedBlock(
                        page=page_no,
                        text=cleaned_text,
                        bbox=[round(float(x0), 2), round(float(y0), 2), round(float(x1), 2), round(float(y1), 2)],
                    )
                )

            used_ocr = False
            total_chars = sum(len(b.text) for b in blocks) + sum(
                len(cell) for t in tables for row in ([t.headers] + t.rows) for cell in row
            )
            if total_chars < 15:
                ocr_blocks = _ocr_page(page, page_no, dpi=300)
                if ocr_blocks:
                    blocks = ocr_blocks
                    used_ocr = True

            pages.append(
                ExtractedPage(
                    page_number=page_no,
                    blocks=blocks,
                    tables=tables,
                    used_ocr=used_ocr,
                )
            )
        return pages
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Failed while reading PDF pages: {exc}") from exc
    finally:
        doc.close()
