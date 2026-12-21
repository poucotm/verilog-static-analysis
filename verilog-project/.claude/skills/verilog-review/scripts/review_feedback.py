# 사용법: python review_feedback.py --top <top>            반영 후보 출력 (없으면 아무것도 출력하지 않음)
#         python review_feedback.py --top <top> --apply    후보를 analysis-spec.md의 "## 리뷰 반영" 절에 붙임
# reports/ 아래 <top>_report_*.xlsx (이전 보고서 요약 엑셀)에서
# "analysis-spec 반영" 칸에 체크(V, O, Y, ✓ 등)가 있고 "리뷰" 칸에 내용이 있는 줄을 찾는다.
# analysis-spec.md에 이미 같은 태그([<엑셀 이름> <NO>])가 있는 줄은 이미 반영한 것으로 보고 뺀다.
# 엑셀은 읽기만 한다.
import argparse
import re
import sys
from pathlib import Path

CHECK = {"v", "o", "y", "ok", "ㅇ", "✓", "✔", "☑", "○", "◯", "●", "√"}
SPEC = Path("analysis-spec.md")
SECTION = "## 리뷰 반영"


def text(v):
    return "" if v is None else re.sub(r"\s*\n\s*", " / ", str(v).strip())


def scan(top):
    try:
        from openpyxl import load_workbook
    except ImportError:
        return [], "openpyxl 없음: 이전 보고서 엑셀의 리뷰를 확인하지 못함 (pip install openpyxl)"
    found = []
    files = sorted(p for p in Path("reports").rglob(f"{top}_report_*.xlsx") if not p.name.startswith("~$"))
    for f in files:
        try:
            wb = load_workbook(f, read_only=True, data_only=True)
        except Exception as e:
            print(f"엑셀 읽기 실패: {f} ({e.__class__.__name__})")
            continue
        for ws in wb.worksheets:
            col = None
            for row in ws.iter_rows(values_only=True):
                vals = [text(v) for v in row]
                if col is None:
                    if "NO" in vals and "리뷰" in vals and any("반영" in v for v in vals):
                        col = {
                            "no": vals.index("NO"),
                            "sev": vals.index("심각도") if "심각도" in vals else None,
                            "title": next((vals.index(h) for h in ("이슈 항목", "내용") if h in vals), None),
                            "review": vals.index("리뷰"),
                            "mark": next(i for i, v in enumerate(vals) if "반영" in v),
                        }
                    continue
                get = lambda k: vals[col[k]] if col[k] is not None and col[k] < len(vals) else ""
                if get("no") and get("review") and get("mark").lower() in CHECK:
                    found.append({"file": f.stem, "no": get("no"), "sev": get("sev"),
                                  "title": get("title"), "review": get("review")})
        wb.close()
    done = SPEC.read_text(encoding="utf-8") if SPEC.exists() else ""
    return [r for r in found if f"[{r['file']} {r['no']}]" not in done], None


def line(r):
    return f"- [{r['file']} {r['no']}] {r['review']} (이전 이슈: {r['sev']} {r['title']})"


def apply(items):
    old = SPEC.read_text(encoding="utf-8") if SPEC.exists() else "# 분석 스펙\n"
    add = "\n".join(line(r) for r in items)
    if re.search(rf"^{re.escape(SECTION)}\s*$", old, re.M):
        # 절이 이미 있으면 그 절의 끝(다음 "## " 앞 또는 파일 끝)에 붙인다
        m = re.search(rf"^{re.escape(SECTION)}\s*$", old, re.M)
        nxt = re.search(r"^## ", old[m.end():], re.M)
        cut = m.end() + nxt.start() if nxt else len(old)
        head, tail = old[:cut].rstrip("\n"), old[cut:]
        new = f"{head}\n{add}\n" + (f"\n{tail}" if tail else "")
    else:
        new = f"{old.rstrip()}\n\n{SECTION}\n{add}\n"
    SPEC.write_text(new, encoding="utf-8", newline="\n")
    print(f"analysis-spec.md '{SECTION}'에 {len(items)}건 반영:")
    print(add)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", required=True)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    items, err = scan(a.top)
    if err:
        print(err)
    if not items:
        if a.apply:
            print("반영할 리뷰 없음")
        return
    if a.apply:
        apply(items)
        return
    print(f"[리뷰 반영 후보] {len(items)}건")
    for r in items:
        print(f"{r['file']} | {r['no']} | {r['sev']} | {r['title']} | 리뷰: {r['review']}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
