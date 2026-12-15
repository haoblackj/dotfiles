#!/usr/bin/env python3
"""Extract page-anchored text, bookmark outlines, and per-page image stats from PDFs.

Dependency-free (Python stdlib + Poppler CLI: pdftotext, pdfinfo, pdfimages, pdftohtml).
Designed for Stage 1 of book-to-expert-skill so any PDF book or multi-volume series
gets exact page markers, official outlines, and an image-triage index without losing
figure awareness.

Usage:
  python3 extract_pdf_anchored.py --out <output_dir> <pdf1> [<pdf2> ...]
  python3 extract_pdf_anchored.py --out <output_dir> --code v1=<file1.pdf> --code v2=<file2.pdf>
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def _require_tool(name: str) -> bool:
    return shutil.which(name) is not None


def _run(cmd: list[str], timeout: int = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def get_page_count(pdf_path: Path) -> int | None:
    if not _require_tool("pdfinfo"):
        return None
    res = _run(["pdfinfo", str(pdf_path.resolve())])
    if res.returncode != 0:
        return None
    m = re.search(r"^Pages:\s+(\d+)", res.stdout, re.MULTILINE)
    return int(m.group(1)) if m else None


def get_images_by_page(pdf_path: Path) -> tuple[dict[int, int], int, dict[str, int]]:
    """Return (page -> image count, distinct object count, object_id -> page count)."""
    if not _require_tool("pdfimages"):
        return {}, 0, {}
    res = _run(["pdfimages", "-list", str(pdf_path.resolve())])
    if res.returncode != 0:
        return {}, 0, {}
    by_page: dict[int, int] = {}
    obj_pages: dict[str, set[int]] = {}
    inline_count = 0
    for line in res.stdout.splitlines()[2:]:
        fields = line.split()
        if len(fields) < 3 or not fields[0].isdigit():
            continue
        page = int(fields[0])
        img_type = fields[2] if len(fields) > 2 else ""
        if img_type in ("smask", "mask"):
            continue
        by_page[page] = by_page.get(page, 0) + 1
        if len(fields) > 11 and fields[10].isdigit():
            obj_key = f"{fields[10]}:{fields[11]}"
            obj_pages.setdefault(obj_key, set()).add(page)
        else:
            inline_count += 1
    distinct_count = len(obj_pages) + inline_count
    repeated_objs = {k: len(v) for k, v in obj_pages.items() if len(v) >= 5}
    return by_page, distinct_count, repeated_objs


def extract_outline_pdftohtml(pdf_path: Path) -> list[dict[str, object]]:
    """Extract PDF bookmarks using pdftohtml -xml -stdout (no pypdf required)."""
    if not _require_tool("pdftohtml"):
        return []
    res = _run(["pdftohtml", "-xml", "-i", "-stdout", str(pdf_path.resolve())], timeout=180)
    if res.returncode != 0 or "<outline>" not in res.stdout:
        return []
    start = res.stdout.find("<outline>")
    end = res.stdout.rfind("</outline>")
    if start < 0 or end < 0:
        return []
    xml_snippet = res.stdout[start : end + len("</outline>")]
    try:
        root = ET.fromstring(xml_snippet)
    except ET.ParseError:
        return []

    items: list[dict[str, object]] = []

    def walk(node: ET.Element, depth: int) -> None:
        for child in node:
            if child.tag == "item":
                page = child.attrib.get("page")
                title = (child.text or "").strip()
                if title:
                    items.append(
                        {
                            "depth": depth,
                            "page": int(page) if page and page.isdigit() else None,
                            "title": title,
                        }
                    )
            elif child.tag == "outline":
                walk(child, depth + 1)

    walk(root, 1)
    return items


def extract_pages_pdftotext(pdf_path: Path) -> list[str]:
    if not _require_tool("pdftotext"):
        raise RuntimeError("pdftotext (poppler-utils) is required but not found in PATH.")
    res = _run(["pdftotext", str(pdf_path.resolve()), "-"], timeout=180)
    if res.returncode != 0:
        raise RuntimeError(f"pdftotext failed on {pdf_path}: {res.stderr.strip()}")
    pages = res.stdout.split("\f")
    if pages and pages[-1] == "":
        pages.pop()
    return pages


def parse_inputs(args: argparse.Namespace) -> list[tuple[str, Path]]:
    pairs: list[tuple[str, Path]] = []
    for spec in args.code or []:
        if "=" not in spec:
            raise SystemExit(f"--code must be CODE=PATH, got: {spec}")
        code, raw_path = spec.split("=", 1)
        pairs.append((code.strip(), Path(raw_path).expanduser()))
    for raw_path in args.pdfs or []:
        p = Path(raw_path).expanduser()
        stem = re.sub(r"[^A-Za-z0-9._-]+", "_", p.stem).strip("_") or "doc"
        pairs.append((stem, p))
    if not pairs:
        raise SystemExit("Provide at least one PDF via positional args or --code CODE=PATH.")
    return pairs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True, help="Output directory for anchored text and JSON metadata")
    parser.add_argument("--code", action="append", help="Explicit volume code mapping: CODE=PATH (repeatable)")
    parser.add_argument("pdfs", nargs="*", help="PDF files in intended reading order")
    args = parser.parse_args(argv)

    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    pairs = parse_inputs(args)
    index_records: list[dict[str, object]] = []
    outlines_all: dict[str, list[dict[str, object]]] = {}

    for code, pdf_path in pairs:
        if not pdf_path.is_file():
            print(f"[error] File not found: {pdf_path}", file=sys.stderr)
            return 2

        pages = extract_pages_pdftotext(pdf_path)
        pdfinfo_pages = get_page_count(pdf_path)
        by_page, distinct_imgs, repeated_objs = get_images_by_page(pdf_path)
        outline = extract_outline_pdftohtml(pdf_path)

        chunks: list[str] = []
        image_pages: list[int] = []
        low_text_image_pages: list[int] = []
        total_chars = 0

        for idx, page_text in enumerate(pages, start=1):
            img_n = by_page.get(idx, 0)
            stripped = page_text.strip()
            total_chars += len(stripped)
            if img_n > 0:
                image_pages.append(idx)
                if len(stripped) < 120:
                    low_text_image_pages.append(idx)
            chunks.append(f"=== [{code} p.{idx}] [IMAGES: {img_n}] ===\n{stripped}\n\n")

        txt_path = out_dir / f"{code}.txt"
        txt_path.write_text("".join(chunks), encoding="utf-8")
        outlines_all[code] = outline

        record = {
            "code": code,
            "filename": pdf_path.name,
            "pages_extracted": len(pages),
            "pages_pdfinfo": pdfinfo_pages,
            "chars": total_chars,
            "distinct_images": distinct_imgs,
            "pages_with_images": len(image_pages),
            "low_text_image_pages": low_text_image_pages,
            "repeated_image_objects_5plus_pages": len(repeated_objs),
            "outline_entries": len(outline),
            "output_txt": txt_path.name,
        }
        index_records.append(record)
        print(
            f"[ok] {code}: {pdf_path.name} | pages={len(pages)} | chars={total_chars} | "
            f"distinct_imgs={distinct_imgs} | low_text_img_pages={len(low_text_image_pages)} | "
            f"outline={len(outline)}"
        )

    (out_dir / "index.json").write_text(
        json.dumps({"sources": index_records}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (out_dir / "outlines.json").write_text(
        json.dumps(outlines_all, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote index.json and outlines.json to {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
