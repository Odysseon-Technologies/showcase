"""Runs in its own short-lived process: reads one file, prints one JSON result, exits.

It receives no database address and no secrets. If a hostile file crashes or hangs it,
only this process is lost.
"""

import json
import sys
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path

from app.pipeline.reader import PREVIEW_DPI, Unreadable, inspect

RULES = "rules 3"


def extract_file(args: dict) -> dict:
    from app.pipeline.understand import understand

    pages, kind, fields = understand(Path(args["path"]), args["mime"], args["max_pages"], args["max_pixels"], args["date_order"], args.get("kind"))
    out = Path(args["out_dir"])
    described = []
    for page in pages:
        image = page.image
        longest = 11.7 * PREVIEW_DPI
        if max(image.size) > longest:
            image.thumbnail((longest, longest))
        image.save(out / f"page-{page.index}.jpg", "JPEG", quality=85)
        described.append({
            "index": page.index, "width": image.width, "height": image.height, "rotation": page.rotation,
            "skew": round(page.skew, 3), "source": page.source, "mean_score": page.mean_score,
            "spans": [{"text": s.text, "box": [round(v, 5) for v in (s.x0, s.y0, s.x1, s.y1)], "score": s.score}
                      for s in page.spans],
        })
    engines = {"text_layer": f"pdfplumber {version('pdfplumber')}", "renderer": f"pypdfium2 {version('pypdfium2')}",
               "extraction": RULES, "language_model": None,
               "ocr": f"rapidocr {version('rapidocr')} / PP-OCRv6 small" if any(p.source == "ocr" for p in pages) else None}
    return {"document_type": kind, "pages": described, "fields": [asdict(f) for f in fields], "engines": engines}


def main() -> None:
    args = json.loads(sys.stdin.read())
    try:
        if args["task"] == "inspect":
            result = {"page_count": inspect(Path(args["path"]), args["mime"], args["max_pages"], args["max_pixels"])}
        else:
            result = extract_file(args)
        reply = {"ok": True, "result": result}
    except Unreadable as error:
        reply = {"ok": False, "code": error.code}
    sys.stdout.buffer.write(b"\n" + json.dumps(reply).encode())


if __name__ == "__main__":
    main()
