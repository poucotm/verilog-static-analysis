#!/usr/bin/env bash
# 사용법: make_report.sh reports/<top>_review_<날짜태그>.md     결과 파일로 보고서 .md를 만들고 PDF 변환·점검까지
#         make_report.sh reports/pdf/<top>_report_<날짜태그>.md 이미 있는 보고서 .md를 다시 변환·점검만 (고친 뒤)
# 요약 표(NO·심각도·내용 + 검토자가 채우는 리뷰·analysis-spec 반영·조치 칸)는 같은 이름의 .xlsx로도 만든다 (make_xlsx.py).
# 보고서 .md = 결과 파일의 첫 줄(제목)을 "# <TOP> RTL Analysis Report"로 바꾸고, 템플릿의 부록을 붙인 것.
# 결과 파일은 읽기만 한다. 남은 "(측정 중)"은 보고서 .md에서만 "측정 불가"로 바꾼다.
# 종료 코드: build_pdf.sh와 같음 (0 성공, 1 입력 오류, 2 도구 없음, 3 한글 폰트 없음, 그 밖은 변환 오류).
#           0이면 이어서 check_pdf.py를 실행하고, 그 출력 마지막 줄이 "점검 결과: …"다.
set -uo pipefail

in="${1:?사용법: make_report.sh reports/<top>_review_<날짜태그>.md}"
[ -f "$in" ] || { echo "파일 없음: $in" >&2; exit 1; }
dir="$(cd "$(dirname "$0")/.." && pwd)"
base="$(basename "$in" .md)"

case "$base" in
  *_report_*)
    rep="${in%.md}"
    ;;
  *_review_*)
    top="${base%_review_*}"; tag="${base##*_review_}"
    rep="$(dirname "$in")/pdf/${top}_report_${tag}"
    mkdir -p "$(dirname "$rep")"
    {
      echo "# $(printf '%s' "$top" | tr '[:lower:]' '[:upper:]') RTL Analysis Report"
      tail -n +2 "$in" | sed 's/(측정 중)/측정 불가/g'
      echo
      sed -n '/^## 부록/,$p' "$dir/assets/report_template.md"
    } > "$rep.md"
    ;;
  *)
    echo "파일 이름이 <top>_review_<날짜>.md 또는 <top>_report_<날짜>.md 형식이 아님: $in" >&2; exit 1
    ;;
esac
echo "보고서: $rep.md"
py="$(command -v python || command -v python3)"
"$py" "$dir/scripts/make_xlsx.py" "$rep.md"

bash "$dir/scripts/build_pdf.sh" "$rep.md"; e=$?
echo "build exit=$e"
[ $e = 0 ] || exit $e
"$py" "$dir/scripts/check_pdf.py" "$rep.md" "$rep.pdf"
