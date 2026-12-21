# 사용법: python make_xlsx.py reports/<top>_review_<태그>/<top>_report_<태그>.md
# 보고서 .md의 "## 요약" 표에서 NO, 심각도, 내용을 읽어 같은 이름의 .xlsx를 만든다.
# 시트: A3부터 NO | 심각도 | 이슈 항목 | 리뷰 | analysis-spec 반영 | 조치 (뒤 세 칸은 검토자가 채운다).
# 심각도 칸은 PDF와 같은 색(상 빨강, 중 주황, 하 녹색) 바탕에 흰 굵은 글자로 칠한다.
# 같은 이름의 .xlsx가 이미 있으면 검토자가 채운 세 칸을 NO 기준으로 옮겨 담는다 (덮어써서 잃지 않게).
import re
import sys
from pathlib import Path

try:
    from openpyxl import Workbook, load_workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
except ImportError:
    print("엑셀 요약: openpyxl 없음, 건너뜀 (pip install openpyxl)")
    sys.exit(0)

HEAD = ["NO", "심각도", "이슈 항목", "리뷰", "analysis-spec 반영", "조치"]
SEV_FILL = {"상": "B03A2E", "중": "D4730B", "하": "2E7D5B"}  # header.tex의 sevhigh/sevmid/sevlow
KEEP = HEAD[3:]  # 검토자가 채우는 칸
WIDTH = {"A": 10.63, "B": 10.63, "C": 80.63, "D": 80.63, "E": 20, "F": 20}


def cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def read_summary(md):
    lines = md.read_text(encoding="utf-8").splitlines()
    try:
        i = next(n for n, l in enumerate(lines) if l.strip() == "## 요약")
    except StopIteration:
        return None
    rows, head = [], None
    for l in lines[i + 1:]:
        if l.startswith("## "):
            break
        if not l.lstrip().startswith("|"):
            continue
        c = cells(l)
        if head is None:
            head = c
        elif not all(re.fullmatch(r":?-+:?", x) for x in c):
            rows.append(dict(zip(head, c)))
    return rows


def read_kept(xlsx):
    """이미 있는 엑셀에서 NO별로 검토자가 채운 칸을 읽는다."""
    if not xlsx.exists():
        return {}
    kept = {}
    try:
        ws = load_workbook(xlsx, data_only=True).active
    except Exception:
        return {}
    col = None
    for row in ws.iter_rows(values_only=True):
        vals = ["" if v is None else str(v).strip() for v in row]
        if col is None:
            if "NO" in vals and "리뷰" in vals:
                col = {h: vals.index(h) for h in vals if h}
            continue
        no = vals[col["NO"]] if col["NO"] < len(vals) else ""
        if not no:
            continue
        got = {}
        for h in KEEP:
            j = next((col[k] for k in col if h in k or (h == "analysis-spec 반영" and "반영" in k)), None)
            if j is not None and j < len(vals) and vals[j]:
                got[h] = vals[j]
        if got:
            kept[no] = got
    return kept


def main():
    md = Path(sys.argv[1])
    rows = read_summary(md)
    if rows is None:
        print("엑셀 요약: '## 요약' 없음, 건너뜀")
        return
    out = md.with_suffix(".xlsx")
    kept = read_kept(out)

    wb = Workbook()
    font = Font(name="D2Coding", size=11)
    wb._fonts[0] = font  # 시트 기본 글꼴 (빈 셀도 D2Coding)
    wb._named_styles["Normal"].font = font
    ws = wb.active
    ws.title = "요약"
    for col, w in WIDTH.items():
        ws.column_dimensions[col].width = w

    side = Side(style="thin")
    box = Border(left=side, right=side, top=side, bottom=side)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)

    data = [HEAD]
    for r in rows:
        no = r.get("NO", "")
        k = kept.get(no, {})
        data.append([no, r.get("심각도", ""), r.get("내용", "")] + [k.get(h, "") for h in KEEP])
    if not rows:
        data.append(["", "", "발견된 이슈 없음", "", "", ""])
    for r, vals in enumerate(data, start=3):
        for c, v in enumerate(vals, start=1):
            cell = ws.cell(row=r, column=c, value=v.replace("`", "") or None)
            cell.border = box
            cell.alignment = center
            cell.font = font
            if r > 3 and c == 2 and v in SEV_FILL:
                cell.fill = PatternFill("solid", fgColor=SEV_FILL[v])
                cell.font = Font(name="D2Coding", size=11, bold=True, color="FFFFFF")

    try:
        wb.save(out)
    except PermissionError:
        print(f"엑셀 요약: {out} 저장 실패 (Excel에서 열려 있음). 닫은 뒤 보고서를 다시 만들면 생성됨")
        return
    note = f", 검토 내용 {len(kept)}건 유지" if kept else ""
    print(f"엑셀 요약: {out} ({len(rows)}건{note})")


if __name__ == "__main__":
    main()
