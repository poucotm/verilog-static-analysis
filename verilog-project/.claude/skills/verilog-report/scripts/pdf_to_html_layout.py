#!/usr/bin/env python3
"""Convert a PDF into a single self-contained HTML file that keeps the page layout.

Each page becomes a <section> made of two layers:
  1. a background picture of the page with its text removed (tables, boxes, colours,
     diagrams and images stay exactly as in the PDF);
  2. the real text, as absolutely positioned HTML spans (selectable, searchable,
     copyable), each stretched to the width it has in the PDF.
Links in the PDF become clickable <a> overlays.

Usage:
    python pdf_to_html.py input.pdf [-o output.html] [--dpi 150] [--title TITLE]
                          [--format png|jpeg]

Requires PyMuPDF (pip install pymupdf).
"""
import argparse
import base64
import html
import sys
from pathlib import Path

try:
    import pymupdf
except ImportError:  # older releases only ship the fitz name
    import fitz as pymupdf

MONO_HINTS = ("mono", "coding", "courier", "consol", "code", "menlo")
SANS = "'Pretendard','Noto Sans KR','Malgun Gothic','Apple SD Gothic Neo',sans-serif"
MONO = "'D2Coding','Consolas','Menlo','Noto Sans Mono',monospace"


def background(doc_bytes, index, dpi, fmt):
    """Render page `index` with all text removed and return a data URI."""
    doc = pymupdf.open(stream=doc_bytes, filetype="pdf")
    page = doc[index]
    page.add_redact_annot(page.rect, fill=False)
    kwargs = {"images": pymupdf.PDF_REDACT_IMAGE_NONE}
    if hasattr(pymupdf, "PDF_REDACT_LINE_ART_NONE"):
        kwargs["graphics"] = pymupdf.PDF_REDACT_LINE_ART_NONE
    page.apply_redactions(**kwargs)
    pix = page.get_pixmap(dpi=dpi, alpha=False)
    if fmt == "jpeg":
        data, mime = pix.tobytes("jpeg", jpg_quality=88), "image/jpeg"
    else:
        data, mime = pix.tobytes("png"), "image/png"
    doc.close()
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"


def css_color(c):
    return "#%06x" % (c & 0xFFFFFF)


def span_text(span):
    """Rebuild a span's text from its characters, restoring word spaces that the PDF
    expressed only as horizontal gaps (common in LaTeX / CJK output)."""
    chars = span.get("chars")
    if not chars:
        return span.get("text", "")
    out, prev = [], None
    gap_min = span["size"] * 0.18
    for ch in chars:
        c = ch["c"]
        if prev is not None and c != " " and prev["c"] != " ":
            if ch["bbox"][0] - prev["bbox"][2] > gap_min:
                out.append(" ")
        out.append(c)
        prev = ch
    return "".join(out)


def span_html(span, line_dir):
    text = span_text(span)
    if not text.strip():
        return ""
    x0, y0, x1, y1 = span["bbox"]
    size = span["size"]
    font = span["font"].lower()
    flags = span["flags"]
    bold = bool(flags & 16) or "bold" in font or "black" in font or "heavy" in font
    italic = bool(flags & 2) or "italic" in font or "oblique" in font
    mono = bool(flags & 8) or any(h in font for h in MONO_HINTS)

    style = [
        f"left:{x0:.2f}pt",
        f"top:{y0:.2f}pt",
        f"font-size:{size:.2f}pt",
        f"line-height:{max(y1 - y0, 0.1):.2f}pt",
        f"--w:{max(x1 - x0, 0.1):.2f}pt",
    ]
    color = css_color(span["color"])
    if color != "#000000":
        style.append(f"color:{color}")
    if bold:
        style.append("font-weight:700")
    if italic:
        style.append("font-style:italic")
    if mono:
        style.append(f"font-family:{MONO}")
    cos, sin = line_dir
    if abs(sin) > 1e-3:  # rotated text: PyMuPDF dir is (cos, -sin) in PDF space
        import math
        angle = -math.degrees(math.atan2(sin, cos))
        style.append(f"--r:{angle:.2f}deg")
    return f'<span style="{";".join(style)}">{html.escape(text)}</span>'


def page_html(page, bg_uri, number):
    w, h = page.rect.width, page.rect.height
    parts = [
        f'<section class="page" style="width:{w:.2f}pt;height:{h:.2f}pt">',
        f'<img class="bg" src="{bg_uri}" alt="" draggable="false">',
        '<div class="text">',
    ]
    data = page.get_text("rawdict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE
                         | pymupdf.TEXT_MEDIABOX_CLIP)
    for block in data["blocks"]:
        if block.get("type") != 0:
            continue
        for line in block["lines"]:
            for span in line["spans"]:
                s = span_html(span, line["dir"])
                if s:
                    parts.append(s)
    parts.append("</div>")
    for link in page.get_links():
        r = link["from"]
        if link.get("uri"):
            href = html.escape(link["uri"], quote=True)
            target = ' target="_blank" rel="noopener"'
        elif link.get("page", -1) >= 0:
            href, target = f"#page-{link['page'] + 1}", ""
        else:
            continue
        parts.append(
            f'<a class="link" href="{href}"{target} style="left:{r.x0:.2f}pt;top:{r.y0:.2f}pt;'
            f'width:{r.width:.2f}pt;height:{r.height:.2f}pt"></a>')
    parts.append("</section>")
    return "\n".join(parts)


TEMPLATE = """<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
  :root {{ color-scheme: light; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: #e8e8ec; font-family: {sans}; }}
  header {{ position: sticky; top: 0; z-index: 10; display: flex; gap: 12px; align-items: center;
           padding: 8px 16px; background: #1f2937; color: #fff; font-size: 14px; }}
  header .name {{ font-weight: 600; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
  header select {{ font: inherit; }}
  main {{ display: flex; flex-direction: column; align-items: center; gap: 16px; padding: 16px 0 32px; }}
  .wrap {{ position: relative; scroll-margin-top: 56px; }}
  .page {{ position: absolute; top: 0; left: 0; transform-origin: 0 0; background: #fff;
          box-shadow: 0 1px 4px rgba(0,0,0,.25); overflow: hidden; }}
  .page .bg {{ position: absolute; inset: 0; width: 100%; height: 100%; user-select: none; pointer-events: none; }}
  .text span {{ position: absolute; white-space: pre; color: #000; transform-origin: 0 0;
               transform: rotate(var(--r, 0deg)) scaleX(var(--sx, 1)); }}
  .text span::selection {{ background: rgba(37, 99, 235, .3); }}
  .link {{ position: absolute; }}
  .link:hover {{ background: rgba(37, 99, 235, .12); }}
  @media print {{
    header {{ display: none; }} body {{ background: #fff; }} main {{ padding: 0; gap: 0; }}
    .wrap {{ width: auto !important; height: auto !important; }}
    .page {{ position: relative; transform: none !important; box-shadow: none; break-after: page; }}
  }}
</style>
</head>
<body>
<header><span class="name">{title}</span>
<label>Page <select id="goto">{options}</select> / {count}</label></header>
<main>
{pages}
</main>
<script>
(() => {{
  // Stretch every span to the width it had in the PDF, whatever font the browser uses.
  const probe = document.createElement('div');
  probe.style.cssText = 'position:absolute;visibility:hidden;width:var(--w)';
  const fit = () => document.querySelectorAll('.text span').forEach(s => {{
    s.style.setProperty('--sx', 1);
    const target = parseFloat(getComputedStyle(s).getPropertyValue('--w')) * 96 / 72;
    const actual = s.getBoundingClientRect().width / currentScale(s);
    if (actual > 0 && target > 0) s.style.setProperty('--sx', (target / actual).toFixed(4));
  }});
  const currentScale = el => {{
    const p = el.closest('.page');
    const m = getComputedStyle(p).transform.match(/matrix\\(([^,]+)/);
    return m ? parseFloat(m[1]) : 1;
  }};
  // Scale pages down to the viewport on narrow screens.
  const layout = () => document.querySelectorAll('.page').forEach(p => {{
    const w = p.offsetWidth, h = p.offsetHeight;
    const s = Math.min(1.5, (window.innerWidth - 24) / w);
    p.style.transform = `scale(${{s}})`;
    const wrap = p.parentElement;
    wrap.style.width = w * s + 'px';
    wrap.style.height = h * s + 'px';
  }});
  layout();
  // Page sizes were unknown when the browser handled #page-N; jump again now.
  if (location.hash) {{
    const t = document.getElementById(location.hash.slice(1));
    if (t) t.scrollIntoView();
  }}
  (document.fonts ? document.fonts.ready : Promise.resolve()).then(fit);
  window.addEventListener('resize', layout);
  const sel = document.getElementById('goto');
  sel.addEventListener('change', () => document.getElementById('page-' + sel.value)
    .scrollIntoView({{ behavior: 'smooth' }}));
  const io = new IntersectionObserver(es => es.forEach(e => {{
    if (e.isIntersecting) sel.value = e.target.id.slice(5);
  }}), {{ threshold: 0.5 }});
  document.querySelectorAll('.wrap').forEach(p => io.observe(p));
}})();
</script>
</body>
</html>
"""


def convert(src, dst, dpi=150, title=None, fmt="png"):
    doc_bytes = Path(src).read_bytes()
    doc = pymupdf.open(stream=doc_bytes, filetype="pdf")
    if doc.needs_pass:
        sys.exit("PDF is password protected; decrypt it first (e.g. qpdf --decrypt).")
    title = title or (doc.metadata or {}).get("title") or Path(src).stem
    pages = []
    lang = "en"
    for i, page in enumerate(doc):
        bg = background(doc_bytes, i, dpi, fmt)
        pages.append(f'<div class="wrap" id="page-{i + 1}">{page_html(page, bg, i + 1)}</div>')
        if lang == "en" and any("가" <= ch <= "힣" for ch in page.get_text()[:4000]):
            lang = "ko"
        print(f"  page {i + 1}/{len(doc)}", file=sys.stderr)
    options = "".join(f'<option value="{n}">{n}</option>' for n in range(1, len(doc) + 1))
    out = TEMPLATE.format(lang=lang, title=html.escape(title), sans=SANS, options=options,
                          count=len(doc), pages="\n".join(pages))
    Path(dst).write_text(out, encoding="utf-8")
    return len(doc)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pdf")
    ap.add_argument("-o", "--output", help="output .html (default: next to the PDF)")
    ap.add_argument("--dpi", type=int, default=150, help="background resolution (default 150)")
    ap.add_argument("--format", choices=["png", "jpeg"], default="png",
                    help="background image format; jpeg is smaller for photo-heavy PDFs")
    ap.add_argument("--title", help="HTML <title> (default: PDF title or file name)")
    a = ap.parse_args()
    dst = a.output or str(Path(a.pdf).with_suffix(".html"))
    n = convert(a.pdf, dst, a.dpi, a.title, a.format)
    size = Path(dst).stat().st_size / 1024 / 1024
    print(f"Wrote {dst} ({n} pages, {size:.1f} MB)")


if __name__ == "__main__":
    main()
