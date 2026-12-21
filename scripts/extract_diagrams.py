"""Extract the diagrams embedded in the milestone workbooks into docs/.

    python scripts/extract_diagrams.py --list            # every picture: sheet, row, media
    python scripts/extract_diagrams.py                   # write the files named in DIAGRAMS

An .xlsx is a zip. Each sheet's drawing XML anchors a picture to a cell, and the
picture itself sits in xl/media. A picture is identified here by the sheet it is on
and the row its top-left corner is anchored to, never by its media file name, because
openpyxl renumbers xl/media/imageN every time a workbook is saved.

An existing file in docs/ is never overwritten with different bytes unless --force is
given. Two known cases differ on purpose: EET_lot_trace_milestones.png has the same
pixels as the workbook copy and only a different PNG encoding, and AI_kpi_tree.png in
docs/ is the 2128x1296 original of the 1349x822 copy the BI workbook embeds.

The Milestone 5 workbooks are submitted separately and are not kept in the repo, so their
diagrams are skipped when the workbook is absent.
"""
from __future__ import annotations

import argparse
import hashlib
import posixpath
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

M4_DWH, M4_BI = "Milestone.4.EET.DWH.Final.1Excel.xlsx", "Milestone.4.EET.BI.Final.1Excel.xlsx"
M5_DWH, M5_BI = "Milestone.5.AI.DWH.Final.2Excel.xlsx", "Milestone.5.AI.BI.Final.2Excel.xlsx"

# output name -> (workbook, sheet, anchor row 1-based)
DIAGRAMS = {
    "SDI_star_schema.png": (M4_DWH, "Star.Schema", 5),                 # Phase 1
    "IER_star_schema.png": (M4_DWH, "Star.Schema", 52),                # Phase 2
    "EET_star_schema.png": (M4_DWH, "Star.Schema", 105),               # Phase 3
    "EET_lot_trace_milestones.png": (M4_DWH, "Star.Schema", 155),      # Phase 3
    "EET_kpi_tree.png": (M4_BI, "BI.Dynamics", 217),                   # Phase 3
    "AI_constellation.png": (M5_DWH, "Star.Schema", 196),              # Phase 4
    "AI_kpi_tree.png": (M5_BI, "BI.Dynamics", 279),                    # Phase 4
}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _rels(z: zipfile.ZipFile, part: str) -> dict[str, str]:
    """Relationship id -> absolute part name, for the part's .rels file (empty if none)."""
    rels_name = posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")
    if rels_name not in z.namelist():
        return {}
    out = {}
    for rel in ET.fromstring(z.read(rels_name)):
        target = rel.get("Target")
        target = target.lstrip("/") if target.startswith("/") else posixpath.normpath(
            posixpath.join(posixpath.dirname(part), target))
        out[rel.get("Id")] = target
    return out


def pictures(path: Path) -> list[tuple[str, int, str, bytes]]:
    """(sheet name, anchor row 1-based, media part, bytes) for every picture."""
    z = zipfile.ZipFile(path)
    wb_rels = _rels(z, "xl/workbook.xml")
    found = []
    for sheet in ET.fromstring(z.read("xl/workbook.xml")).iter():
        if _local(sheet.tag) != "sheet":
            continue
        rid = next(v for k, v in sheet.attrib.items() if _local(k) == "id")
        sheet_part = wb_rels[rid]
        for drawing in (t for t in _rels(z, sheet_part).values() if "/drawings/" in t):
            media_of = _rels(z, drawing)
            for anchor in ET.fromstring(z.read(drawing)):
                if _local(anchor.tag) not in ("oneCellAnchor", "twoCellAnchor", "absoluteAnchor"):
                    continue
                row = next((int(e.text) for e in anchor.iter() if _local(e.tag) == "row"), None)
                blip = next((e for e in anchor.iter() if _local(e.tag) == "blip"), None)
                if row is None or blip is None:
                    continue
                embed = next(v for k, v in blip.attrib.items() if _local(k) == "embed")
                media = media_of[embed]
                found.append((sheet.get("name"), row + 1, media, z.read(media)))
    return found


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--list", nargs="*", metavar="XLSX",
                    help="list the pictures in these workbooks (default: every milestone workbook)")
    ap.add_argument("--force", action="store_true", help="overwrite a docs/ file that differs")
    args = ap.parse_args()

    if args.list is not None:
        books = [Path(p) for p in args.list] or sorted(ROOT.glob("Milestone.*.xlsx"))
        for book in books:
            for sheet, row, media, data in pictures(book):
                print(f"{book.name:40} {sheet:16} row {row:4}  {media:22} {len(data):8,} B"
                      f"  {hashlib.sha1(data).hexdigest()[:10]}")
        return 0

    DOCS.mkdir(exist_ok=True)
    failed = False
    for name, (book, sheet, row) in DIAGRAMS.items():
        if not (ROOT / book).is_file():
            print(f"SKIP  {name}: {book} is not in the repo")
            continue
        matches = [d for s, r, _, d in pictures(ROOT / book) if s == sheet and r == row]
        if len(matches) != 1:
            print(f"FAIL  {name}: {len(matches)} pictures on {book} {sheet} row {row}")
            failed = True
            continue
        data = matches[0]
        if not data.startswith(PNG_MAGIC):
            print(f"FAIL  {name}: the picture on {sheet} row {row} is not a PNG")
            failed = True
            continue
        out = DOCS / name
        if out.exists() and out.read_bytes() != data and not args.force:
            print(f"KEEP  {name}: docs/ holds different bytes; kept (--force replaces it)")
            continue
        state = "same" if out.exists() and out.read_bytes() == data else "wrote"
        out.write_bytes(data)
        print(f"{state:5} {name}: {len(data):,} B from {book} {sheet} row {row}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
