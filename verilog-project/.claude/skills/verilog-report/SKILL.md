---
name: verilog-report
description: Turns a verilog-review result file (reports/<top>_review_<tag>/<top>_review_<tag>.md) into a PDF report, an HTML copy, and a summary Excel in the same folder, named with the top module and tag. Writes, without blank pages, a boxed title (<TOP> RTL Analysis Report), an overview table with TOP, source folder, block function, analyzed source, analysis time, rule version, model, effort, elapsed time, and token usage, a die-layout design-structure figure, a summary table with V-001 numbers, 상/중/하 severity, short content, and view links, and per-issue details starting with a [number | title] table and a table with severity and related signals plus a code-location row. The report body and all user-facing responses are in Korean. Always use this skill when the user mentions a report, PDF, summarizing or sharing review results, or Korean requests such as 보고서, PDF, 결과 정리, 리뷰 결과 공유, or asks for a report after a verilog-review analysis.
---

# Verilog Analysis Report

Turn a `verilog-review` result into a PDF report. The report is named with **the top module name and the date**.
This skill only makes the report. It never re-analyzes or changes the analysis result.

**Complete example: `assets/report_template.md`** (relative to this skill folder). The report has the same structure and the same Markdown syntax as this example. In the normal flow (section 5) the report is assembled from the result file by `scripts/make_report.sh`, so **do not Read the template**; open it only when the result file is broken and the report has to be fixed by hand.

## Language

- **The report is written in Korean**, exactly like `assets/report_template.md`. Every response to the user, including the PDF-tool question (5.1) and the final report (section 6), is in Korean.
- Korean text shown in this skill inside backticks, code blocks, quote blocks, or example tables is an **exact literal**. Copy it as is; do not translate it. The only English text in the report is the title line `# <TOP> RTL Analysis Report`.
- The Lua filters (`assets/*.lua`) find the overview table, the severity colors, and heading styles by the Korean names (`항목`, `내용`, `분석시간`, `룰 버전`, `상`/`중`/`하`, …), so a translated name breaks the PDF layout.

---

## 1. Input

- The **most recent** of `reports/<top>_review_<tag>/<top>_review_<tag>.md`, where `<tag>` is `<YYYYMMDD>-<n>` (by date; on the same day, the largest `<n>`). `<top>` is the top module name set in this session.
- If the user names a specific result file, use that.
- If there is no result file, do not make a report; tell the user to run `verilog-review` first.
- Do not ask the user for extra information to write the report.

## 2. Output files

- All outputs go into the result file's folder and reuse its tag: `reports/<top>_review_20261023-1/<top>_review_20261023-1.md` → `reports/<top>_review_20261023-1/<top>_report_20261023-1.md` / `.pdf` / `.html` / `.xlsx`
- `make_report.sh` makes the `.html` from the PDF right after the PDF is built (`scripts/pdf_to_html.py`, styling from `assets/report.css` and `assets/report.js`, needs PyMuPDF; the script installs it with `pip` by itself when it is missing, printing one line). It prints only `HTML: <path>` or one failure line; **never Read or check the HTML**. A failed HTML conversion does not stop the report.
- `make_report.sh` also writes `<top>_report_<tag>.xlsx` (`scripts/make_xlsx.py`): the summary table from A3 as `NO | 심각도 | 이슈 항목 | 리뷰 | analysis-spec 반영 | 조치`, all cells bordered, centered, wrapped, font D2Coding. Each 심각도 cell is filled with the PDF severity color (상 red, 중 orange, 하 green) with bold white text. The last three columns are for the reviewer: a checked `analysis-spec 반영` cell (V, O …) with a `리뷰` makes the next analysis ask whether to add that review to `analysis-spec.md` (`verilog-review` 3.0 step 0). The Excel is built from the report `.md` (a shortened title is reflected). When an Excel with the same name exists, the reviewer's three cells are carried over by NO. If the file is open in Excel or `openpyxl` is missing, it prints one line and the PDF is still made.
- Rebuilding from the same result file overwrites the report with the same name (it is the same analysis).

---

## 3. Report structure

Do not change the order. The report always ends with the appendix `부록: 점검 ID와 심각도 기준` (3.7). **Do not force page breaks (`\newpage` is forbidden); write the content continuously.** Sections are separated by heading levels.

| Markdown | PDF look | Used for |
|------|------|------|
| `#` | white text on a navy box + copper line below | report title (once, at the top) |
| `##` | navy heading + thick line below | sections: 분석 개요, 설계 구조, 요약, 상세, 점검 커버리지, 블랙박스 확인 사항, 부록 |
| `###` | black-bordered table `[ V-001 \| 제목 ]`. The number cell has the severity color background (상 red, 중 orange, 하 green); the title cell has a light tint of the same color | one issue (`### V-001 제목 {#v-001}`) |
| `####` | bold navy text, top margin | items within an issue (요약, 발생 가능한 문제 …) |

- The issue title table's severity color is looked up automatically from the severity cell of the summary table (`assets/issue-head.lua`). Severity characters (상/중/하) in tables are colored the same way.

### 3.1 Title and overview
```markdown
# <TOP> RTL Analysis Report

## 분석 개요

| 항목 | 내용 |
|:--:|------------------------------------------|
| TOP | `<top>` |
| 소스 폴더 | `<경로>` |
| 블록 기능 | … |
| 이슈 | 총 n건 (상 n / 중 n / 하 n) |
| 블랙박스 | n개: `모듈` |
| 그레이박스 | n개: `모듈` (graybox 폴더, 흐름 분석만) |
| 분석 소스 | 총 n개 파일, n줄 |
| 참고 스펙 | `analysis-spec.md` |
| 분석시간 | YYYY-MM-DD HH:MM |
| 룰 버전 | v<버전> @ POUCO |
| 사용모델 | … |
| 노력 | … |
| 소요시간 | … |
| 토큰 사용량 | … |
```
- `<TOP>` in the title is the top module name in **all uppercase** (e.g., if top is `rx_top`, `# RX_TOP RTL Analysis Report`). Do not change the rest of the title.
- **The PDF layout is changed automatically by the conversion filter** (`assets/table-grid.lua`). Write the Markdown as a plain two-column table.
  - First row: `TOP | 소스 폴더` laid out as cells on one line
  - Middle rows: one `항목 | 내용` per line (블록 기능, 이슈, 블랙박스, 그레이박스, 분석 소스, 참고 스펙 in that order; 참고 스펙 only if it is in the result file)
  - Last three rows: `분석시간 | 룰 버전`, `사용모델 | 노력`, `소요시간 | 토큰 사용량`, each laid out as cells on one line
  - The filter recognizes the overview table by the header `| 항목 | 내용 |` and picks the first and last three rows by item name. So **write the header and item names exactly as in the example**.
- **Copy the overview table from the result file as is.** The TOP value in the table is the original module name (case preserved).
  - If `(측정 중)` remains in the result file (the measurement script did not run), those cells say "측정 불가" (`make_report.sh` replaces them in the report only).
  - Copy the 참고 스펙 row if the result file has it; never create it otherwise.
  - 분석 소스, 분석시간, 룰 버전, 사용모델, 노력, 소요시간, 토큰 사용량 are **the values at analysis time**. Never replace them with the version/model at report time, or with the time/tokens spent on the report.
  - The 룰 버전 value has the form `v<버전> @ POUCO`. If the result file was made under older rules and lacks `@ POUCO`, keep the version and only append ` @ POUCO`.
  - If the result file was made under older rules and has no table, with basic info on one line, build the table from that content. Leave out rows not in the result file (분석 소스, 블록 기능, 사용모델, 노력, 소요시간, 토큰 사용량, etc.); never make them up.
- Do not create a separate cover page.

### 3.2 Design structure (설계 구조)
Copy the result file's `hier` code block and the one line under it (clock, reset, FSM) as is.
- In the PDF it is drawn like a chip die layout: submodule boxes nested in a grid inside the top box (`assets/die-layout.lua`).
- Colors are brown/red tones, different for each block-kind tag (`[CTRL]` `[BUF]` `[DP]` `[IF]` `[CLK]` `[BB]`). A legend for only the kinds used is added under the figure. Black boxes are grayish-brown dashed boxes. Grayboxes (`[GB]`) keep their block-kind color and are marked with a dash-dot border and a `GB` label at the top right, and "Graybox (흐름 분석만)" is added to the legend.
- Depth is reduced automatically so the figure stays within half a page. Hidden sub-instance counts appear as `+n` in the box.
- Do not reduce the `hier` depth by hand or change tags. Leave instances without tags as they are.

### 3.3 Summary (요약)
Copy the result file's summary table as is.

```markdown
## 요약

| NO | 심각도 | 내용 | 상세 |
|:--:|:--:|:------------------------------------------:|:--:|
| V-001 | 상 | srst 해제 직후 init 처리 후 ready가 1로 남아 입력 데이터 유실 | [보기](#v-001) |
```
- Use only these four columns. No location, classification code, or confidence columns.
- If the result file was made under older rules and its summary table has a 위치 column, copy it as is (do not move columns).
- Order by number (the result file already numbers them 상 → 중 → 하).
- If a title wraps onto two lines in the table (more than 45 Korean characters), shorten it while keeping the symptom words.
- "보기" is a link to that issue's details.
- If there are 0 issues, write "발견된 이슈 없음" instead of the table.

### 3.4 Details (상세)
Under `## 상세`, write each issue with a `###` heading, continuously. No page breaks between issues.

````markdown
### V-001 srst 해제 직후 init 처리 후 ready가 1로 남아 입력 데이터 유실 {#v-001}

| 심각도 | 관련 신호 |
|:--:|------------------------------------------|
| 상 | `srst`, `init`, `state`, `ready` |
| 위치 | `rx_ctrl.v:97` |

#### 심각도 근거

상-2: …

#### 요약

…

#### 발생 가능한 문제

…

#### 문제 설명

…

#### 신호 흐름

init → state → ready → 출력 ready

#### 발생 조건

…

- 문제가 되지 않는 조건: …
- 의도 확인: …

#### 사이클 표

```
cycle | 0 | 1 | 2 |
...
```

- cycle 1: …

#### 수정 제안

```diff
-  ...
+  ...
```

수정 후: …
````

- The anchor `{#v-001}` must match the summary table's `[보기](#v-001)` (lowercase).
- Each item gets a `####` heading with its content as a new paragraph below. Items appear spaced apart in the PDF.
- The top table has the header `심각도 | 관련 신호`, the row with the severity and signals, and then a `위치 | file:line` row. Copy it from the result file as is (a result file made under older rules with a `위치` column is copied as is too).
- **Code locations (`file:line`) only in the 위치 row.** The rest of the body uses signal names only.
- Do not show confidence.
- Copy "심각도 근거" from the result file as is, condition number and sentence (e.g., `상-2: …`). The meaning of condition numbers is in the appendix.
- Leave out items not in the result file; never create empty items. This includes the "문제가 되지 않는 조건" / "의도 확인" lines under 발생 조건: copy the ones the result file has.
- An issue may have both "사이클 표" and "근거". Copy both, in the result file's order, together with the per-cycle reading lines under the cycle table, the label line above each diff block, and the "수정 후" line below the diff. Do not rewrite the prose of the result file.

### 3.5 Coverage (점검 커버리지)
Under `## 점검 커버리지`, copy the result file's two tables (module × M1–M15, inter-module × X1–X4) as is.
- Issue cells are links to details, like `[V-001](#v-001)`. `-` means not applicable, `OK` means checked with no issue.
- If the result file has no such section (made under older rules), leave it out of the report too.

### 3.6 Black-box items (블랙박스 확인 사항)
Under `## 블랙박스 확인 사항`, copy the result file's table. Link related issues like `[V-002](#v-002)`. If there are no black boxes, leave out this section (the overview's 블랙박스 cell says "없음").

### 3.7 Appendix (부록: 점검 ID와 심각도 기준)
At the very end of the report, add `## 부록: 점검 ID와 심각도 기준`. Copy its content **as is** from the appendix of `assets/report_template.md` (do not change it based on the analysis result).
- Check ID table: names of M1–M15, X1–X4
- Severity condition table: 상-1–3, 중-1–7, 하-1–5 (same content as `verilog-review` section 7 "심각도 판정 절차")

---

## 4. Writing principles

- **Faithful to the source**: do not change numbers, judgments, severities, titles, or locations from the result file (shortening an overly long title is the only exception). Draw no new conclusions in the report.
- **Compact**: do not say the same thing twice. Issue descriptions go only as far as needed to understand the situation before opening the code.
- **Wording**: do not overuse "~일 수 있다". Only when the outcome depends on a condition, state that condition clearly.
- No internal working expressions (tool run logs, etc.).

### Markdown rules (directly tied to the PDF look)
- Never use `\newpage`. The conversion script automatically prevents a heading from being left alone at the bottom of a page.
- On conversion, tables become **grid tables spanning the full text width**. Short columns (NO, 심각도, 위치, etc.) fit their content; the remaining columns share the rest.
- Alignment is set with `:` in the separator line: center `:--:`, left `---`.
- For a column that should be wide, write a long run of `-` in the separator (the summary table's 내용 column, the black-box table's condition column).
- No line breaks inside table cells.
- Cycle tables and diffs must be in code blocks (```). Max 90 characters per line.
- Fix proposals go in a ```` ```diff ```` code block. In the PDF, `-` lines (code before) are red text on a light red background, `+` lines (proposed code) green text on a light green background, other lines on a gray background (`assets/code-block.lua`).
- All code blocks (cycle tables, text tables, diffs) are drawn on a character grid: ASCII and spaces are 1 cell, Korean characters 2 cells. So text tables inside code blocks align exactly in the PDF if you **count one Korean character as two ASCII characters wide**.

---

## 5. PDF generation

**Keep the number of calls small.** Every tool call re-reads the whole conversation (about 150K tokens after an analysis), which costs far more than any single step here. The normal flow is **one Bash call, then the final report** (section 6). Do not look at the template, the result file, the report `.md`, or any page image; the scripts check everything.

- **Right after `verilog-review`**, that skill's measurement call (its 3.6 step 2) already runs `make_report.sh`, so the report is made without loading this skill. This skill is loaded only when that output shows a problem, or when the user asks for a report by itself.
- **When the user asks for a report by itself**, run:
  ```bash
  bash .claude/skills/verilog-report/scripts/make_report.sh reports/<top>_review_<tag>/<top>_review_<tag>.md
  ```

1. **What `make_report.sh` does** (in one call):
   - writes the report `.md`: the result file with the first line replaced by `# <TOP> RTL Analysis Report`, `(측정 중)` cells replaced by `측정 불가` (3.1), and the appendix (3.7) copied from `assets/report_template.md`. The result file is only read.
   - converts it with `build_pdf.sh` and prints `build exit=<n>`; if 0, converts the PDF to `.html` (`pdf_to_html.py`, one output line) and checks the PDF with `check_pdf.py`.
   - Given a report `.md` (`reports/<top>_review_<tag>/<top>_report_<tag>.md`) instead of a result file, it only converts and checks again. Use this after fixing the report `.md`.
   - `build_pdf.sh` makes a `.pdf` with the same name: body 9pt, margins 12mm, title box, grid tables, section/issue/item heading styles, design-structure figure.
   - **Characters missing from the fonts** (e.g., `↛`, `∧`, `☐`) are handled by the script: it reads xelatex's warnings, draws those characters with the Korean body font or, failing that, with D2Coding, and converts again (`글꼴 대체 후 다시 변환: …`). Only a character no font has is printed as `글꼴에 없는 글자: …`.
   - **Fonts: the bundled fonts in `assets/fonts/` are used directly by path.** The output looks the same on any PC, and no font installation is needed.
     | Use | Font | License |
     |------|------|------|
     | Body Korean | Pretendard (88% horizontal compression) | OFL |
     | Body Latin | Roboto Condensed | Apache 2.0 |
     | Code blocks (Latin and Korean) | D2Coding (Korean exactly 2 Latin cells) | OFL |
   - If bundled font files are missing, it picks similar fonts installed on the PC and prints a warning (Korean: narrow fonts → Pretendard/Spoqa/Noto etc. compressed to 88%; Latin: condensed fonts; code: D2Coding → Consolas etc.). The look may then differ slightly between PCs.
   - Do not delete or rename the font files and license files (`OFL-*.txt`, `LICENSE-*.txt`) in `assets/fonts/`.
   - `check_pdf.py` checks the PDF **with text, not page images**. It prints only the page count and problems, ending with `점검 결과: 문제 없음` or `점검 결과: 문제 n건`:
     - blank or nearly empty pages in the middle
     - broken characters
     - summary-table rows that do not come out on one line (title wrapped → shorten the title)
     - code-block lines (cycle tables, diffs) wider than the page (cut off on the right → shorten or split the line)
     - "보기" links without a matching `{#v-…}` heading
     - page 1: the title box and 분석 개요, the overview rows merged two items to a line, the design-structure figure drawn as a figure (no `[CTRL]`-style tags left as text) with 요약 starting by page 2
2. **Handling the output** (decide from the output alone):
   - `build exit=0`, `점검 결과: 문제 없음`, and no `글꼴에 없는 글자` line: done. Go straight to the final report (section 6) in the next response. Do not Read the PDF or the report.
   - `점검 결과: 문제 n건` or `글꼴에 없는 글자`: fix **only the lines named, in the report `.md`** (`reports/…/…_report_….md`), then run `make_report.sh` on that report `.md`, editing and rerunning **in one Bash call** (e.g., `sed -i` then the command). **Never edit the result file** (`reports/…/<top>_review_….md`); the report must not change the analysis result. Read a page image only when a problem's cause cannot be found from the script output (then only that page).
   - `build exit=2` (tools missing), `3` (no Korean font): **ask the user** following 5.1.
   - Other errors (LaTeX errors, etc.): if the error message shows something fixable in the Markdown, fix the report `.md` and rerun as above in one call; if it still fails, finalize the `.md` as the report and tell the user the error.
   - If it printed `pdftotext 없음`, do not install anything: Read pages 1–3 of the PDF instead and check what is visible there.
3. If `.md` editing is needed, keep it to the problem lines: the report body must stay faithful to the result file (section 4).
4. On Windows, run with Git Bash. The `폰트: … — 번들 글꼴(assets/fonts)` line in the conversion log shows whether the bundled fonts were used.

### 5.1 When the environment cannot make a PDF
If tools or Korean fonts are missing and a PDF cannot be made, with the `.md` report already written, **ask the user once** (in Korean) and proceed by the answer. Never install without asking.

Question (send in Korean as is):
> PDF 변환에 필요한 <부족한 항목: 스크립트 출력 그대로>이(가) 없습니다.
> 1. 필요한 도구를 설치하고 PDF를 만들기 (예상: 설치 수백 MB, 첫 변환 2~3분)
> 2. 설치하지 않고 Markdown 보고서(`<md 경로>`)로 마치기

- **If 2 is chosen**: finalize the `.md` as the report and go to the final report (section 6).
- **If 1 is chosen**: install only what is missing with the commands in the table below, then run `make_report.sh` on the report `.md` again, in the same Bash call as the install commands when possible.
  - If an install command fails or lacks permission, stop trying and finalize the `.md` as the report, with the error.
  - If after installation `command -v` still cannot find it (PATH not updated), the script looks in known install paths automatically. If that still fails, tell the user to restart Claude Code in a new terminal.
- If 2 was already chosen in the same session, do not ask again; produce the `.md`.

| Environment | pandoc | xelatex | Korean font |
|------|--------|---------|-----------|
| Windows | `winget install --id JohnMacFarlane.Pandoc --exact --scope user --silent --accept-package-agreements --accept-source-agreements` | `winget install --id MiKTeX.MiKTeX --exact --scope user --silent --accept-package-agreements --accept-source-agreements` then `initexmf --set-config-value="[MPM]AutoInstall=1"` | not needed (bundled fonts) |
| macOS | `brew install pandoc` | `brew install --cask basictex` then `sudo tlmgr install xetexko fvextra titlesec colortbl extsizes newunicodechar pgf` | not needed (bundled fonts) |
| Ubuntu/Debian | `sudo apt-get install -y pandoc` | `sudo apt-get install -y texlive-xetex texlive-lang-korean texlive-latex-extra texlive-pictures` | not needed (bundled fonts) |

- MiKTeX's `AutoInstall=1` makes it download needed LaTeX packages during conversion, so the first conversion takes a while.
- If Claude cannot run a command that needs `sudo`, ask the user to run it themselves with `! <command>`.

---

## 6. Final report

Tell the user only the following, briefly, in Korean.
- the result folder path (it holds the PDF, `.html`, and summary `.xlsx`; if no PDF could be made, the `.md` path and the reason)
- count per severity and titles of severity "상" issues
