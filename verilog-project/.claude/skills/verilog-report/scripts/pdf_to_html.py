#!/usr/bin/env python3
"""Convert a report PDF into semantic, interactive HTML (report style).

The PDF's typography is read back into structure:
  * navy banner with white text            -> <h1> (and the page title / nav brand)
  * large bold heading with rule           -> <h2 id="sec-..."> + entry in the top nav bar
  * small bold coloured line               -> <h4>
  * ruled grids                            -> <table class="grid ...">
      - summary table (NO / 심각도 / 내용)  -> severity filter buttons + links to issues
      - coverage tables (M1.., X1..)        -> OK / - / V-xxx links
  * coloured box "V-001 | title"           -> <article class="issue"> with <h3 class="ihead">
  * monospace lines (shaded rows)          -> <pre class="code"> / <pre class="code diff">
  * "•" lines                              -> <ul><li>
  * nested filled boxes + legend           -> block diagram (<div class="die">)
  * everything else                        -> <p> with <code> for monospace runs

Styling and the filter script come from ../assets/report.css and report.js.

Usage:
    python pdf_to_html.py input.pdf [-o output.html] [--title TITLE]
Requires PyMuPDF (pip install pymupdf).
"""
import argparse
import html
import re
import statistics
import sys
import unicodedata
from pathlib import Path

try:
    import pymupdf
except ImportError:
    import fitz as pymupdf

ASSETS = Path(__file__).resolve().parent.parent / "assets"
MONO_HINTS = ("mono", "coding", "courier", "consol", "menlo", "code")
ARROWS = "←→↑↓"
SEV_CLASS = {"상": "sh", "중": "sm", "하": "sl"}
SEV_KEY = {"상": "h", "중": "m", "하": "l"}
SECTION_IDS = {
    "분석개요": ("sec-overview", "분석 개요"),
    "설계구조": ("sec-structure", "설계 구조"),
    "요약": ("sec-summary", "요약"),
    "상세": ("sec-detail", "상세"),
    "점검커버리지": ("sec-coverage", "점검 커버리지"),
    "블랙박스확인사항": ("sec-blackbox", "블랙박스"),
}
KIND_WORDS = [  # legend label -> diagram box class
    (("buffer", "memory", "버퍼", "메모리", "[buf]"), "k-buf"),
    (("control", "제어", "[ctrl]"), "k-ctrl"),
    (("datapath", "데이터패스", "[dp]"), "k-dp"),
    (("interface", "인터페이스", "[if]"), "k-if"),
    (("clock", "클럭", "[clk]"), "k-clk"),
    (("blackbox", "black box", "블랙박스", "[bb]"), "k-bb"),
]
esc = html.escape


# ----------------------------------------------------------------------------- helpers
def rgb(c):
    return ((c >> 16) & 255, (c >> 8) & 255, c & 255)


def frgb(f):
    return tuple(int(round(v * 255)) for v in f[:3])


def is_white(c):
    return min(c) > 235


def is_black(c):
    return max(c) < 60


def is_navyish(c):  # heading / label colour (dark, blue dominant)
    r, g, b = c
    return b > r + 25 and max(c) < 170


def is_wide(ch):
    return unicodedata.east_asian_width(ch) in ("W", "F")


def is_hangul(ch):
    return "가" <= ch <= "힣" or "ㄱ" <= ch <= "ㆎ"


def color_dist(a, b):
    return sum(abs(x - y) for x, y in zip(a, b))


def sev_of_color(c):
    """Severity from a fill or text colour: red -> 상, orange -> 중, green -> 하."""
    r, g, b = c
    if g > r + 10 and g > b - 10:
        return "하"
    if r > 150 and g < 90:
        return "상"
    if r > 150 and 90 <= g < 190:
        return "중"
    return None


def cluster(values, tol):
    out = []
    for v in sorted(values):
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(g) / len(g) for g in out]


def need_space(a, b):
    """Whether to put a space between two text pieces joined at a line break."""
    if not a or not b or a.isspace() or b.isspace():
        return False
    if a in "([{/" or b in ")]},.:;/!?":
        return False
    if is_particle_after(a, b):
        return False  # Korean particle after a Latin word: beat가, FIFO만
    return True


PARTICLE_START = set("가이은는을를에의와과도만로으라란나께까부야요랑처보며면엔든던였인일임")


def is_particle_after(a, b):
    return b in PARTICLE_START and a.isascii() and (a.isalnum() or a in ")]}_'\"`")


# ----------------------------------------------------------------------------- extraction
class Char:
    __slots__ = ("c", "x0", "y0", "x1", "y1", "oy", "size", "color", "bold", "mono", "font")

    def __init__(self, ch, span):
        self.c = ch["c"]
        self.x0, self.y0, self.x1, self.y1 = ch["bbox"]
        self.oy = ch["origin"][1]
        self.size = span["size"]
        self.color = rgb(span["color"])
        f = span["font"].split("+")[-1].lower()
        self.font = f
        self.bold = bool(span["flags"] & 16) or "bold" in f or "black" in f
        self.mono = bool(span["flags"] & 8) or any(h in f for h in MONO_HINTS)

    @property
    def cx(self):
        return (self.x0 + self.x1) / 2

    @property
    def cy(self):
        return (self.y0 + self.y1) / 2


def page_chars(page):
    out = []
    raw = page.get_text("rawdict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE
                        | pymupdf.TEXT_MEDIABOX_CLIP)
    for b in raw["blocks"]:
        if b.get("type") != 0:
            continue
        for line in b["lines"]:
            if abs(line["dir"][1]) > 1e-3:
                continue  # rotated text is ignored
            for span in line["spans"]:
                for ch in span["chars"]:
                    if ch["c"] not in ("\n", "\r"):
                        out.append(Char(ch, span))
    return out


def page_fills(page):
    fills = []
    for d in page.get_drawings():
        if d.get("fill") is None:
            continue
        r = d["rect"]
        if r.width < 2 or r.height < 2:
            continue
        fills.append((pymupdf.Rect(r), frgb(d["fill"])))
    return fills


def page_segments(page):
    """Thin stroked horizontal / vertical rules (table borders)."""
    hs, vs = [], []
    for d in page.get_drawings():
        if d.get("type") != "s" or (d.get("width") or 0) > 2.2:
            continue
        for it in d["items"]:
            pts = []
            if it[0] == "l":
                pts = [(it[1], it[2])]
            elif it[0] == "re":
                r = it[1]
                pts = [(r.tl, r.tr), (r.bl, r.br), (r.tl, r.bl), (r.tr, r.br)]
            for p, q in pts:
                if abs(p.y - q.y) < 0.6 and abs(p.x - q.x) >= 4:
                    hs.append((p.y, min(p.x, q.x), max(p.x, q.x)))
                elif abs(p.x - q.x) < 0.6 and abs(p.y - q.y) >= 4:
                    vs.append((p.x, min(p.y, q.y), max(p.y, q.y)))
    return hs, vs


# ----------------------------------------------------------------------------- runs / inline html
def chars_to_tokens(chars):
    """Chars of one visual line (sorted by x) -> [(text, style)], restoring word gaps."""
    toks = []
    prev = None
    for ch in chars:
        if prev is not None and ch.c != " " and prev.c != " ":
            if (ch.x0 - prev.x1 > max(ch.size, prev.size) * 0.18
                    and not is_particle_after(prev.c, ch.c) and ch.c not in ",.;:)]}"
                    and prev.c not in "([{"):
                toks.append([" ", None])
        style = ("code" if ch.mono else "b" if ch.bold else None) if ch.c != " " else None
        if ch.c == " " and toks and toks[-1][1] is not None:
            style = None
        if toks and toks[-1][1] == style:
            toks[-1][0] += ch.c
        else:
            toks.append([ch.c, style])
        prev = ch
    # glue spaces between two code runs into the code run
    out = []
    for t in toks:
        if out and t[1] == out[-1][1]:
            out[-1][0] += t[0]
        else:
            out.append(t)
    for i in range(1, len(out) - 1):
        if out[i][1] is None and out[i][0].isspace() and out[i - 1][1] == "code" == out[i + 1][1]:
            out[i][1] = "code"
    merged = []
    for t in out:
        if merged and t[1] == merged[-1][1]:
            merged[-1][0] += t[0]
        else:
            merged.append(list(t))
    return merged


def join_lines_tokens(lines_tokens):
    toks = []
    for lt in lines_tokens:
        if not lt:
            continue
        if toks:
            a = toks[-1][0][-1:] if toks[-1][0] else ""
            b = lt[0][0][:1]
            if need_space(a, b):
                toks.append([" ", None])
        toks.extend([list(t) for t in lt])
    merged = []
    for t in toks:
        if merged and t[1] == merged[-1][1]:
            merged[-1][0] += t[0]
        else:
            merged.append(t)
    return merged


def tokens_html(toks, bold=True):
    parts = []
    for text, style in toks:
        if style != "code":
            text = re.sub(r" *([→⇒]) *", r" \1 ", text)
            text = re.sub(r" {2,}", " ", text)
        elif not text.strip():
            text = ""
        if not text:
            continue
        if style == "code":
            lead = " " if text[:1] == " " else ""
            trail = " " if text[-1:] == " " else ""
            parts.append(f"{lead}<code>{esc(text.strip())}</code>{trail}")
        elif style == "b" and bold:
            parts.append(f"<strong>{esc(text)}</strong>")
        else:
            parts.append(esc(text))
    return "".join(parts).strip()


def tokens_text(toks):
    return re.sub(r"\s+", " ", "".join(t[0] for t in toks)).strip()


def group_lines(chars, tol=2.5):
    """Group chars into visual lines by baseline; returns list of sorted char lists."""
    lines = []
    for ch in sorted(chars, key=lambda c: (c.oy, c.x0)):
        for ln in lines:
            if abs(ln[0].oy - ch.oy) <= tol or (ch.y0 < ln[0].cy < ch.y1 and ch.c in ARROWS):
                ln.append(ch)
                break
        else:
            lines.append([ch])
    for ln in lines:
        ln.sort(key=lambda c: c.x0)
    lines.sort(key=lambda ln: min(c.y0 for c in ln))
    return lines


# ----------------------------------------------------------------------------- tables
class Cell:
    def __init__(self, rect, colspan):
        self.rect, self.colspan, self.chars, self.fill = rect, colspan, [], None

    def tokens(self):
        return join_lines_tokens([chars_to_tokens(l) for l in group_lines(self.chars)])

    def text(self):
        return tokens_text(self.tokens())

    def align(self):
        cs = [c for c in self.chars if c.c != " "]
        if not cs:
            return "al-c"
        left = min(c.x0 for c in cs) - self.rect.x0
        right = self.rect.x1 - max(c.x1 for c in cs)
        narrow = (max(c.x1 for c in cs) - min(c.x0 for c in cs)) < 0.8 * self.rect.width
        return "al-c" if abs(left - right) < 4 and left > 6 and narrow else "al-l"

    def all_bold(self):
        cs = [c for c in self.chars if not c.c.isspace()]
        return bool(cs) and all(c.bold for c in cs)

    def label(self):  # bold, navy text: a row label (th / td.lab)
        cs = [c for c in self.chars if not c.c.isspace()]
        return bool(cs) and all(c.bold and is_navyish(c.color) for c in cs)

    def white_bold(self):
        cs = [c for c in self.chars if not c.c.isspace()]
        return bool(cs) and all(is_white(c.color) for c in cs)

    def text_color(self):
        cs = [c for c in self.chars if not c.c.isspace()]
        return cs[0].color if cs else (0, 0, 0)


class Table:
    def __init__(self, bbox, rows, page):
        self.bbox, self.rows, self.page = bbox, rows, page

    @property
    def ncols(self):
        return sum(c.colspan for c in self.rows[0]) if self.rows else 0

    def cells(self):
        return [c for r in self.rows for c in r]


def find_tables(hs, vs, exclude):
    hs = [h for h in hs if not any(r.contains(pymupdf.Point((h[1] + h[2]) / 2, h[0])) for r in exclude)]
    vs = [v for v in vs if not any(r.contains(pymupdf.Point(v[0], (v[1] + v[2]) / 2)) for r in exclude)]
    n = len(hs) + len(vs)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, (y, x0, x1) in enumerate(hs):
        for j, (x, y0, y1) in enumerate(vs):
            if x0 - 1.5 <= x <= x1 + 1.5 and y0 - 1.5 <= y <= y1 + 1.5:
                parent[find(i)] = find(len(hs) + j)
    comps = {}
    for i in range(n):
        comps.setdefault(find(i), []).append(i)
    tables = []
    for members in comps.values():
        H = [hs[i] for i in members if i < len(hs)]
        V = [vs[i - len(hs)] for i in members if i >= len(hs)]
        if len(H) < 2 or len(V) < 2:
            continue
        ys = cluster([h[0] for h in H], 1.2)
        xs = cluster([v[0] for v in V], 1.2)
        if len(ys) < 2 or len(xs) < 2:
            continue
        rows = []
        for r in range(len(ys) - 1):
            ya, yb = ys[r], ys[r + 1]
            if yb - ya < 3:
                continue
            mid = (ya + yb) / 2
            bounds = [k for k, x in enumerate(xs)
                      if any(abs(v[0] - x) <= 1.2 and v[1] - 1 <= mid <= v[2] + 1 for v in V)]
            if len(bounds) < 2:
                continue
            row = []
            for a, b in zip(bounds, bounds[1:]):
                row.append(Cell(pymupdf.Rect(xs[a], ya, xs[b], yb), b - a))
            rows.append(row)
        if rows:
            tables.append(Table(pymupdf.Rect(xs[0], ys[0], xs[-1], ys[-1]), rows, None))
    return tables


# ----------------------------------------------------------------------------- page analysis
class Elem:
    """A block on a page, in reading order."""

    def __init__(self, kind, y, **kw):
        self.kind, self.y = kind, y
        self.__dict__.update(kw)


def find_diagrams(fills, chars, text_left, text_right):
    """Large filled boxes that are not banners or code rows -> diagram regions."""
    big = [(r, c) for r, c in fills
           if r.height > 60 and r.width > 80 and not is_white(c)]
    roots = [(r, c) for r, c in big if not any(o.contains(r) and o != r for o, _ in big)]
    out = []
    for root, rc in roots:
        inner = [(r, c) for r, c in fills if root.contains(r) and r != root]
        # legend: small swatches just below the root box
        legend_sw = [(r, c) for r, c in fills
                     if r.height < 12 and r.width < 30 and root.y1 < r.y0 < root.y1 + 30]
        region = pymupdf.Rect(root)
        for r, _ in legend_sw:
            region |= r
        legend_chars = [ch for ch in chars if root.y1 < ch.cy < region.y1 + 6]
        region.y1 = max([region.y1] + [c.y1 for c in legend_chars])
        region.x0, region.x1 = min(region.x0, text_left), max(region.x1, text_right)
        out.append(dict(root=root, root_color=rc, inner=inner, legend=legend_sw, region=region))
    return out


def analyse_page(page, pno):
    chars = [c for c in page_chars(page)]
    fills = page_fills(page)
    hs, vs = page_segments(page)
    H = page.rect.height
    vis = [c for c in chars if not c.c.isspace()]
    text_left = min((c.x0 for c in vis), default=36)
    text_right = max((c.x1 for c in vis), default=page.rect.width - 36)

    elems = []
    used = set()

    # page number footer
    for ln in group_lines([c for c in chars if c.cy > H - 60]):
        t = "".join(c.c for c in ln).strip()
        if t.isdigit():
            used.update(id(c) for c in ln)

    # banner title
    for r, col in fills:
        if r.width > 0.6 * page.rect.width and r.height < 60 and not is_white(col) and max(col) < 120:
            inside = [c for c in chars if r.contains(pymupdf.Point(c.cx, c.cy))]
            if inside and all(is_white(c.color) or c.c.isspace() for c in inside):
                used.update(id(c) for c in inside)
                text = tokens_text(chars_to_tokens(sorted(inside, key=lambda c: c.x0)))
                elems.append(Elem("h1", r.y0, text=text))

    # diagrams
    diagrams = find_diagrams(fills, [c for c in chars if id(c) not in used], text_left, text_right)
    for dg in diagrams:
        reg = dg["region"]
        dchars = [c for c in chars if id(c) not in used and reg.contains(pymupdf.Point(c.cx, c.cy))]
        used.update(id(c) for c in dchars)
        elems.append(Elem("diagram", reg.y0, dg=dg, chars=dchars))

    # tables
    tables = find_tables(hs, vs, [d["region"] for d in diagrams])
    for t in tables:
        t.page = pno
        for cell in t.cells():
            cell.fill = next((col for r, col in fills
                              if r.contains(pymupdf.Point(cell.rect.x0 + 2, (cell.rect.y0 + cell.rect.y1) / 2))
                              and r.width < cell.rect.width + 4), None)
        for c in chars:
            if id(c) in used:
                continue
            p = pymupdf.Point(c.cx, c.cy)
            if t.bbox.contains(p):
                for cell in t.cells():
                    if cell.rect.contains(p):
                        cell.chars.append(c)
                        used.add(id(c))
                        break
        first = t.rows[0][0]
        if len(t.rows) == 1 and first.white_bold() and re.match(r"[A-Z]+-\d+", first.text()):
            ttl = t.rows[0][1] if len(t.rows[0]) > 1 else None
            elems.append(Elem("issue", t.bbox.y0, no=first.text(),
                              title=tokens_html(ttl.tokens(), bold=False) if ttl else "",
                              fill=first.fill))
        else:
            elems.append(Elem("table", t.bbox.y0, table=t))

    # code rows: full-width light shaded strips
    width = text_right - text_left
    code_fills = [(r, c) for r, c in fills
                  if r.width > 0.85 * width and 6 < r.height < 18 and min(c) > 200
                  and not any(t.bbox.intersects(r) for t in tables)]
    code_rows = []
    for r, col in code_fills:
        rc = [c for c in chars if id(c) not in used and r.y0 <= c.cy <= r.y1 and r.x0 - 2 <= c.cx <= r.x1 + 2]
        used.update(id(c) for c in rc)
        r_, g_, b_ = col
        kind = "del" if r_ > g_ + 10 else "add" if g_ > r_ + 6 else "ctx"
        code_rows.append(Elem("code", r.y0, y1=r.y1, chars=sorted(rc, key=lambda c: c.x0),
                              diff=kind, shaded=True))

    # remaining free text -> lines (monospace-only small lines become unshaded code rows)
    free = [c for c in chars if id(c) not in used]
    for ln in group_lines(free):
        vis_ln = [c for c in ln if not c.c.isspace()]
        if not vis_ln:
            continue
        mono_share = sum(1 for c in vis_ln if c.mono or c.c in ARROWS) / len(vis_ln)
        mono_sizes = [c.size for c in vis_ln if c.mono]
        y0 = min(c.y0 for c in vis_ln)
        y1 = max(c.y1 for c in vis_ln)
        if mono_share > 0.9 and mono_sizes and max(mono_sizes) < 8.0:
            code_rows.append(Elem("code", y0, y1=y1, chars=ln, diff=None, shaded=False))
            continue
        elems.append(Elem("line", y0, y1=y1, chars=ln, x0=min(c.x0 for c in vis_ln),
                          x1=max(c.x1 for c in vis_ln), right=text_right, left=text_left))
    elems.extend(code_rows)
    elems.sort(key=lambda e: e.y)
    for e in elems:
        e.page = pno
    return elems


# ----------------------------------------------------------------------------- rendering pieces
def code_line_html(text, ann):
    out = []
    ann_at = None
    if ann:
        m = re.search(r"\s(←)", text)
        if m:
            ann_at = m.start(1)
    for i, ch in enumerate(text):
        if ann_at is not None and i == ann_at:
            out.append('<span class="ann">')
        if is_wide(ch):
            out.append(f"<i>{esc(ch)}</i>")
        elif ch in ARROWS:
            out.append(f"<b>{ch}</b>")
        else:
            out.append(esc(ch))
    if ann_at is not None:
        out.append("</span>")
    return "".join(out)


def render_code(rows):
    """rows: code Elems of one block -> <pre> html."""
    vis = [c for r in rows for c in r.chars if not c.c.isspace()]
    if not vis:
        return ""
    widths = [c.x1 - c.x0 for c in vis if c.mono and c.c.isascii()]
    cw = statistics.median(widths) if widths else vis[0].size * 0.5
    left = min(c.x0 for c in vis)
    lines = []
    for r in rows:
        s, vcol = "", 0  # vcol: display columns used (wide chars take 2)
        for c in r.chars:
            if c.c.isspace():
                continue
            col = int(round((c.x0 - left) / cw))
            if col > vcol:
                s += " " * (col - vcol)
                vcol = col
            s += c.c
            vcol += 2 if is_wide(c.c) else 1
        lines.append(s.rstrip())
    diff = any(r.diff in ("add", "del") for r in rows)
    if not diff:
        ind = min((len(l) - len(l.lstrip()) for l in lines if l.strip()), default=0)
        lines = [l[ind:] for l in lines]
        body = "\n".join(code_line_html(l, ann=True) for l in lines)
        return f'<pre class="code">{body}</pre>'
    parts = []
    for r, l in zip(rows, lines):
        k = r.diff or "ctx"
        parts.append(f'<span class="dl {k}">{code_line_html(l, ann=False)}\n</span>')
    return f'<pre class="code diff"><span class="dw">{"".join(parts)}</span></pre>'


def render_diagram(dg, chars):
    root = dg["root"]
    inner = dg["inner"]
    # legend swatch colour -> kind class
    legend_items = []
    sw_sorted = sorted(dg["legend"], key=lambda rc: rc[0].x0)
    lchars = [c for c in chars if c.cy > root.y1]
    for i, (r, col) in enumerate(sw_sorted):
        nxt = sw_sorted[i + 1][0].x0 if i + 1 < len(sw_sorted) else 1e9
        lab = [c for c in lchars if r.x1 < c.cx < nxt]
        # chars drawn inside a swatch (e.g. "GB") belong to the swatch
        lab = [c for c in lab if not any(o.contains(pymupdf.Point(c.cx, c.cy)) for o, _ in sw_sorted)]
        text = tokens_text(join_lines_tokens([chars_to_tokens(l) for l in group_lines(lab)]))
        legend_items.append((col, text))

    def kind_of(col):
        best = None
        for lc, text in legend_items:
            if color_dist(lc, col) < 40:
                best = text
                break
        if best is None:
            return "k-none"
        low = best.lower()
        for words, cls in KIND_WORDS:
            if any(w in low for w in words):
                return cls
        return "k-none"

    boxes = [r for r, _ in inner if r.width > 25 and r.height > 18]
    tags = [r for r, _ in inner if r not in boxes]
    colors = {id(r): c for r, c in inner}
    rects = [(r, colors[id(r)]) for r in boxes]
    dchars = [c for c in chars if root.contains(pymupdf.Point(c.cx, c.cy))]

    def parent_of(r):
        cands = [o for o, _ in rects if o != r and o.contains(r)]
        return min(cands, key=lambda o: o.get_area()) if cands else None

    children = {}
    for r, _ in rects:
        children.setdefault(id(parent_of(r)) if parent_of(r) else 0, []).append(r)

    def own_chars(r):
        subs = children.get(id(r), [])
        return [c for c in dchars if r.contains(pymupdf.Point(c.cx, c.cy))
                and not any(s.contains(pymupdf.Point(c.cx, c.cy)) for s in subs)]

    def render_box(r):
        col = dict((id(a), b) for a, b in rects)[id(r)]
        k = kind_of(col)
        oc = own_chars(r)
        gb = any(r.contains(t) for t in tags) and any(
            "".join(c.c for c in oc if any(t.contains(pymupdf.Point(c.cx, c.cy)) for t in tags)).strip())
        oc = [c for c in oc if not any(t.contains(pymupdf.Point(c.cx, c.cy)) for t in tags)]
        lines = group_lines(oc)
        texts = [tokens_text(chars_to_tokens(l)) for l in lines]
        name = texts[0] if texts else ""
        module = texts[1] if len(texts) > 1 else ""
        title = f"{name} : {module}" if module else name
        subs = sorted(children.get(id(r), []), key=lambda s: (round(s.y0 / 10), s.x0))
        flex = max(1, round(r.width / 100))
        gbcls = " gb" if gb else ""
        tag = '<span class="gbtag">GB</span>' if gb else ""
        if subs:
            inner_html = "".join(render_box(s) for s in subs)
            return (f'<div class="blk {k} grp{gbcls}" style="flex:{flex} 1 200px" title="{esc(title)}">'
                    f'<div class="nm">{esc(name)}</div><div class="in">{inner_html}</div>{tag}</div>')
        mod = f'<span class="more">{esc(module)}</span>' if module else ""
        return (f'<div class="blk {k} leaf{gbcls}" style="flex:{flex} 1 108px" title="{esc(title)}">'
                f'<span class="nm">{esc(name)}{mod}</span>{tag}</div>')

    root_lines = group_lines([c for c in dchars if not any(b.contains(pymupdf.Point(c.cx, c.cy)) for b in boxes)])
    root_name = tokens_text(chars_to_tokens(root_lines[0])) if root_lines else ""
    tops = sorted(children.get(0, []), key=lambda s: (round(s.y0 / 10), s.x0))
    body = "".join(render_box(r) for r in tops)
    leg = []
    for col, text in legend_items:
        if "graybox" in text.lower() or "그레이박스" in text:
            leg.append(f'<span><span class="sw gbsw"></span>{esc(text)}</span>')
        else:
            cls = " bbsw" if kind_of(col) == "k-bb" else ""
            leg.append(f'<span><span class="sw{cls}" style="background:#%02x%02x%02x"></span>{esc(text)}</span>' % col)
    legend = f'<div class="legend">{"".join(leg)}</div>' if leg else ""
    return f'<div class="die"><div class="rootnm">{esc(root_name)}</div><div class="in">{body}</div></div>{legend}'


# ----------------------------------------------------------------------------- document builder
class Builder:
    def __init__(self, elems):
        self.elems = elems
        self.out = []
        self.nav = []
        self.title = None
        self.sev = {}          # issue id -> 상/중/하
        self.in_article = False
        self.article_tables = 0
        self.para = []         # line Elems of the current paragraph
        self.items = []        # [(tokens-lines)] of the current list
        self.code = []
        self.last = None       # kind of the last emitted block (for table continuation)
        self.last_table = None
        self.has_summary = False
        self.section_n = 0
        self.prescan()

    # -- summary severities first, so issues and coverage links can use them
    def prescan(self):
        for e in self.elems:
            if e.kind == "table" and self.is_summary(e.table):
                self.has_summary = True
                for row in e.table.rows[1:]:
                    t = [c.text() for c in row]
                    if len(t) >= 2 and t[1] in SEV_CLASS:
                        self.sev[t[0]] = t[1]

    @staticmethod
    def header_texts(t):
        return [c.text().replace(" ", "") for c in t.rows[0]]

    def is_summary(self, t):
        h = self.header_texts(t)
        return "NO" in h and "심각도" in h

    def is_cov(self, t):
        h = self.header_texts(t)
        return any(re.fullmatch(r"[MX]\d+", x) for x in h)

    # -- flushing
    def flush_para(self):
        if self.para:
            toks = join_lines_tokens([chars_to_tokens(l.chars) for l in self.para])
            h = tokens_html(toks)
            if h:
                self.out.append(f"<p>{h}</p>")
                self.last = "p"
            self.para = []

    def flush_list(self):
        if self.items:
            lis = "".join(f"<li>{tokens_html(join_lines_tokens(it))}</li>" for it in self.items)
            self.out.append(f"<ul>{lis}</ul>")
            self.items = []
            self.last = "ul"

    def flush_code(self):
        if self.code:
            self.out.append(render_code(self.code))
            self.code = []
            self.last = "pre"

    def flush(self):
        self.flush_para()
        self.flush_list()
        self.flush_code()

    def close_article(self):
        self.flush()
        if self.in_article:
            self.out.append("</article>")
            self.in_article = False

    # -- blocks
    def heading2(self, text):
        self.close_article()
        key = text.replace(" ", "")
        if key in SECTION_IDS:
            sid, label = SECTION_IDS[key]
        elif key.startswith("부록"):
            sid, label = "sec-appendix", "부록"
        else:
            self.section_n += 1
            sid, label = f"sec-{self.section_n}", text
        self.nav.append((sid, label))
        self.out.append(f'<h2 id="{sid}">{esc(text)}</h2>')
        self.last = "h2"

    def issue(self, e):
        self.close_article()
        sev = self.sev.get(e.no) or (sev_of_color(e.fill) if e.fill else None) or "중"
        cls = SEV_CLASS.get(sev, "sm")
        up = ('<a class="up" href="#sec-summary" title="요약 표로 돌아가기">↑ 요약</a>'
              if self.has_summary else "")
        self.out.append(f'<article class="issue {cls}"><h3 class="ihead" id="{e.no.lower()}">'
                        f'<span class="no">{esc(e.no)}</span><span class="ttl">{e.title}</span>{up}</h3>')
        self.in_article = True
        self.article_tables = 0
        self.last = "ihead"

    def vlinks(self, text):
        parts = []
        for vid in re.findall(r"[A-Z]-\d{3}", text):
            cls = SEV_CLASS.get(self.sev.get(vid, ""), "")
            parts.append(f'<a class="vl {cls}" href="#{vid.lower()}">{vid}</a>')
        return ", ".join(parts)

    def table(self, t):
        self.flush()
        # continuation of the previous table across a page break
        lt = self.last_table
        if (self.last == "table" and lt is not None and lt.page == t.page - 1
                and lt.ncols == t.ncols and self.header_texts(lt) == self.header_texts(t)):
            lt.rows.extend(t.rows[1:])
            self.out[-1] = self.render_table(lt)
            return
        if (self.last == "table" and lt is not None and lt.page == t.page - 1
                and lt.ncols == t.ncols and not all(c.all_bold() for c in t.rows[0])):
            lt.rows.extend(t.rows)
            self.out[-1] = self.render_table(lt)
            return
        self.out.append(self.render_table(t))
        if self.in_article:
            self.article_tables += 1
        self.last = "table"
        self.last_table = t

    def render_table(self, t):
        summary, cov = self.is_summary(t), self.is_cov(t)
        meta = self.in_article and self.article_tables == 0 and not summary
        rows = t.rows
        head = all(c.all_bold() or not c.text() for c in rows[0]) and any(c.text() for c in rows[0])
        overview = not head and any(c.label() for c in t.cells())
        width = t.bbox.width
        # narrow columns -> nw
        ncol = t.ncols
        col_w = [0.0] * ncol
        col_len = [0] * ncol
        for r in rows:
            k = 0
            for c in r:
                if c.colspan == 1 and k < ncol:
                    col_w[k] = c.rect.width
                    col_len[k] = max(col_len[k], len(c.text()))
                k += c.colspan
        nw = [col_w[k] < 0.16 * width and col_len[k] <= 10 for k in range(ncol)]

        cls = "grid" + (" summary" if summary else " cov" if cov else " overview" if overview
                        else " meta" if meta else "")
        html_rows = []
        body_rows = rows[1:] if head else rows
        if head:
            ths = []
            k = 0
            for c in rows[0]:
                n = " nw" if c.colspan == 1 and k < ncol and nw[k] else ""
                span = f' colspan="{c.colspan}"' if c.colspan > 1 else ""
                ths.append(f'<th class="{c.align()}{n}"{span}>{tokens_html(c.tokens(), bold=False)}</th>')
                k += c.colspan
            html_rows.append(f"<thead><tr>{''.join(ths)}</tr></thead>")
        trs = []
        for r in body_rows:
            tds = []
            rowsev = None
            vid = r[0].text() if r else ""
            k = 0
            for c in r:
                text = c.text()
                n = " nw" if c.colspan == 1 and k < ncol and nw[k] else ""
                span = f' colspan="{c.colspan}"' if c.colspan > 1 else ""
                al = c.align()
                inner = tokens_html(c.tokens(), bold=False)
                if overview and c.label():
                    tds.append(f"<th{span}>{inner}</th>")
                elif text in SEV_CLASS and (sev_of_color(c.text_color()) or summary or meta):
                    rowsev = text
                    tds.append(f'<td class="al-c nw sev {SEV_CLASS[text]}"{span}>{esc(text)}</td>')
                elif c.label() or (meta and k == 0 and c.all_bold()):
                    tds.append(f'<td class="al-c nw lab"{span}>{inner}</td>')
                elif summary and text == "보기" and re.fullmatch(r"[A-Z]-\d+", vid):
                    tds.append(f'<td class="{al}{n}"{span}><a href="#{vid.lower()}">보기</a></td>')
                elif cov and text == "OK":
                    tds.append(f'<td class="{al}{n} ok"{span}>OK</td>')
                elif cov and text in ("-", "–"):
                    tds.append(f'<td class="{al}{n} na"{span}>-</td>')
                elif re.fullmatch(r"([A-Z]-\d{3})(\s*,\s*[A-Z]-\d{3})*", text) and (cov or k > 0):
                    tds.append(f'<td class="{al}{n}"{span}>{self.vlinks(text)}</td>')
                else:
                    tds.append(f'<td class="{al}{n}"{span}>{inner}</td>')
                k += c.colspan
            ds = f' data-sev="{SEV_KEY[rowsev]}"' if summary and rowsev else ""
            trs.append(f"<tr{ds}>{''.join(tds)}</tr>")
        html_rows.append(f"<tbody>{''.join(trs)}</tbody>")
        table = f'<table class="{cls}">{"".join(html_rows)}</table>'
        if summary:
            counts = {"h": 0, "m": 0, "l": 0}
            for r in body_rows:
                for c in r:
                    if c.text() in SEV_KEY:
                        counts[SEV_KEY[c.text()]] += 1
                        break
            total = sum(counts.values())
            table = ('<div class="sevfilter" role="group" aria-label="심각도 필터">'
                     f'<button type="button" class="on" data-sev="all">전체 {total}</button>'
                     f'<button type="button" class="fh" data-sev="h">상 {counts["h"]}</button>'
                     f'<button type="button" class="fm" data-sev="m">중 {counts["m"]}</button>'
                     f'<button type="button" class="fl" data-sev="l">하 {counts["l"]}</button></div>'
                     + table)
        return table

    def line(self, e):
        vis = [c for c in e.chars if not c.c.isspace()]
        text = tokens_text(chars_to_tokens(e.chars))
        size = max(c.size for c in vis)
        all_bold = all(c.bold for c in vis)
        coloured = all(not is_black(c.color) for c in vis)
        if all_bold and coloured and size >= 9.6:
            self.heading2(text)
            return
        if all_bold and coloured and len(text) <= 40:
            self.flush()
            self.out.append(f"<h4>{esc(text)}</h4>")
            self.last = "h4"
            return
        if text.startswith("•") or text.startswith("·  "):
            self.flush_para()
            self.flush_code()
            chars = [c for c in e.chars if c.c != "•"]
            while chars and chars[0].c.isspace():
                chars = chars[1:]
            self.items.append([chars_to_tokens(chars)])
            self.item_x = min((c.x0 for c in chars if not c.c.isspace()), default=e.x0)
            self.prev_line = e
            return
        if self.items and e.x0 >= getattr(self, "item_x", 0) - 2 and e.x0 > e.left + 4:
            self.items[-1].append(chars_to_tokens(e.chars))
            self.prev_line = e
            return
        self.flush_list()
        self.flush_code()
        if self.para:
            p = self.para[-1]
            same_page = p.page == e.page
            gap = e.y - p.y1 if same_page else 0
            short = p.x1 < p.right - 25
            if short or abs(e.x0 - self.para[0].x0) > 3 or gap > (p.y1 - p.y) * 0.9:
                self.flush_para()
        self.para.append(e)
        self.last = "p"

    def code_row(self, e):
        self.flush_para()
        self.flush_list()
        if self.code:
            p = self.code[-1]
            if p.page == e.page and (e.y - p.y1 > 4 or p.shaded != e.shaded):
                self.flush_code()
        self.code.append(e)

    def diagram(self, e):
        self.flush()
        self.out.append(render_diagram(e.dg, e.chars))
        self.last = "diagram"

    def build(self):
        for e in self.elems:
            if e.kind == "h1":
                self.title = self.title or e.text
            elif e.kind == "issue":
                self.issue(e)
            elif e.kind == "table":
                self.table(e.table)
            elif e.kind == "code":
                self.code_row(e)
            elif e.kind == "diagram":
                self.diagram(e)
            elif e.kind == "line":
                self.line(e)
        self.close_article()
        return self


def convert(src, dst, title=None):
    doc = pymupdf.open(src)
    if doc.needs_pass:
        sys.exit("PDF is password protected; decrypt it first (e.g. qpdf --decrypt).")
    elems = []
    for i, page in enumerate(doc):
        elems.extend(analyse_page(page, i))
    b = Builder(elems).build()
    title = title or b.title or (doc.metadata or {}).get("title") or Path(src).stem
    css = (ASSETS / "report.css").read_text(encoding="utf-8")
    js = (ASSETS / "report.js").read_text(encoding="utf-8")
    nav = "".join(f'<a href="#{sid}">{esc(label)}</a>' for sid, label in b.nav)
    page_text = "".join(c for e in elems if e.kind == "line" for c in (ch.c for ch in e.chars))
    lang = "ko" if any(is_hangul(c) for c in page_text[:5000]) else "en"
    out = (f'<!DOCTYPE html>\n<html lang="{lang}">\n<head>\n<meta charset="utf-8">\n'
           f'<meta name="viewport" content="width=device-width, initial-scale=1">\n'
           f'<title>{esc(title)}</title>\n<style>\n{css}</style>\n</head>\n<body>\n'
           f'<nav class="top"><span class="brand">{esc(title)}</span>{nav}</nav>\n<main>\n'
           f'<h1>{esc(title)}</h1>\n' + "\n".join(b.out) +
           f'\n</main>\n<script>\n{js}</script>\n</body>\n</html>\n')
    Path(dst).write_text(out, encoding="utf-8")
    return len(doc), len(b.nav), sum(1 for e in elems if e.kind == "issue")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pdf")
    ap.add_argument("-o", "--output", help="output .html (default: next to the PDF)")
    ap.add_argument("--title", help="document title (default: the PDF's banner title)")
    a = ap.parse_args()
    dst = a.output or str(Path(a.pdf).with_suffix(".html"))
    pages, sections, issues = convert(a.pdf, dst, a.title)
    size = Path(dst).stat().st_size / 1024
    print(f"Wrote {dst} ({pages} pages -> {sections} sections, {issues} issues, {size:.0f} KB)")


if __name__ == "__main__":
    main()
