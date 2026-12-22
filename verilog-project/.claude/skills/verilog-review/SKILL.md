---
name: verilog-review
description: Statically analyzes Verilog/SystemVerilog RTL by reading code only (no tools) to find latent problems that are visible only by following relationships between signals and signal flow across cycles. Proves output corruption, hangs/deadlocks, wrong FSM states, lost/duplicated events, reset/initialization-dependent misbehavior, buffer overflow from late backpressure, reordered or miscounted data, arithmetic overflow/truncation, unsafe clock gating, and unoptimized structure (area, latency/throughput such as idle cycles and serialization, and power such as registers missing a load enable) with cycle tables, and reports them with V-001 numbers, 상/중/하 severity, and short symptom-oriented titles. Does not cover lint-level issues or simple missing signals, and never runs simulators, lint, or synthesis tools. Always analyzes the whole design from the session's source folder and top; modules without a definition are black boxes, and modules inside a graybox folder are grayboxes used only for flow analysis. All user-facing responses and output files are in Korean. Always use this skill when the user mentions Verilog code review, bug hunting, latent problems, signal flow, hangs, wrong states, optimization, power, clock gating, CDC, re-analysis, or Korean requests such as 코드 리뷰, 버그 찾기, 잠재 문제, 신호 흐름, 멈춤, 최적화, 전력, 클럭 게이팅, 분석을 시작해줘, 재분석, "다시 봐줘".
---

# Verilog Static Signal-Flow Analysis

## Language

- **Everything the user sees is written in Korean**: every response, the pre-check questions (3.0), the final report (3.6), and the whole result file (section 7).
- Korean text shown in this skill inside backticks, code blocks, quote blocks, or example tables is an **exact literal**. Copy it as is; do not translate it. This includes the result-file headings (`## 분석 개요`, `## 설계 구조`, `## 요약`, `## 상세`, `## 점검 커버리지`, `## 블랙박스 확인 사항`), the overview item names, the `####` item names, severity words (상/중/하), condition numbers (`상-1` …), and fixed phrases such as `(측정 중)`, `측정 불가`, `(사용자 지정)`, `확인함, 문제 없음`, `발견된 이슈 없음`, `보기`.
- The `verilog-report` skill and `session_usage.py` find table rows and headings by these Korean names, so a translated name breaks the PDF and the measurement step.

## 0. Goal

Find, **by reading code only**, problems that pass lint and rarely show up in simulation.
Follow not a single signal but the **relationships between signals** and the **paths that flow across cycles**, to find defects and inefficiencies that appear only when specific conditions coincide.

### Problems to find
| Problem | Examples |
|------|----|
| Output corruption | data corruption, misaligned values, wrong order (reordering across transactions), wrong arithmetic result (overflow, truncation, sign handling), wrong flag, leftover values from the previous transaction mixed into the next, wrong beat count / `tlast` position, output valid withdrawn or data changed before it is accepted |
| Hang / deadlock | waiting for an event that never comes, mutual wait, ready/valid deadlock, counter never reaches its target, a gated clock that can never be turned on again |
| Wrong state | unintended transition, undefined encoding, state out of sync with another FSM/counter, no way back |
| Lost / duplicated events | missed pulse, level re-triggers, request handled twice, request without response, CDC loss, buffer overflow because backpressure arrives too late |
| Reset/init-dependent misbehavior | spurious event right after reset, unreset value mixed into control, inconsistency after partial reset, asynchronous reset released without a synchronizer |
| Not optimized | latency/throughput loss from idle cycles, serialization, or missing pipelining; duplicated logic/registers; logic with no effect on results; wider-than-needed bit widths; long combinational paths; power wasted by registers, operators, or memories that toggle while their result is unused |

This classification is only a viewpoint for analysis. Do not write a classification code or column in the result file. Instead, **describe the symptom in words in the title and in "발생 가능한 문제".**

**Out of scope** (do not raise as issues)
- Lint level: syntax, style, naming, sensitivity list, mixed blocking/non-blocking, bit-width warnings by themselves (a value that really exceeds its width for a reachable input is in scope: 4.14)
- Simple missing signals: unused signals, unconnected ports, declared-only signals. Raise them only if they combine with other signals into a scenario leading to one of the problems above, or if they waste resources even after synthesis. An unused enable/valid-like signal is a clue that a condition was forgotten where it should have been used (4.9 C "Missing register enable"): follow it before dismissing it.

---

## 1. Principles

- **No tools**: do not run simulators, lint, synthesis, or formal tools. Do not create testbench or assertion files. Only read and search files.
- **Analyze the comment-free copy only**: the analysis reads `reports/.nocomment/`, a copy of the source folder with every comment blanked out (3.0 (1) step 0). Line numbers are the same as the original. Never open or Grep the original `.v` `.sv` `.vh` `.svh` files (or include files `.inc` `.h` `.vinc` `.svi`) in the source folder, not even for the fix diff: the diff is written from the copy (section 7 "Fix proposal"). Code comments are never evidence or design intent.
  - Pragma comments (`synopsys`, `synthesis`, `pragma`, `translate_off`/`translate_on`, `full_case`, `parallel_case`, etc.) are kept in the copy. Read and apply them: code between `translate_off` and `translate_on` is not hardware.
  - Paths in the result file (위치, coverage, notes) are the original paths in the source folder, not `reports/.nocomment/…`.
  - **Always pass `reports/.nocomment` as the path of every Glob and Grep.** A folder whose name starts with `.` is skipped by searches from the project folder, and such a search would find only the original files with comments.
- **Static proof**: evidence is code and cycle tables. A cycle table is the default evidence for every issue, optimization issues included; only an issue with nothing happening over time (duplicated logic, excess width, depth of a combinational path) uses a value or structure table instead (section 6). For area/timing optimization issues, give structural evidence (duplicate locations, value-range calculation, number of operations on the path); for cycle optimization, give a current vs. improved cycle comparison and the added cost; for power, give the width involved and the share of cycles in which the load or toggling is unneeded.
- **Think in relationships**: not "this signal is wrong" but "the relationship that A and B must hold breaks under this condition".
- **Trace back from the symptom**: fix the symptom first, then work backward to the inputs and conditions needed to produce it. Check that those conditions are actually **reachable**.
- **Raise only what you can prove**: if you cannot show a reachable path or structural evidence, do not raise it.
  - If it may not be a problem depending on design intent, say so in one sentence in "문제 설명".
  - If it depends on the spec, a black box, or external input conditions, state in "문제 설명" under which condition it becomes a problem, and also put black-box conditions in "블랙박스 확인 사항".
  - Do not show a separate confidence level.
- **External input assumption**: unless the spec (`analysis-spec.md`) constrains them, assume top inputs may arrive in any order and timing allowed by the protocol. If the spec constrains them, follow the constraint.
- Do not assume design intent. Read the spec first (code comments are not read; see "Analyze the comment-free copy only").
  - The spec is the file `analysis-spec.md` in the project folder, plus the submodule spec files it links (see "## 서브모듈 스펙" below). `analysis-spec.md` is read **as is (no copy, no comment stripping) at session start, before the first guide** (CLAUDE.md). Everything inside `<!-- -->` (writing guide and examples) is ignored: never interpreted, used as evidence, or counted. If nothing is left outside the comments, there is no spec. Read it again only if the user says it changed.
  - The `## TOP` section gives the top module name only. It is not a constraint and is not counted.
  - Behavior listed under the spec's "의도된 동작" (intended behavior) is not raised as an issue by itself. Other problems caused by that behavior are raised.
  - If spec items have IDs (constraint `C1`, intended behavior `I1`, analysis request `R1`, etc.), cite the ID in the issue's 문제 설명 / 심각도 근거 and in the user report (e.g., "스펙 C2에 따라 중간 beat의 부분 wkeep은 가정하지 않음").
  - If the spec has "성능 목표" (performance targets), use them as the baseline for optimization (4.9) judgments.
  - If the spec has "전력 목표" (power targets) or says whether the synthesis tool inserts clock gating automatically, use that as the baseline for power (4.9 C) judgments.
  - The spec's **"## 리뷰 반영"** section holds reviewer notes on issues of an earlier report, added from that report's summary Excel (3.0 step 0). Each line is `- [<excel name> <NO>] <review> (이전 이슈: <severity> <title>)`. The V-number is the **earlier** report's number, not this analysis's. Read each line by its meaning: a statement that an input never arrives or a condition never occurs is a constraint; "의도된 동작" or "문제 아님" is an intended behavior (that behavior is not raised again by itself); a request to look at something is an analysis request. If this analysis finds the same problem anyway (e.g., the review's condition does not remove it), raise it and say in 문제 설명 which review line it relates to and why it still holds. Report the result for each line in the 3.6 user report, like analysis requests.
  - The spec's **"## 서브모듈 스펙"** section links spec files for submodules, one per line: `- <path>` or `- <module> : <path>`. The path is relative to the project folder and may point outside it (e.g., `../rx_ctrl/analysis-spec.md`, another project's spec); a linked path is an access the user asked for, so Read only that file there (no Glob, Grep, or listing around it). Read the linked files in 3.0 step 5 (one parallel Read batch, as is, no copy), ignoring everything inside `<!-- -->` like `analysis-spec.md`. A linked file uses the same sections as `analysis-spec.md`:
    - **Which module**: with `- <path>` only, the module is the one named in the linked file's `## TOP` section (read the same way as the top spec's TOP). With `- <module> : <path>`, the written module wins; if the linked file's TOP names a different module, put it under **확인 필요**. If the TOP is missing, empty, or ambiguous and no module is written, put it under **확인 필요** and do not use that link.
    - Its `## 리뷰 반영` lines are used as that module's spec items (read as in the bullet above). Its `## 서브모듈 스펙` section is ignored (links are one level only).
    - Its items apply **only to that module, at every instance of it**:
      - **입력 & 파라미터 조건**: constraints on that module's input ports and parameters. Analyze the module's internal logic under them (the same as the external input assumption above, at that module's boundary). If a parent visibly drives the port so that the constraint breaks, on a path the top spec allows, raise it at the parent's driving line as a spec–code difference and do not decide which side is right.
      - **출력 조건**: what that module's outputs must meet; check it like the top's output conditions.
      - **의도된 동작, 성능·전력 목표, 요청 사항**: as for the top spec, limited to that module. Report each request in the 3.6 user report with the module name in front (`rx_ctrl: …`). Cite IDs as `<module> 스펙 C2`.
      - For a black box or gray box, the linked spec is that module's known behavior (section 5 "What is known"); do not raise issues inside it, only use it to judge the analyzed modules around it.
      - If the top spec and a submodule spec say different things about the same signal, put it under **확인 필요** in 3.0 and follow the user's answer.
  - Never skip the spec's **"분석 요청 사항"** (analysis requests; the same applies if the heading is "요청 사항" or "추가 요청 사항"). Check them (the check order stays as in 3.3). Report each request on one line in the 3.6 user report: the V-number if an issue came out, otherwise "확인함, 문제 없음" with a one-line reason.
- **Read only**: never modify RTL. Show fixes only as diffs in the result file, complete enough to apply as they are (section 7 "Fix proposal").
- **Analysis scope**: analyze only Verilog files under the session's source folder. Modules unreachable from top are not analyzed; only list them as "top 미사용 모듈".
- **The source folder defaults to `source`.** If the user does not name a source folder, use `source` and show it in the 3.0 pre-check as `소스 폴더: source (기본값)`. If `source` does not exist, do not analyze; ask for the source folder.
- If top is not set by the user or by the spec's `## TOP`, do not start; send the session-start guide from CLAUDE.md (TOP 안내 when no spec Top).

---

## 2. Result File

- Create **exactly one** analysis result file: **`reports/<top>_review_<tag>/<top>_review_<tag>.md`**, in its own folder (`<top>` is the top module name; `<tag>` is `<YYYYMMDD>-<n>`, the analysis date and a sequence number). The Write tool creates the folder.
- `<n>` starts at `0` and counts up for each analysis of the same top on the same day: the first is `-0`, then `-1`, `-2` (one more than the largest existing `<n>` for that top and date). Never overwrite an existing folder or file.
- The report `.md`, `.pdf`, `.html`, and summary `.xlsx` (`<top>_report_<tag>.*`) are made in the same folder by `make_report.sh`.
- Do not save working notes such as relationship or flow tables as separate files.
- Do not consult previous result files. Analyze everything from the current code every time.
- **Re-analysis in the same session is a full analysis.** Earlier working notes, tables, coverage cells, issues, and conclusions in this conversation are not used, even if they are still in context. Reread every source file, rebuild every 3.2 table from scratch, and judge every cell again. Do not check earlier issues off as "fixed" and stop there: an earlier issue being gone says nothing about the rest of the code. A re-analysis takes about as long as the first one.
- Follow the format in section 7. The format is designed so that `verilog-report` can turn it into a PDF as is.

---

## 3. Procedure

### 3.0 Pre-check (before analysis, mandatory)
Once top is set (and the source folder, `source` by default), show the composition below and ask for confirmation **before the actual analysis**. **Do not start the analysis until the user confirms the composition is correct.** Record the start time (step 0 of 3.1) only after that answer: 소요시간 counts only the actual analysis, not the pre-check scan or the time spent waiting for the answer. There is no question about the PDF report: it is **always** made after the analysis (3.6).

**(1) Quick composition scan** — do not read logic; only skim module definitions and instances.
0. **Make the comment-free copy and scan the composition in one Bash call** — this is the first step after the user asks to start the analysis (never at session start or before the guide):
   ```bash
   py=$(command -v python || command -v python3); "$py" .claude/skills/verilog-review/scripts/strip_comments.py --src <source folder> --out reports/.nocomment --top <top>; "$py" .claude/skills/verilog-review/scripts/review_feedback.py --top <top>
   ```
   - `review_feedback.py` reads (never writes) the earlier reports' summary Excel files (`reports/**/<top>_report_*.xlsx`) and prints rows whose `analysis-spec 반영` cell is checked (V, v, O, o, Y, ✓ …) and whose `리뷰` cell is filled, skipping rows already in `analysis-spec.md`. It prints nothing when there are none; then go on to step 1 with no extra step.
   - **If it prints `[리뷰 반영 후보] n건`**, ask this before the composition table, and wait for the answer (send in Korean as is; one line per candidate, `<NO> (<severity>) <title> → <review>`):
     > 이전 보고서 엑셀에서 analysis-spec 반영으로 체크된 리뷰 n건이 있습니다.
     > - V-001 (상) <제목> → <리뷰> (`<엑셀 이름>`)
     > analysis-spec.md에 반영할까요? 반영하면 `## 리뷰 반영` 절에 붙이고 이번 분석의 스펙으로 씁니다.
     - "OK", "네", "ㅇㅇ", "반영해" → run `"$py" .claude/skills/verilog-review/scripts/review_feedback.py --top <top> --apply` (it appends the lines and prints them; do not Read `analysis-spec.md` again: the printed lines are the change), then continue with steps 1–5 and show the composition table **in the same response** as the result of the apply call. Count the appended lines in step 5.
     - "아니", "안 해", "No" → do not change the spec; continue with steps 1–5 and the composition table.
     - If the user names only some (e.g., "V-001만"), apply all with `--apply`, then remove the lines not chosen from `analysis-spec.md` with one Edit, in the same response.
   - If it prints `openpyxl 없음` or `엑셀 읽기 실패`, do not install anything: mention it on one line under the composition table and go on.
   - It deletes and rebuilds `reports/.nocomment/` every time (same folder structure, so `graybox/` stays; include files `.inc` `.h` `.vinc` `.svi` are copied too), then prints `[구성 스캔]` from the copy, so commented-out modules and instances are not counted: files with line counts (`[graybox]` marks), module/interface definitions, instances per module (module, instance name, `file:line`), `` `include `` files (`(사본에 없음)` when missing), and the classification followed from top (분석 / 그레이박스 / 블랙박스 / 미사용 / 중복 정의, with hierarchical instance paths). If top has no definition, it prints the modules that nothing instantiates.
   - **Steps 1–4 use this output; do not Glob, Grep, or Read files to repeat them.** Each extra call re-reads the whole conversation.
   - If Python is missing, do not analyze: tell the user that Python is needed to make the comment-free copy, and stop.
1. Files and line counts: from the scan's `파일` list.
2. Module → file table: from `모듈 정의`. Modules in files inside a `graybox` folder are grayboxes (section 5.5).
3. Modules in use: from `인스턴스` and `분류`. The scan finds `<module> [#(...)] <instance> [array] (` statements and skips statements starting with keywords, so function/task calls are not counted. Only when a line is ambiguous (e.g., an instance inside a `` `ifdef `` or a macro), read those lines, **all ambiguous lines in one call** (e.g., one `sed -n '12,20p;88,95p' <file>` per file, chained in one Bash call).
4. Classify:
   - **분석** (analyzed): reachable from top, defined outside graybox
   - **그레이박스** (graybox): reachable from top, defined inside a graybox folder
   - **블랙박스** (black box): instantiated but with no definition in the source folder (vendor/IP vs. 미제공, section 5)
   - **미사용** (unused): defined but unreachable from top (not analyzed)
   - **확인 필요** (needs confirmation): duplicate definitions with the same name, `` `include `` files missing from the source folder, lines where it is unclear whether they are instances
5. **Check the spec**: use `analysis-spec.md` as read at session start (read it again if the user said it changed), ignoring everything inside `<!-- -->`, and count:
   - the number of constraint items (입력·출력 조건), intended behaviors, and analysis request items, and the number of `## 리뷰 반영` lines
   - if there is a `## 서브모듈 스펙` section, Read all linked files in one parallel batch and count the same items per module. A linked module that is not in this composition (not reachable from top), a missing file, or a link whose module cannot be decided (see section 1) goes under **확인 필요** and that link is not used.
   - if a signal or module name in the spec is not in the code (different name, or unclear which port it means), put it under **확인 필요**.
   - If the file does not exist or has nothing outside the comments, write "참고 스펙: 없음". With no spec, assume every input order/timing the protocol allows (section 1).
   - If the top the user named differs from the spec's `## TOP`, use the user's top and write it on the 참고 스펙 line (`스펙 TOP(<name>)과 다름`).

Message format (sent in Korean exactly like this; drop rows for categories that do not apply, and drop the 미사용 / 확인 필요 lines if there are none. Always write the 참고 스펙 line):
````
분석 구성 확인 — top: <top>, 소스 폴더: <경로>   ← 기본값이면 "source (기본값)"

```
┌────────────┬────────────────────┬────────────────────┬───────────────┐
│    구분    │        모듈        │        파일        │ 인스턴스 위치 │
├────────────┼────────────────────┼────────────────────┼───────────────┤
│ 분석       │ rx_top             │ rx_top.v           │ (top)         │
├────────────┼────────────────────┼────────────────────┼───────────────┤
│ 분석       │ rx_ctrl            │ rx_ctrl.v          │ rx_top.u_ctrl │
├────────────┼────────────────────┼────────────────────┼───────────────┤
│ 그레이박스 │ win_func           │ graybox/win_func.v │ rx_top.u_win  │
├────────────┼────────────────────┼────────────────────┼───────────────┤
│ 블랙박스   │ fifo_core (미제공) │ 정의 없음          │ rx_top.u_fifo │
└────────────┴────────────────────┴────────────────────┴───────────────┘
```

- 분석 n개 모듈 / n개 파일, 그레이박스 n개, 블랙박스 n개
- 미사용 (분석하지 않음): old_ctrl (old_ctrl.v)
- 참고 스펙: analysis-spec.md (제약 4개, 의도된 동작 1개, 분석 요청 2개, 리뷰 반영 1개)   ← 없으면 "없음 (모든 입력 타이밍 가정)"; 리뷰 반영이 없으면 그 항목은 뺀다
- 서브모듈 스펙: rx_ctrl (../rx_ctrl/analysis-spec.md: 제약 2개, 분석 요청 1개), fifo_core (specs/fifo_core_spec.md: 제약 1개, 출력 조건 2개)   ← `## 서브모듈 스펙` 링크가 없으면 이 줄은 뺀다
- 확인 필요: …   (예: 스펙의 `tready`가 s_axis_tready / m_axis_tready 중 어느 것인지 모호)
````
- **The table is drawn with box characters, not a Markdown table**, inside a ``` code block so it looks the same in any terminal or editor:
  - Order: 분석 → 그레이박스 → 블랙박스. Draw a `├─┼─┤` line between every row.
  - Column width = the longest cell in that column + one space on each side. Count Korean characters as 2 columns wide and ASCII as 1, so every `│` lines up.
  - Header cells are centered; body cells are left-aligned with one leading space.
- If a module is instantiated in several places, join the instance locations with `,` (if many, `외 n곳`).
- If there are many modules (more than 30), group analyzed modules per file into one row, but list every graybox, black box, unused, and needs-confirmation item.

**Question** — under the table above, ask only this and wait for the answer.
> 위 구성이 맞나요? 맞으면 다음으로 넘어갑니다.

**Handling the answer**
- **Never skip the composition check**, even if the request already mentions a PDF or report.
- "맞아", "네", "ㅇㅇ", "OK" mean the composition is correct. Start the analysis right away; ask nothing else.
- If the user says the composition is wrong, fix it, show the table again, and get confirmation again.  - Claude does not move files inside the source folder (CLAUDE.md general principles). If the user moves or adds files and asks to check again, rescan from the start. When `analysis-spec.md` is changed, read it again and redo step 5.
  - If the user says something like "이번 분석에서는 X를 그레이박스로 봐줘", follow it and append `(사용자 지정)` to the 그레이박스 cell of the result file's overview.
- If there are 확인 필요 items, do not analyze until the user decides (e.g., which of the duplicate definitions to use).
- Run the composition check on every re-analysis (files may have changed). Then analyze as in section 2 (re-analysis in the same session is a full analysis).

**After confirmation**
- Use the confirmed composition as is in steps 1–2 of 3.1. If you find something during analysis that differs from the confirmed composition (a missed instance, etc.), analyze according to the actual code and state what differed, separately, in the 3.6 user report.

### 3.1 Understand the structure
0. **Record the analysis start time and the existing result files in one call.** Before reading source files, run the command below and keep both outputs as working notes. The time is used in 3.6 to compute 분석시간, 소요시간, and 토큰 사용량. The folder list decides the result file's `<n>` (section 2), so **do not list `reports/` again before writing**. Run it in the first response after the user's last answer in 3.0, never during the pre-check. Read the source files in the same response (parallel calls).
   ```bash
   date -u +%Y-%m-%dT%H:%M:%SZ; date +%Y%m%d; ls -d reports/*_review_*/ 2>/dev/null
   ```
1. Build the module hierarchy by following instances from top. Start from the composition confirmed in 3.0. (This becomes the `hier` block in section 7 "설계 구조".)
2. Identify black boxes (section 5) and grayboxes (section 5.5). Use the classification confirmed in 3.0.
3. Summarize clock domains and reset structure (sync/async, release order, soft reset/flush).
4. Find every FSM (explicit state registers, and implicit states built from flag/counter combinations).
5. **Understand the block function.** Centered on top, summarize the following. This becomes the 블록 기능 cell of section 7 "분석 개요".
   - top's input/output interfaces (what it receives, what it sends out)
   - main data flow (input → processing → output)
   - roles of the main sub-blocks
6. **List parameter configurations.** For every module, list its parameters and every parameter-dependent branch (`generate if/case`, `if (PARAM …)` inside logic, widths and depths derived from parameters). Then list the configurations to check:
   - a module instantiated in the design: every parameter set its instances actually pass (one configuration per distinct set);
   - top (nobody instantiates it): every branch the code allows, unless the spec states the values in use;
   - if the spec states the values in use, those values.
   Every check in 3.3 is applied to **every listed configuration and every reachable branch**, not only to the default values. A problem that appears only with values no instance uses and the spec does not state is graded 하-1.

### 3.2 Build the relationship model (working notes, not saved)

**(1) Register update table** — for **every** register. Control registers (state, counter, flag, valid) get one row each. Data registers may be grouped into one row per pipeline stage or bus when they share the same update condition, but **none may be left out**.
| Register | Update conditions and priority | Load enable | Signals that decide the value | Reset / clear value | Readers |
- **Load enable**: the condition guarding the assignment, whatever its name. Write `매 클럭` if the register is assigned unconditionally. Every `매 클럭` row must be judged in M13 (4.9 C "Missing register enable"); do not fill the M13 cell before every such row has been judged.
- **Readers**: a register with no reader, especially a delayed enable/valid, is a clue (section 0, 4.9 C).
- **Reset / clear value**: the value set by reset and by every synchronous clear (clear, resync, flush, soft reset), or `없음`. Judge **every row** three times: (a) `없음` on a register used for control (mux select, FSM input, enable, valid, flag) → M1 (4.8); (b) a reset/clear value on a data register that is always overwritten before anything reads it (it never reaches an output or a decision) → M9 "Unneeded reset"; (c) `없음` on a register assigned in an always block that **has a reset branch** (assigned under `else` but not under `if (reset)`), control or data alike → M1 "Missing reset in a reset block" (4.8). Do not fill the M1 or M9 cell before every row has been judged.
- Use this table to check whether the conditions updating the same register overlap or leave combinations uncovered.

**(2) Event flow table** — for each control signal (valid, ready, req, ack, start, done, irq, flush, error, etc.)
| Event | Generation condition | Nature (pulse/level/sticky) | Latency | Consumption condition | How it is cleared on consumption |
- Check whether producer and consumer assume the same nature, and whether an event can be generated when the consumer cannot accept it.

**(3) Invariant list** — extract from code and spec the **relationships between signals that must always hold** for the design to be correct.
- Examples: `count == wr_ptr - rd_ptr`; if `out_valid` is 1 then `out_data` belongs to the same transaction; `state==IDLE` implies `busy==0`; `grant` is one-hot; if `FSM_A==WAIT` then `FSM_B` eventually raises `done`
- For each invariant, use the techniques in section 4 to ask "is there an input sequence that breaks it?". A breaking path is an issue candidate.

**(4) Operation list** — for **every** `function`, every `for` loop that builds logic, and every arithmetic or wide operator (`+`, `-`, `*`, shift by a variable, compare of 8 bits or more, variable index / part-select, priority chain of 4 or more `if-else if`)
| Operation | Inputs and width | Serial depth within one cycle | From (register / input port) → to (register / output port) | Where the result is used |
- **Serial depth**: count the operations a value passes through in series between two registers (or port to register). For a loop, depth = iterations × depth of one iteration when each iteration uses the result of the previous one (e.g., a running count that selects the write position). Use the default parameter values and also say how the depth grows with the parameter.
- None may be left out; operations of the same kind in a `generate`/loop may share one row.
- This list is the input to M9 (4.9 B) and M15 (4.14). Do not fill the M9 cell before every row has been judged for timing and compared with the other rows for duplication.

**(5) Clear event table** — for **every** event that clears, restarts, or aborts work in the middle (reset release, synchronous clear, resync, flush, abort, soft reset, error end), one row per event and side
| Event | Side | Cycles from the request until it takes effect and until it is released | What happens on this side during those cycles and in the first cycle after release |
- **Side**: write all three for each event: `입력` (input handshake: is ready/accept still given while the clear is pending, in effect, or just released, and is an item accepted then kept?), `출력` (an output item or handshake in flight: is it withdrawn before it is taken, is a frame left without its `last`?), `내부` (which state registers are cleared and which keep their value).
- A problem found on one side does not end the event: judge the other sides too.
- This table is the input to M11 (내부), M12 (items accepted and dropped on the `입력` side, items withdrawn or frames cut on the `출력` side), and M7 (control events). Do not fill those cells before every row has been judged.

### 3.3 Check checklist (fixed order)
To cover the same scope in the same order every session, follow the order below **exactly**. Do not skip or reorder.

**(1) Module order**
- Go through modules one by one in `hier` block order (depth-first from top, in the order instances appear in the source). Even if a module has several instances, check the module only once.
- Graybox modules get no in-module checks (M1–M15). Black boxes have no definition, so naturally none either. Both are handled only by X4 of the inter-module checks.

**(2) In-module checks** — apply M1 through M15 in order to every module, for every parameter configuration listed in 3.1 step 6 (each `generate` branch in use is read and checked; checking only the default branch is not enough).

| ID | Check | Technique |
|:--:|------|:--:|
| M1 | Reset/init: unreset registers used for control, registers missing from the reset branch of a reset block, the first cycles after reset release, reset release order between modules | 4.8 |
| M2 | FSM: transition table, overlapping/missing conditions, default, reachability, recovery | 4.1, 4.2 |
| M3 | Wait points: is the exit event guaranteed to come? Starvation by a fixed-priority arbiter | 4.4, 4.1 |
| M4 | Condition combinations/priority: overlaps and gaps among conditions updating the same register | 4.1 |
| M5 | Counters/pointers: boundaries, skipped compare values, paired counters | 4.6 |
| M6 | Data-control alignment: number of stages data / valid / sideband pass through, valid and data held until accepted, same-address read and write in one cycle | 4.5 |
| M7 | Event lifetime within one clock domain: pulse/level nature, loss/duplication | 4.7 |
| M8 | Optimization — cycles (latency/throughput) | 4.9 A |
| M9 | Optimization — area/timing | 4.9 B |
| M10 | Capacity/backpressure margin: is the remaining buffer space always enough for what still arrives before the stop signal takes effect? | 4.10 |
| M11 | Leftover state between transactions: does every transaction (after done, abort, error, flush, soft reset) start from the initial state? | 4.11 |
| M12 | Order/count conservation: output order = input order, output count = input count, one `last` per frame | 4.12 |
| M13 | Optimization — power: registers missing a load enable (not clock-gatable), toggling while the result is unused, activity while idle, memory enables, clock-gating opportunities and gating-friendly coding | 4.9 C |
| M14 | Clock-gating safety: wake-up condition, open/close timing, reset under gating, manual gating structure | 4.13 |
| M15 | Arithmetic value range: overflow of accumulators/sums/products, truncation on width change, signed/unsigned mixing, saturation boundaries, array index out of range | 4.14 |

**(3) Inter-module checks** — after finishing in-module checks for all modules, apply these from top in instance connection order. Each row is one module that has sub-instances (including top).

| ID | Check | Technique |
|:--:|------|:--:|
| X1 | Interface assumptions: does the parent honor the input conditions the child expects, and do both assume the same output latency/nature? Is the same configuration value used with the same value everywhere within one transaction? Does any valid depend combinationally on ready across the boundary? | 4.3 |
| X2 | Coupled-FSM deadlock: product states of FSM pairs exchanging signals | 4.3 |
| X3 | Clock domain crossings (CDC), asynchronous reset release synchronization | 4.7, 4.8 |
| X4 | Black box / graybox boundaries | 5, 5.5 |

**Which cell an issue goes in** — each problem has one owning check. Record it only there; the other cells stay `OK`.

| Problem | Owner |
|------|:--:|
| Clock domain crossing of any kind | X3 |
| Values left over after done / abort / flush / soft reset, inside one module | M11 |
| Only one of two modules reset/aborted, the other left mid-transaction | X2 |
| Unreachable FSM state | M2 |
| A wait whose exit event never comes (one side waits) | M3 |
| Two FSMs waiting for each other | X2 |
| A gated clock that is never turned on again | M14 |
| Data, valid, sideband of one item out of step | M6 |
| Buffer runs out of space | M10 |
| Stream data item lost, duplicated, or reordered | M12 |
| Control event (start, done, req, ack, irq) lost or handled twice | M7 |
| Counter/pointer/credit count or full/empty flag update inconsistency, including increment and decrement in the same cycle | M5 |
| Sticky flag set and clear in the same cycle | M7 |
| Any other register with two update conditions true at once | M4 |
| Computed value (sum, product, difference, scaled value) exceeding its width | M15 |
| Logic whose result is never used | M9 |
| Missing load enable, activity in cycles where the result is not used | M13 |
| Configuration value changing midway | X1 |
| Reset release order between modules | M1 of the module that receives the signal |
| Asynchronous reset released without a synchronizer in a clock domain | X3 |
| Output valid withdrawn, or its data/sideband changed, before the item is accepted | M6 |
| Same-address read and write in one cycle returning old data where new is expected, or the reverse | M6 |
| Input item taken without valid && ready (duplicated or stale item) | M12 |
| Combinational dependence between valid and ready across modules (valid waits for ready, loop through the parent) | X1 |
| Request starved forever by a fixed-priority arbiter | M3 |

**(4) Cell results** — after each check, record the result in the coverage table in your working notes. Each cell is one of three values.
- `-` : not applicable (e.g., M2 for a module without an FSM, M3 for a module with no wait point, M10 for a module without a buffer or backpressure, M11/M12 for a module that holds no per-transaction state / passes no stream of items, M13 for a purely combinational module, M14 for a module with no gated clock or clock enable, M15 for a module with no arithmetic, X2 for a module with only one child FSM)
- `OK` : checked, no issue
- `V-00n` : issue number (if a cell yields several issues, list them all like `V-001, V-004`)

**No limit on the number of issues.** There is no target or maximum count; raise every problem that is proven (3.4). The bar is the proof, not the count.
- A cell is `OK` only after its questions in (5) have been asked for **every** relevant row of that module (every FSM, wait point, counter, buffer, stream, configuration value, arithmetic result, `매 클럭` register) — not after the first candidate is dropped.
- **Do not stop a check at its first issue.** After a cell yields an issue, keep going through the remaining rows of that check; one cell can hold several issues.
- **Different root causes are different issues**, even if they show the same symptom or sit in the same module. Join problems into one issue only when one fix removes all of them.

Numbers are assigned in 3.5, so during checks use temporary names (e.g., `ctrl-M2-a`) and replace them with numbers after 3.5.
**Do not write the result file until every cell is filled.**

**(5) Questions to ask within each check** — for each check ID, ask the questions for the relevant problem and decide "a path exists / does not exist (with evidence)".

| Problem | Questions |
|------|------|
| Output corruption | Through which register/mux path does each output bit come? Are select and data based on the same cycle? Is any condition that changes the output unintended? |
| Hang / deadlock | At every wait point (wait state, counter wait, ready wait), is the exit event **guaranteed** to come? Could it have already passed before the wait, or be consumed/masked elsewhere? |
| Wrong state | For every state × transition-condition combination, is the next state as intended? What if two conditions are true at once? Does an undefined encoding recover? Can it fall out of sync with a related FSM/counter? |
| Lost/duplicated events | Is every event consumed exactly once each time it is generated? What if it arrives while the consumer is busy? Back to back? Across clock domains? |
| Reset dependence | For the first few cycles after reset release, are all control signals valid? Does a module released from reset earlier send signals to one still in reset? Is every asynchronous reset released through a synchronizer in each clock domain (X3)? |
| Handshake | Once valid is 1 and the item is not yet accepted, do valid, data, and sideband stay unchanged until valid && ready? Is every input item taken only in a valid && ready cycle? Does any valid depend combinationally on the ready it waits for? |
| Storage hazard | Can the same address be read and written in one cycle (RAM, register file, FIFO storage, empty FIFO fall-through)? Does the read return the value the logic expects? |
| Parameters | Has every check been applied to every parameter configuration and `generate` branch listed in 3.1 step 6? |
| Capacity | After the stop signal (ready low, almost_full) is raised, how many more items still arrive, and is there always room for them? |
| Leftover state | When a transaction ends (normally, by abort, error, flush, or soft reset), which registers keep their value, and does the next transaction read them before overwriting them? After a partial clear, are all related registers consistent? While a clear is pending, in effect, or just released, does the block still accept input it then drops, or withdraw output that was not taken? |
| Order/count | Can a later item overtake an earlier one on any path? Does the number of items going out equal the number that came in, with exactly one `last` per frame? |
| Config consistency | Is every use of a configuration value within one transaction based on the same sampled value? What if it changes midway? |
| Power | Which registers are assigned every clock with no enable although their input can change only after an enable/valid? Is there a delayed enable that nothing uses? Which registers, operator inputs, and memory enables change in cycles where their result is not used? What keeps running while the block is idle or disabled? Can one enable stop them? |
| Clock gating | Can the gate enable be produced while the gated clock is off? Is the clock open before the first data and until the last data has left? Are gated registers reset? |
| Arithmetic range | What are the largest and smallest values each computed result can take for reachable inputs, and does the register holding it have enough bits? Which bits are dropped on truncation, and can they be nonzero? Are signed and unsigned values mixed in one expression? |
| Optimization | How many cycles does one transaction take, and every how many cycles can the next input be accepted? Are there cycles that do nothing, or processing done sequentially that could overlap? Is the same value computed or stored twice? Is there logic that does not affect results? Are bit widths wider than the actual value range? Is a long operation path packed into one cycle? |

### 3.4 Proof
- For each functional candidate, build a reachable path as a cycle table from reset or from a normal state (section 6). For an arithmetic-range candidate (M15) that shows within one cycle, concrete input values and the resulting wrong value may replace the cycle table.
- For optimization candidates, also show a cycle table whenever the waste shows over time (idle cycles, loads or toggling in unneeded cycles, a condition that is never true in the cycle it is tested); otherwise write structural evidence as a value or structure table. For cycle candidates, write the current vs. improved cycle comparison and the added cost (4.9 A). For power candidates, write the width involved and the share of cycles in which the load or toggling is unneeded (4.9 C).
- If the path or evidence does not hold, drop the candidate. Do not record why it was dropped. That cell becomes `OK`.
- For each proven issue, decide severity and the condition number (e.g., `상-2`) with section 7 "심각도 판정 절차" (severity procedure).

**Same-pattern sweep** — after all cells are filled and before the fix re-check, take each proven issue and look for the **same kind of cause elsewhere**: the other FSMs, counters, buffers, channels/lanes, `generate` copies, parameter configurations, and modules that use the same handshake or the same configuration value. Prove each new candidate the same way (3.4) and raise it as its own issue, or as part of the original issue only if one fix covers both. Update the cells it falls in.

**Fix re-check** — after every issue has its fix diff, and before 3.5:
1. Assume **all** proposed fixes are applied together. List the blocks they change and the logic that reads any changed signal.
2. On that changed code, judge again M9 (new dead or duplicated logic, e.g., storage that a fix leaves unused in some configuration), M13, M15, and the functional checks whose cells cover the changed logic. Check every parameter/`generate` configuration the fix touches.
3. Handle what you find:
   - a problem the fix itself creates → change that fix's diff so it no longer happens;
   - a problem that already exists but becomes reachable or visible only after a fix (e.g., the FSM now gets past a state where it used to hang) → raise it as its own issue in this result;
   - two fixes changing the same lines → merge them, and say in both issues that they go together.
4. An improvement found while writing a fix ("레지스터를 더 줄일 수 있다") is never left as a remark: put it in the diff, or raise it as its own issue.

### 3.5 Numbering and ordering
1. Sort by severity (상 → 중 → 하). Within the same severity, put the most solidly proven first.
2. Number them `V-001`, `V-002`, … (3 digits) in that order.
3. Replace temporary names in the coverage table with numbers. If any cell is still empty, finish that check.

### 3.6 Wrap-up
1. Before writing, reread each issue's prose as a reader who has not seen the code, and rewrite what breaks the section 7 "Writing style" rules. Also check each "수정 제안" against the section 7 "Fix proposal" rules: can the code be fixed from the diff alone? Then write `reports/<top>_review_<tag>/<top>_review_<tag>.md` (section 7 format), named from the folder list noted in 3.1 step 0 without listing `reports/` again. Leave the six overview cells **분석 소스, 분석시간, 사용모델, 노력, 소요시간, 토큰 사용량** as `(측정 중)`.
2. **After the result file is fully written, as the very last tool call of the analysis**, run the measurement script to fill the six cells, **and in the same Bash call make the PDF report** (`verilog-report` `make_report.sh`). Use the session's source folder and the time recorded in step 0 of 3.1.
   ```bash
   py=$(command -v python || command -v python3); "$py" .claude/skills/verilog-review/scripts/session_usage.py --src <소스 폴더> --since <분석 시작 시각> --fill reports/<top>_review_<tag>/<top>_review_<tag>.md
   bash .claude/skills/verilog-report/scripts/make_report.sh reports/<top>_review_<tag>/<top>_review_<tag>.md
   ```
   - Do not load the `verilog-report` skill for this; the command is all it needs. One call instead of three saves two full re-reads of the conversation (about 150K tokens each).
   - The script rewrites the six cells in the result file itself. Claude does not copy values by hand. It is done when the last output line is `채움: …`.
   - **Always run it after writing the result file.** Claude Code writes a response to the log only after that response's tool calls finish. If you run it inside the analyzing response, that response's time and tokens are not yet in the log, so 소요시간 and tokens come out far too low.
   - 분석시간 is the analysis start time converted to this PC's local date/time; 소요시간 is from then until the script runs.
   - The script takes as the analysis start the later of `--since` and the time of the user's last typed message in the session log. So even if the start time was recorded too early, the pre-check and the wait for the user's answers are not counted. It also subtracts tool-approval waits: any tool call whose result came more than 2 seconds after the call is treated as waiting for approval, and that span is removed from 소요시간. Do not ask the user anything between the start and this script; a wait there would be counted.
   - 분석 소스 is the number of `.v` `.sv` `.vh` `.svh` files under the source folder and their total line count (blank lines and comments included). Files inside a graybox folder are excluded from the total and shown separately in parentheses.
   - Tokens are read from the session log (`~/.claude/projects/<project key>/*.jsonl`). Total tokens are the sum of input, output, cache read, and cache creation; most of it is cache read.
   - 사용모델 and 노력 (effort) are also read from the same session log, from responses after the analysis start (e.g., `Opus 5.5`, `medium`). If they changed during analysis, they are listed by usage, most first. Claude never guesses them.
   - If measurement fails (no Python, etc.), do not fix it by hand or stop: `make_report.sh` writes "측정 불가" in the report for cells still `(측정 중)`.
3. **The PDF report is always made** by the step-2 call. Read the end of its output:
   - `build exit=0`, `점검 결과: 문제 없음`, and no `글꼴에 없는 글자` line: the report is done. Go straight to the user report in the next response, with no other tool call (no Read of the PDF, the report, or the template).
   - Anything else (a problem count, `글꼴에 없는 글자`, `build exit` other than 0, `pdftotext 없음`): load the `verilog-report` skill and follow its section 5 step 2. The only question allowed is the one in `verilog-report` 5.1, when PDF tools are missing. Fixes go into the report `.md` only, never into the result file.
   - Report once at the end: count per severity, titles of severity "상" issues, and the result folder path, which holds the result file, PDF, HTML, and summary Excel (`verilog-report` section 6).
   - Time and tokens spent on the report are not included in the overview values: the measurement script runs before `make_report.sh` in the same call.
   - The user report is in Korean. It also includes the per-request results for the spec's 분석 요청 사항, the submodule specs' 요청 사항, and 리뷰 반영 lines (section 1) and any differences from the confirmed composition (3.0).
   - End the user report with this line as is: `수정을 반영한 뒤 다시 분석할 때는 /clear로 새 세션을 시작해 주세요. 같은 세션에서는 앞 분석 내용에 끌려 새 문제를 놓치기 쉽습니다.`

---

## 4. Analysis Techniques

### 4.1 Exhaustive condition combinations (wrong state, output corruption)
- List every condition that updates a register, and check the cases where **two or more are true at once** and where **none is true**.
- `if-else if` chains: is the result correct for input combinations where a later condition is shadowed by an earlier one? Can a later condition be shadowed forever and never served (starvation → hang, recorded under M3)?
- `case`: are all state/select values handled? Does `default` go to a safe state? Does it rely on full_case/parallel_case directives?
- If related registers are updated separately in different `always` blocks, is there a condition where only one side updates?
- If one place uses a configuration value captured at start and another uses the live value, they disagree when the value changes midway (see 4.3; record the result in the X1 cell of the parent, or of the module itself if it is top).

### 4.2 FSM transition analysis (wrong state, hang)
- Build a transition table: current state × transition condition → next state. Find overlaps and gaps between conditions in the table.
- Reachability: can every state be reached from the reset state (unreachable states are optimization candidates)? Can every state return to a recovery state (if not, hang/wrong state)?
- Undefined encodings (e.g., only 5 states defined in a 3-bit state, two bits set in one-hot): no `default` handling, or staying put, means no recovery. If there is a real cause that can produce it (CDC, unreset register), it is "중" or higher.
- Check that the datapath (counters, data registers, FIFO pointers) holds the expected values in each state. Look for paths where the state changed but a counter keeps an old value.
- On abort/error/flush transitions, check here only that the FSM itself reaches the right state. The datapath and submodules left as they were while only the FSM returns is checked under M11 (4.11).

### 4.3 Coupled FSMs / inter-module interaction (hang, wrong state)
- For each FSM pair exchanging signals (sender ↔ receiver, master ↔ slave), consider the **product state**. If A can be in a state waiting for B's event while B is in a state waiting for A's event, it deadlocks.
- If only one side is reset/aborted, in which state does the other side remain?
- Does the parent honor, on every path, the input conditions the child assumes (no duplicate start, no request while busy, etc.)?
- **Valid/ready combinational dependence**: for each handshake between modules, follow the combinational paths on both sides. A source whose valid waits combinationally for ready (forbidden by AXI) deadlocks with a sink whose ready waits for valid; a path valid → ready → valid through the parent is a combinational loop. Record it under X1 of the parent.
- **Configuration use-time consistency**: for each configuration value (length, mode, threshold, enable) used by more than one register, FSM, or module, list where each use takes it from — a copy captured at start, or the live value. If the uses differ, or all use the live value across several cycles of one transaction, find what breaks when it changes midway (counter end point vs. FSM length, parent and child disagreeing on mode). If the spec says the value is fixed during a transaction, do not raise it. If the spec is silent, raise it and state the condition "작업 중 설정값이 바뀔 수 있다면" in "문제 설명".

### 4.4 Wait-point analysis (hang)
For each wait point, check:
1. What does it wait for (exit condition)?
2. Who generates that event, and when (event flow table)?
3. Can the event arrive **before entering the wait** and already be gone (pulse arrives first → waits forever)?
4. Can the event be consumed or masked first by another path?
5. Does the event's producer depend on this wait state (circular dependency)?
6. Is there a timeout/abort exit path?

### 4.5 Data-control alignment (output corruption)
- Count, per path, the number of register stages that data, valid, and sideband (last, tag, id, byte enable) of the same transaction pass through. If the count differs on some path depending on bypass/stall/mux conditions, they are misaligned.
- Paths where a mux select changes one cycle earlier or later than the data.
- During stall/backpressure, data, valid, and sideband of the same item do not stop together (one advances while another holds), so they no longer match. Whole items lost or duplicated by a stall are checked under M12 (4.12); buffer overflow under M10 (4.10).
- Paths where only the output valid rises in a cycle where the output register is not updated.
- **Handshake hold**: once an output valid is 1 and the item is not yet accepted, valid must stay 1 and data/sideband must not change until valid && ready (AXI-Stream and most valid/ready protocols). Look for a valid computed from a condition that can drop (state change, timeout, a clear that is not a reset) and for output data registers loaded while valid && !ready. On the input side, an item must be taken only in a valid && ready cycle; taking it on valid alone duplicates or takes a stale item (record that under M12).
- **Same-address read and write in one cycle**: for each RAM, register file, or FIFO storage, find cycles where the read address equals the write address. Does the read return the old or the new value (assignment order, `always` structure, a black-box RAM's read-during-write mode), and does the logic using it expect the same? A write into an empty FIFO that is read in the same or next cycle (fall-through) is the typical case. For a black-box RAM, put the expected mode in "블랙박스 확인 사항".

### 4.6 Counter/pointer relationships (output corruption, hang)
- Relationship between a counter's range and its compare value: can the compare target (`==`) be skipped (step not 1, loaded midway)? → never terminates.
- With increment and decrement in the same cycle, or simultaneous read/write, are the counter and flags (full/empty/almost) updated consistently?
- Max + 1, wrap-around; does a compare value exceed the width if parameters change?
- On which path do counter pairs that must correspond (sent count ↔ received count, pointer ↔ count) diverge?

### 4.7 Event lifetime (lost/duplicated events)
- Find pulse producer ↔ level consumer combinations, or the reverse.
- If an event arrives while the consumer is busy, is it buffered, overwritten, or ignored?
- If the same event is consumed in two places, cases where only one side handles it.
- If a sticky flag's clear condition comes in the same cycle as its set condition, which wins?
- Events crossing clock domains (**checked and recorded under X3 only, not M7**): 1-bit pulse passed through a 2-FF (lost going from fast to slow clock), multi-bit value through per-bit 2-FFs (skew), synchronized and unsynchronized related signals used together (reconvergence), the same signal synchronized separately in several places, an asynchronous reset released without a synchronizer (4.8).

### 4.8 Reset/initialization (reset dependence)
- Differences in reset release timing between modules: a module that wakes up first sends signals to a module still in reset.
- Unreset registers used as mux select, FSM input, enable, or output valid (random values in real hardware).
- Edge detectors or previous-value compare registers produce false edges right after reset.
- **Missing reset in a reset block (리셋 누락)**: in an always block that has a reset branch (`if (!rstn) … else …`, sync or async), a register assigned in the `else` side but **not in the reset branch**. Check every such block register by register (one register missing is enough).
  - Why it is a problem: the register holds X (random in hardware) through reset and until its first load after release. When reset is released, that X flows into whatever reads it (`if (ena)`, a mux select, `ar * br`, a counter), so unknowns propagate from the release cycle. In RTL simulation `if (X)` takes the `else` path, which can hide the problem. The reset also becomes a hold condition for that register (extra mux/enable on it; with an asynchronous reset it cannot map onto a plain reset flop).
  - Always raise it as an issue, **even when the current code happens to give a harmless value** (e.g., the X enable loads a product of already-reset registers). It is not lint-level and is not exempt under section 8. Registers left out of the reset branch of the same block go into **one issue** that lists them all.
  - Scenario: a cycle table from reset assertion through the first cycles after release, showing the register as `X`, the reader that uses it, and where the X goes (the first load that makes it defined ends the table).
  - Severity: **상 (상-4)** if the X can reach a top output, a valid/handshake, an FSM state, or a control signal (enable, select, counter, flag) that decides an output; otherwise **중 (중-8)**. Never 하; the "의도 확인" one-grade lowering does not go below 중.
  - Fix diff: add the register to the reset branch with its initial value (usually 0, or the idle value of the signal).
- **Asynchronous reset release**: each clock domain must release an asynchronous reset through a reset synchronizer (assert asynchronously, release synchronously). A raw asynchronous reset released near a clock edge leaves some registers in reset and others out of it for one cycle (metastability, split state). This is checked and recorded under X3 (상-3 if it leads to a functional error).
- Soft reset/flush that clears only some of the related registers is checked under M11 (4.11), not here.

### 4.9 Optimization
Find, through signal relationships, structures that are functionally correct but waste resources, timing, power, or **cycles**.
Look at optimization from **three viewpoints**: cycles (A), gates/timing (B), and power (C). Reducing gates (area) is not the only optimization: if a large cycle (latency/throughput) gain is possible at a small area increase, that is an optimization issue too.

#### (A) Cycle viewpoint: latency and throughput
Follow the flow and count how many cycles one transaction takes from input to output, and every how many cycles consecutive inputs can be accepted. Then look for cycles that can be removed.
- **Idle cycles**: states/wait cycles that pass doing nothing (e.g., in IDLE → START → RUN, START does nothing; resting one cycle in DONE at the end)
- **Serialization**: independent work done one after another (e.g., address calculation then memory read in strict order every time, alternating between two channels)
- **No overlap**: the next transaction is accepted only after the previous one fully completes (no pipeline, no back-to-back, extra cycles to restart after done)
- **Handshake loss**: ready is updated one cycle late through a register, halving throughput; valid/ready round trips create a bubble per transaction
- **Not hiding memory/arithmetic latency**: waiting through RAM read latency or multiplier latency without doing other work (pre-read/prefetch possible)
- **Unnecessary stall propagation**: the whole pipeline stops when only some stages need to
- **Counter/loop waste**: an extra cycle spent checking the end condition, an init cycle per loop

Write cycle-viewpoint issues with **both gain and cost**.
- Gain: current vs. improved cycle count (latency per transaction, throughput = one transaction every N cycles). Show it with a cycle table or a comparison like this (Korean labels as shown):
  ```
  구분        | 지연 | 처리율
  ------------+------+-----------
  현재        |  7   | 7사이클/건
  개선 후     |  5   | 1사이클/건
  ```
- Cost: roughly state the added registers, operators, muxes (e.g., "16비트 레지스터 2개, 2:1 mux 1개 추가").
- Raise it if the cycle gain is large even if area grows. Do not raise it if the gain is small and the cost large.
- Check whether throughput already meets the design target (spec, input interface rate). If the spec says input arrives every N cycles, faster throughput than that is no gain. If there is no spec, state the condition "입력이 매 사이클 올 수 있다면".

#### (B) Gate (area) / timing viewpoint
Do not rely on noticing. Go through the **operation list** (3.2 (4)) row by row:
1. **Timing, every row**: take the serial depth of the row and add the operations before and after it on the same register-to-register (or port-to-register) path. Find the deepest path of the module and judge it against 중-6. A loop whose iterations depend on one another (running count, priority search, carry from one iteration to the next) is a chain as long as the loop: with the default parameters, write the depth as a number.
2. **Duplication, every pair of the same kind**: compare the inputs of rows with the same operator. Same inputs, or inputs where one result can be derived from the other (two subtractions of the same pointers selected by a mux, the same sum computed in two branches), is a duplication candidate. Check with a value table that the single operation gives the same result in every case.
   - **Duplicated information, every register and every stored bit**: also go through the register table (3.2 (1)) and the extra bits stored next to data in a FIFO/memory (markers, flags, tags). For each, ask whether the information it carries is already available from another register at the cycle where it is used (same value, opposite value, or derivable, e.g., "first item of a frame" = "the previous item taken was the last"). **When one duplicate is found, search for every other signal carrying the same information** (delayed copies, markers written at the input side, flags rebuilt at the output side) before closing M9.
3. **Sharing**: rows with the same operator whose results are used only in mutually exclusive cycles.
4. Then check the items below, which are not tied to one operation.

- **Duplication**: the same operation (multiply, add, compare) computed in several places from the same inputs / two registers that always hold the same value / the same signal synchronized or delayed several times
- **Dead logic**: registers/operations whose results never affect outputs or other state / branches that can never be true because of other signal relationships (unreachable FSM states are recorded under M2, not here)
- **Excess width/depth**: counters/registers wider than the actual value range (parameters, compare values) / division or modulo by powers of two implemented as general operations
- **Timing**: long serial operations in one cycle (add/multiply chains, deep `if-else if` priority chains, large comparators) / combinational signals rather than register outputs driven as module outputs, lengthening paths in the parent
- **Resource sharing**: operators never used at the same time (used only in mutually exclusive states) instantiated separately
- **Unneeded reset**: functionally unnecessary resets on datapath registers (resource/placement constraints on FPGAs). Enables are not judged here: a load enable on a datapath register is wanted for clock gating, and a missing one is checked under M13 (4.9 C).
- If a functional problem exists at the same location, raise it as one functional issue and add the optimization to "수정 제안".

#### (C) Power viewpoint: unnecessary activity and clock gating
Follow valid/enable/state signals and find (1) logic that **toggles in cycles where its result is not used**, and (2) registers that **are clocked every cycle although their input can change only in some cycles**. Power is spent both when values toggle and when a register's clock pin is driven: a register with no enable cannot be clock-gated even if its value never changes. So ask two questions for every register: "in which cycles is this value needed?" and "in which cycles can its input change at all?".
- **Missing register enable** (check this first, for every register): for each register assigned unconditionally (outside any `if (en)`; the `매 클럭` rows of the 3.2 register table), trace its input back to the registers/inputs it is computed from and find the cycles in which those can change. If the sources are loaded only under an enable/valid (so the input is stable in all other cycles), the register needs to load only in the cycle after that enable — the enable (or its delayed copy) is the missing clock-gating enable. Raise it even though the value does not toggle: the register reloads the same value and receives the clock every cycle.
  - Typical form: stage 1 is `if (enable) begin ar <= a; br <= b; end`, stage 2 is `c <= ar * br;` with no condition. Stage 2 should be `if (ena) c <= ar * br;` with `ena` = `enable` delayed by one clock.
  - **Clue**: a delayed enable/valid register that is assigned but never used (e.g., `ena <= enable;` with no reader) almost always means the enable of the next stage was forgotten. An unused signal alone is out of scope, but here it is evidence for this issue: cite it in "문제 설명" and use it in "수정 제안".
  - **Judge an enable by structure, not by name.** Any condition that guards a register's assignment (`if (vld)`, `if (state == RUN)`, `if (cnt_done)`, a `case` branch) is an enable regardless of its name, and a register that holds that condition delayed by one clock is a delayed enable regardless of its name (`d1`, `go_r`, …).
  - Also check that the delayed enable itself is reset or otherwise defined when it starts being used.
- **Toggling on invalid data**: datapath/pipeline registers that load every clock with no enable, so they keep toggling while valid is 0. Compare the register's load condition with the valid of the same stage.
- **Operand isolation**: inputs of a multiplier, adder chain, barrel shifter, or wide comparator change every cycle although the result is used only in some states. Compare the cycles in which the operands change with the cycles in which the result is consumed.
- **Activity while idle**: timers, free-running counters, FSMs, LFSRs, or toggles that keep running while the block is idle or disabled (enable = 0, no transaction in progress). Exception: logic that must keep running by function (watchdog, wake-up detection, CDC synchronizer).
- **Memory enables**: RAM chip enable / read enable tied to 1 or asserted every clock although the read value is used only in some states; writes that store an unchanged value every cycle.
- **Block-level gating opportunity**: a sub-block that is not used at all in some mode (bypass, disabled feature, unused channel) still receives changing inputs and has no enable or clock enable to stop it.
- **Gating-friendly coding**: synthesis tools insert a clock-gating cell only for a group of registers sharing one enable written as `if (en) q <= d;`. Find structures that block this:
  - a wide register whose bits have slightly different load conditions that could share one enable
  - holding the value by rewriting it through another path (a mux selecting a stored copy) instead of not assigning
  - the enable buried under a reset/clear branch that fires every transaction, so no cycle is left without a load
  - a register whose width is fixed and 3 bits or less in total for that enable: a gating cell brings no gain, so do not raise it. **If the width is a parameter, never drop it because the default value is small**; judge it as a parameterized datapath and grade it with the severity procedure.

Write power issues with **structural evidence, not power numbers**.
- State the width and the share of unneeded cycles (e.g., "64비트 레지스터 3단이 valid=0인 사이클에도 갱신됨. 처리율이 8사이클/건이라 8사이클 중 7사이클은 불필요한 갱신", "c(BITS비트)는 enable 다음 사이클에만 값이 바뀌는데 매 클럭 대입되어 클럭 게이팅을 넣을 수 없음"). Never write mW or percent-of-power figures.
- State the fix cost (e.g., "enable 조건 1개 추가", "곱셈기 입력에 AND 게이트 32개").
- If the spec says the tool does not insert clock gating, or the target is an FPGA, the gain is smaller: use only 하-5 and say so in "문제 설명". If the spec says nothing, state the condition "합성 도구가 enable에서 클럭 게이팅을 추론한다면" in "문제 설명".
- Do not raise it if the fix changes functional behavior seen at outputs.
- Do not drop it by assuming the block is always busy. Only if the **spec** states an input rate that keeps the enable at 1 in most cycles is it not raised. If the spec is silent, raise it and state the condition "enable이 매 사이클 1이 아니라면" in "문제 설명".
- If a functional problem exists at the same location, raise it as one functional issue and add the power fix to "수정 제안".

### 4.10 Capacity / backpressure margin (lost data, output corruption)
For every buffer (FIFO, skid buffer, line buffer, pipeline with a stall) and every stop signal (ready, almost_full, credit), check only whether the **space (or, on the read side, the data) is enough**. Whether the count and full/empty flags are updated consistently is M5 (4.6); items lost or duplicated without overflow are M12 (4.12).
- Count the **reaction latency**: the number of cycles from the stop condition becoming true until the source really stops (register stages on the stop signal, register stages in the source, items already in flight in the pipeline).
- Compare with the **margin**: remaining space when the stop is raised (depth − threshold). If items arriving during the reaction latency > margin, data is overwritten or dropped. Show the overflow with a cycle table.
- Check the opposite side too: reading on an empty/almost_empty indication that is one cycle old (underflow, stale data read out).
- A registered `ready` that the sender sees one cycle late, with no skid register to hold the extra beat.
- Credit/count-based flow control: whether the credit count itself can go wrong (returned twice, lost) is M5 (4.6). Here check only whether a correct credit count still leaves enough space (initial credits vs. buffer depth, credits returned before the space is really free).
- Check the worst case allowed by the spec (e.g., "받는 쪽은 tready를 최대 16클럭까지 0으로 둘 수 있다"). If the spec is silent, assume the stop can last indefinitely and inputs can arrive every cycle.

### 4.11 Leftover state between transactions (output corruption, wrong state)
The reset state is checked in 4.8; here check the **boundary between one transaction and the next**, including the ends made by soft reset, flush, and abort (M11 owns all partial-clear problems).
- List the registers that carry state within a transaction: accumulators, byte/bit offsets, partial-data (residue) registers, sticky flags, error flags, counters, pointers, toggles, saved sideband.
- For each, at **every** way a transaction can end (normal done, abort, error, flush, early `last`, timeout): is it cleared or reloaded before the next transaction reads it? A register cleared only on the normal path is the typical defect.
- A register cleared at the *start* of the next transaction: is it read in that same cycle, before the clear takes effect?
- Back-to-back: when the last cycle of transaction N and the first cycle of N+1 are the same or adjacent, does the clear of N wipe the first data of N+1, or does the value of N leak into N+1?
- Use the clear event table (3.2 (5)) row by row. A clear request often reaches the logic one or more cycles late (a registered clear). Check the input handshake over that whole span: if ready stays 1 while the clear drops what is accepted, the item is lost (record it in M12).
- Prove it with a cycle table spanning two transactions: the first leaves the value, the second produces the wrong result.

### 4.12 Order / count conservation (output corruption, lost/duplicated data)
4.5 checks alignment within one transaction; here check the relationship **between items** from input to output.
- **Order**: where paths of different latency merge (bypass vs. processing path, fast path vs. slow path, two parallel lanes, a retry path), can a later item reach the output before an earlier one? Is the merge select derived from the same item order as the split?
- **Count**: for a block that should emit one output per input (or a fixed N:M ratio), is there a condition (stall, flush, simultaneous push/pop, boundary of a width conversion) where an item is emitted twice or not at all?
- **Frame boundary**: exactly one `last` per frame and on the right beat — when the frame length is 1, when the last input beat is partial, when the last beat coincides with a stall, and for the residue beat of a width conversion (missing or extra final beat).
- Sideband that belongs to a frame (id, user, error, length) must come out with the same frame, not with the neighbor frame.
- Prove it with a cycle table listing input items (D0, D1, …) and output items in order.

### 4.13 Clock-gating safety (hang, lost data, reset dependence)
Applies where the code has a gated clock: an instantiated clock-gating cell (ICG), a clock built with logic (`clk & en`), a clock mux, or a clock enable feeding a clock buffer. A plain register enable (`if (en) q <= d;`) is not a gated clock; it is checked in 4.9 C.
For each gated clock, list the gate enable, the registers that produce the enable (and their clock), and the registers that run on the gated clock.
- **Wake-up condition**: the enable must be producible while the gated clock is off. If any register on the path that raises the enable runs on the gated clock itself, the clock can never be turned on again once it is off (hang). Check the same for a chain of gates (A wakes B, B wakes A).
- **Open timing**: the clock must be running at the edge that captures the first data. If the enable is registered and opens one clock late, the first beat/pulse is lost. Show it with a cycle table that includes the gated clock (running / stopped per cycle).
- **Close timing**: the clock must stay open until the last data has left the gated registers and all their outputs have been consumed. Look for a close condition based only on "no input" or on the FSM being idle while the pipeline, FIFO, or an unacknowledged output still holds data (the output never comes out, or `done` is never raised).
- **Signals crossing the gate boundary**: a pulse from an always-on domain into gated registers while the clock is off is lost; a level sampled after wake-up may be stale. Outputs of gated registers frozen at a non-idle value (valid stuck at 1, a request held) are still seen by always-on logic.
- **Reset under gating**: registers with a synchronous reset on a gated clock are not reset if the clock is off during reset. With an asynchronous reset, check the state right after wake-up as in 4.8. Check that the gate enable itself is in a defined state after reset (an unreset enable register leaves the clock in an unknown state).
- **Manual gating structure**: a clock gated by plain logic (`assign gclk = clk & en;`, `clk | ~en`) with no latch lets an enable change during the high phase reach the clock as a glitch. It is safe only when the enable passes through a latch that is transparent while the clock is low (or is registered on the falling edge for an AND gate). Raise it together with the functional consequence (extra or shortened clock pulse on the gated registers), not as a style remark.
- If the gating cell is a black box (no definition in the source folder), its latch behavior and test-enable pin are unknown: handle it under X4 and list the condition it must satisfy in "블랙박스 확인 사항".

### 4.14 Arithmetic value range (output corruption)
A bit-width warning by itself is lint and out of scope. Here follow the **value range**: input range → largest/smallest intermediate value → width of the register that holds it, and find a reachable input for which the value does not fit. Plain counters and pointers are M5 (4.6); computed values are checked here.
- **Range vs. width**: for each computed result (sum, difference, product, scaled/shifted value, average), derive its maximum and minimum from the operand widths, the spec, and the conditions that bound the operands. Compare with the width of the signal it is assigned to.
- **Accumulators**: largest input × largest number of additions before the clear. Find what bounds the number of additions (frame length, a configuration value, a counter limit). If nothing bounds it, or the bound can be larger than the width allows, the sum wraps. (If the cause is a clear missing on some path, it is M11.)
- **Intermediate width**: a carry or upper bits lost inside an expression before a later shift or compare, e.g., `(a + b) >> 1` evaluated at the operand width, a product assigned to a signal narrower than the sum of the operand widths.
- **Truncation**: on assignment to a narrower signal or a part-select, which bits are dropped, and can they be nonzero for a reachable value? Dropping the upper bits of a signed value changes its sign.
- **Signed/unsigned**: one unsigned operand makes the whole expression unsigned; missing sign extension when widening; signed values compared as unsigned; `>>` used where an arithmetic shift is needed.
- **Unsigned subtraction**: `a - b` with `b > a` wrapping to a huge value that is then used as a length, remaining count, or compare value.
- **Saturation/clamp**: is the compare bound correct (off by one, sign of the bound, both directions)? Is saturation applied before the truncation, not after?
- Evidence: concrete input values and the resulting wrong value (e.g., "x=16'hFFFF가 256번 누적되면 합이 24비트를 넘어 상위 비트가 사라짐"). If the range depends on what the spec allows and the spec is silent, state the condition "입력이 전체 비트 범위를 쓸 수 있다면" in "문제 설명".
- **Array index out of range**: for every array/memory access (`mem[idx]`, read or write), compare the index range with the declared depth. If the index width can express values outside the range (e.g., `reg [7:0] mem[0:12]` indexed by a 4-bit `rdadr`, so 13–15 are out of range) and nothing guards the access, it is an issue.
  - Why: an out-of-range read returns X in simulation and an undefined value in hardware, so unknowns propagate to whatever reads the result; the read mux must also cover undefined entries. An out-of-range write is dropped in simulation but, depending on the address decode, may alias onto another entry in hardware.
  - The default fix is to **bound the index on the access**: read as `rddat <= (rdadr < 13) ? mem[rdadr] : 0;`, write as `if (wren && (wradr < 13))`. This removes the X propagation and keeps the read mux simple. Use the depth parameter or constant from the declaration, not a new literal, when one exists.
  - Check where the index comes from: a top input, a counter/pointer (also M5: does it wrap at the depth or at the width?), or a computed value. If the driving logic or the spec provably keeps it in range, it is not raised.
  - Severity: an out-of-range index reachable with input the spec allows (or the spec is silent) → **중-1**, or **상-1** if the wrong value then goes out to a top output under a normal input sequence. In range with the current parameters/usage but not guarded → **하-1**.
  - Evidence: the declaration line, the index width, and one concrete out-of-range index value with its source (e.g., "rdadr=4'd14이면 mem[14]은 선언 범위 0~12 밖이라 rddat가 X").
- If the overflow cannot happen with the current parameters but would with others, grade it 하-1.

---

## 5. Black-Box Modules

### Identification
1. Build the list of `module` definitions from all Verilog files under the source folder (read through the copy `reports/.nocomment/`).
2. Classify modules that are instantiated but have no definition as black boxes.
3. Record the kind. In both cases the internals are unknown.
   - **벤더/IP** (vendor/IP): looks like an FPGA primitive or IP core (e.g., `BUFG`, `xpm_*`, `altsyncram`, clock generator IP)
   - **미제공** (not provided): any other module without a definition
4. If an `` `include ``d file is not in the source folder, it cannot be handled as a black box. Mark the modules depending on it as not analyzed and give the reason.

### What is known / what is not assumed
- Known: port connections, parameter values passed, bit width / domain / nature of connected signals, the spec `analysis-spec.md` and that module's linked submodule spec (state that it is spec-based)
- Unknown without a spec: input→output latency, output clock domain, reset behavior and output values right after reset, handshake rules, whether outputs are pulse or level

### Judgment
- If the conclusion depends on the black box's internal behavior, write on the "문제가 되지 않는 조건" line of 발생 조건 **the condition the black box must satisfy for no problem to occur**, and put the same condition in "블랙박스 확인 사항".
  Example: "`u_fifo.rd_valid`가 `rd_en` 후 정확히 1클럭에 올라와야 데이터 정렬이 맞음. 2클럭 이상이면 출력 데이터가 어긋남."
- Problems that can be judged from outside the black box are judged normally (e.g., a black-box output used in another domain without synchronization, a black-box output used in a control path right after reset, different parameters between instances of the same black box breaking the parent logic's assumptions).

---

## 5.5 Graybox Modules

Modules defined inside a **`graybox` folder** under the source folder (folder name case-insensitive, at any depth under the source folder) are grayboxes.
They are typically verified IP or another team's modules: **the code is present, but they are not the target of this analysis.**

### Identification
1. When building the module definition list, mark modules defined in files inside a `graybox` folder as grayboxes.
2. Graybox status is decided by **the location of the file holding the module definition**. A submodule instantiated inside a graybox is a graybox if its definition is inside a `graybox` folder, and a normal module if it is outside.
3. A module instantiated by a graybox whose definition is nowhere in the source folder is a black box (section 5).
4. If a module with the same name is defined both inside and outside `graybox`, do not analyze; ask the user which one to use.

### Used for flow analysis
- Read graybox code and use it **as evidence for analyzing other modules' signals**. Unlike black boxes, do not guess its behavior; judge from the code.
  - input→output latency (cycles), output clock domain, reset behavior and output values right after reset
  - handshake rules (valid hold, ready dependency, backpressure handling), whether outputs are pulse or level
  - input conditions the graybox expects (no duplicate start, no request while busy, etc.)
- If a signal flow passes through a graybox, follow the inner path too, and judge relationships between outer modules (e.g., previous module output → graybox → next module input).
- In the relationship model (3.2), include only a summary of the graybox's port behavior, and look at internal registers only as far as the flow requires.

### Its own problems are not analyzed
- **Problems that start and end inside a graybox are not raised as issues.** This covers internal FSM errors, internal counter boundaries, and internal optimization (duplicated operations, excess bit width, etc.). Even if found, do not write them in the result file.
- Do not propose fixes to graybox code.

### Judgment
| Situation | Handling |
|------|------|
| An outer module uses the graybox incorrectly (violates input conditions the graybox expects, assumes different output latency/nature) | **Raise it.** Location and fix go on the outer module side |
| Graybox behavior causes a problem in an outer module (e.g., the graybox outputs a pulse but the outside assumes a level) | **Raise it.** Describe the graybox behavior as a premise; location and fix go on the outer module side |
| Both cause and effect of the problem are inside the graybox | Do not raise |

- When citing graybox behavior as evidence in an issue body, describe only the behavior, like "그레이박스 `u_fft`는 `start` 후 3사이클에 `done`을 낸다".
- Do not put graybox files in the **위치** row of the details.

---

## 6. Writing Scenarios

```
cycle | 0 | 1 | 2 | 3 | 4 |
------+---+---+---+---+---+
srst  | 1 | 0 | 0 | 0 | 0 |
init  | 0 | 1 | 0 | 0 | 0 |
state | I | I | N | N | N |   ← INIT 처리
ready | 1 | 1 | 1 | 1 | 1 |   ← 0이 되어야 함
```

- Show from the start state (right after reset, or a stated normal state) up to the cycle where the symptom appears.
- Include only signals related to the symptom. Max 90 characters per line. Keep annotations (← …) short and in Korean.
- When drawing a table inside a code block, count **one Korean character as two ASCII characters wide** to align columns (the report PDF aligns cells on this basis).
- For a hang, explain below the table why the state no longer changes after the last column.
- Below every cycle table, add **one line per key cycle** telling what happens there in plain words, as a bullet list outside the code block (e.g., `- cycle 5: clear가 풀렸는데 wrproc가 아직 1이라 프레임 시작으로 본다`). Two to four lines; a reader must be able to follow the table from these lines alone.
- **Use a cycle table for every issue where something happens over time**, optimization issues included: idle or wasted cycles (current behavior, wasted cycles marked), a register loaded in cycles where it is not needed, a condition that is never true in the cycle where it is tested. For an optimization issue, put the table under "사이클 표" and the gain/cost under "근거".
- Only an issue with **no time axis** (duplicated operation, excess width, depth of a combinational path, unneeded reset) has no cycle table. Give a small table under "근거" instead: example values showing both forms give the same result, or the depth per stage.

Scenarios to try first:
- back-to-back input, maximum throughput
- boundary values (0, 1, MAX-1, MAX, just before wrap)
- simultaneous events in the same cycle (set/clear, start/abort, write/flush, read/write)
- reset, abort, flush, backpressure during processing
- events arriving just before / just after entering a wait
- the first few cycles after reset release
- two transactions in a row, the first ended by abort/error/flush (leftover state)
- the stop signal raised when the buffer is almost full, with inputs still arriving every cycle
- a configuration value changed in the middle of a transaction
- frame length 1, and the last beat coinciding with a stall
- maximum-value inputs on every arithmetic operand, for the longest allowed accumulation
- output ready held at 0 for many cycles while valid is 1, and ready toggling every cycle (handshake hold)
- the same address read and written in one cycle, and a write into an empty FIFO read at once
- every parameter configuration in use (3.1 step 6), not only the default values

---

## 7. Result File Format (`reports/<top>_review_<tag>/<top>_review_<tag>.md`)

The skeleton below, with the rules in this section and the cycle-table format in section 6, is the complete format. **Do not Read `.claude/skills/verilog-report/assets/report_template.md`** (the report skill's filled-in example with the same structure): opening it costs one more call that re-reads the whole conversation, and its content stays in every later call. The result file has the same structure as that example, except the first-line title is `# <top> 정적 분석 결과` and there is no appendix (the report adds it).
**The whole result file is written in Korean.** Headings, table headers, and item names are the exact Korean literals shown below.

````markdown
# <top> 정적 분석 결과

## 분석 개요

| 항목 | 내용 |
|:--:|------------------------------------------|
| TOP | `<top>` |
| 소스 폴더 | `<경로>` |
| 블록 기능 | (2~3문장. 아래 "분석 개요" 규칙) |
| 이슈 | 총 n건 (상 n / 중 n / 하 n) |
| 블랙박스 | n개: `모듈`, `모듈` |
| 그레이박스 | n개: `모듈` (graybox 폴더, 흐름 분석만) |
| 분석 소스 | (측정 중) |
| 참고 스펙 | `analysis-spec.md` |
| 분석시간 | (측정 중) |
| 룰 버전 | v<버전> @ POUCO |
| 사용모델 | (측정 중) |
| 노력 | (측정 중) |
| 소요시간 | (측정 중) |
| 토큰 사용량 | (측정 중) |

## 설계 구조

```hier
rx_top
  u_axis : axis_slave [IF]
  u_ctrl : rx_ctrl [CTRL]
    u_fsm : rx_fsm [CTRL]
  u_lane[0..3] : lane [DP]
  u_lbuf : line_buf [BUF]
  u_fifo : fifo_core [BB]
  u_sync : sync_2ff [CLK]
```

클럭 … · 리셋 … · FSM: …

## 요약

| NO | 심각도 | 내용 | 상세 |
|:--:|:--:|:------------------------------------------:|:--:|
| V-001 | 상 | srst 해제 직후 init 처리 후 ready가 1로 남아 입력 데이터 유실 | [보기](#v-001) |

## 상세

### V-001 <제목> {#v-001}

| 심각도 | 관련 신호 |
|:--:|------------------------------------------|
| 상 | `srst`, `init`, `state`, `ready` |
| 위치 | `rx_ctrl.v:97` |

#### 심각도 근거

상-1: srst 해제 뒤 init이라는 정상 입력 순서에서, 초기화 중 들어온 입력 데이터가 유실됨 (조건 번호 + 한 문장)

#### 요약

1~2문장: 블록이 무엇을 하는 중에 → 무엇이 잘못되는지 (밖에서 보이는 것만)

#### 발생 가능한 문제

이 결함 때문에 밖에서 보이는 증상 (출력 데이터 유실, 블록 멈춤, 잘못된 state 진입, 자원 낭비 …)

#### 문제 설명

원래 하려는 동작 → 잘못되는 상황 → 그 상황에서 실제 동작 → 밖에서 보이는 결과 ("Writing style")

#### 신호 흐름

init → state → ready → 출력 ready

#### 발생 조건

한두 문장: 어떤 입력 순서·타이밍에서 생기는지

- 문제가 되지 않는 조건: (오류 이슈만, 있을 때) 무엇이 보장되면 생기지 않는지
- 의도 확인: (오류 이슈만, 필요할 때) 설계자에게 확인할 질문 한 문장

#### 사이클 표

```
(사이클 표)
```

- cycle 1: (그 사이클에 일어나는 일을 한 줄로)
- cycle 2~3: …

#### 근거

(최적화 이슈만: 이득과 비용, 시간 축이 없으면 값·구조 표)

#### 수정 제안

```diff
(블록의 시작부터 끝까지, 바뀌는 줄 전부)
```

수정 후: (사이클 표의 어느 사이클이 어떤 값으로 바뀌는지)

## 점검 커버리지

| 모듈 | M1 | M2 | M3 | M4 | M5 | M6 | M7 | M8 | M9 | M10 | M11 | M12 | M13 | M14 | M15 |
|:--:|:--:|:--:|:--:|:--:|:--:|:--:|:--:|:--:|:--:|:--:|:--:|:--:|:--:|:--:|:--:|
| rx_ctrl | [V-001](#v-001) | OK | OK | OK | OK | - | OK | OK | OK | - | OK | - | OK | - | - |
| rx_dp | OK | - | - | OK | OK | OK | OK | OK | [V-004](#v-004) | OK | OK | [V-003](#v-003) | OK | - | OK |

| 모듈 간 | X1 | X2 | X3 | X4 |
|:--:|:--:|:--:|:--:|:--:|
| rx_top | OK | OK | - | [V-002](#v-002) |

## 블랙박스 확인 사항

| 모듈 | 종류 | 인스턴스 | 만족해야 할 조건 | 관련 이슈 |
|:--:|:--:|------|------------------------------|:--:|
| fifo_core | 미제공 | `rx_top.v:88` u_fifo | data_last는 data_valid와 같은 사이클에만 1 | [V-002](#v-002) |
````

### Overview (분석 개요)
- Write the row order, the header (`| 항목 | 내용 |`), and the item names exactly as in the example. During PDF conversion these names are used to merge the first row (TOP·소스 폴더) and the last three rows (분석시간·룰 버전 / 사용모델·노력 / 소요시간·토큰 사용량) into single lines. Use the separator line exactly as in the example too.
- **블록 기능**: 2–3 Korean sentences centered on top. State what it receives, what processing it goes through, what it sends out, and what roles the main sub-blocks play (step 5 of 3.1).
  - Example: `AXI-Stream으로 받은 샘플에 창 함수를 곱하고 누적해 프레임 단위 결과를 낸다. rx_ctrl이 프레임 경계와 ready를 제어하고, rx_dp가 곱셈·누적·포화를 처리한다.`
  - No code locations. Mention grayboxes and black boxes by name only. It is a table cell, so no line breaks.
- **블랙박스 / 그레이박스**: count and module names. If none, "없음".
- **룰 버전**: the rule version used for the analysis (the value in CLAUDE.md's "룰 버전" section) followed by one space and `@ POUCO`. Example: `v0.8.21 @ POUCO`
- **TOP**: item name in uppercase `TOP`; value is the module name as is (case preserved).
- **참고 스펙**: `analysis-spec.md` if it was used (confirmed in 3.0), followed by the linked submodule specs used, as `` `<path>` (<module>) `` (e.g., `` `analysis-spec.md`, `specs/rx_ctrl_spec.md` (rx_ctrl) ``). **If no spec was used, omit this row.**
- **분석 소스 / 분석시간 / 사용모델 / 노력 / 소요시간 / 토큰 사용량**: write `(측정 중)` in the result file; `session_usage.py --fill` in step 2 of 3.6 replaces them with real values (e.g., `총 12개 파일, 3,450줄`, `2026-10-29 14:10`, `Opus 5.5`, `medium`, `12분 30초`, `총 1.85M (출력 42K)`). If measurement fails, "측정 불가".
- If there is unanalyzed scope or modules unused by top, add `| 미분석 범위 | … |` and `| top 미사용 모듈 | … |` rows at the end of the table.

### Summary table (요약)
- Use only the four columns `NO | 심각도 | 내용 | 상세`. There are no location, classification, or confidence columns (the location is in each detail's top table).
- The **내용** column holds the issue title written by the "Titles" rule below.
- Use the separator line exactly as in the example (wide 내용 column, all columns centered). No line breaks inside table cells.

### Titles
- **Short: 30–40 Korean characters, 45 at most.** It must fit on one line in the table.
- Write it as **"under what condition + what symptom"**, ending with a symptom visible from outside: 유실, 멈춤, 교착, 잘못된 state 진입, 가짜 출력, 값 오류, 중복 처리, 리셋 직후 오동작, 처리율 저하, 지연 증가, 자원 낭비, 타이밍 위험 …
  - Cycle optimization example: `done 후 IDLE 경유로 프레임마다 2사이클 버블, 처리율 저하`
  - Good: `srst 해제 직후 init 처리 후 ready가 1로 남아 입력 데이터 유실`
  - Good: `data_valid 없는 data_last로 가짜 결과 출력`
  - Good: `ack가 대기 진입 전에 오면 WAIT_ACK에서 멈춤`
  - Bad: `ready 갱신 조건 오류` (no symptom)
  - Bad: `rx_ctrl.v 84행의 ready 갱신 조건에 state_nxt 비교가 빠져 있어서 …` (too long, explains the cause)
- The detail title (`### V-001 <제목>`) is the same as the summary-table title.

### Details (상세)
- Each item gets a `#### <item name>` heading, with its content as a new paragraph below (items appear spaced apart).
- Item order (Korean item names): 심각도 근거 → 요약 → 발생 가능한 문제 → 문제 설명 → 신호 흐름 → 발생 조건 → 사이클 표 → 근거 → 수정 제안. Drop items that have nothing to say.
  - **사이클 표**: every issue where something happens over time, functional or optimization (section 6). Followed by the per-cycle reading lines.
  - **근거**: optimization issues only. Gain and cost (current vs. improved cycle comparison and added cost for cycles, width and share of unneeded cycles for power), and for an issue with no time axis the value or structure table that replaces the cycle table.
- The table at the top of each detail has the header `심각도 | 관련 신호`, one row with the severity and the signals, and then a `위치 | file:line` row. **관련 신호** lists only 2–5 main signal names directly involved (e.g., `srst`, `init`, `state`, `ready`). If a hierarchy path is needed, keep it short like `u_ctrl.ready`.
- **위치** row: one representative location where the problem starts (`file:line`). Two at most, joined with `, `, only if really needed.
- **Code locations (`file:line`) go only in this 위치 row.** The rest of the detail uses signal names only (the fix diff is the exception).
- Signal flow joins signal names with `→`: `init → state → ready → 출력 ready`
- **발생 조건**: one or two sentences giving the input order and timing that trigger it (and the spec/black-box condition it depends on, if any). For an **error issue** (severity reason 상-1–4, 중-1–4, 중-8, 하-1; not the cycle, area, timing, power, or unreachable-state ones), add these lines after the description as a bullet list, each only when it applies:
  - `- 문제가 되지 않는 조건: …` — what, if guaranteed, keeps the problem from occurring: an input order or interval, a parameter or setting range, a black-box behavior, a way of use. Concrete enough to copy into `analysis-spec.md` as a constraint, and checked against the cycle table: with the condition met, the failing cycle must not happen. Do not write a condition the code or the spec already guarantees (then it is not an issue; 하-1 is the exception: write the current assumption that must keep holding) or one that only restates the trigger ("이 상황이 없으면").
  - `- 의도 확인: …` — one question the designer can answer, when the behavior may be intended, and what the answer changes. **Required when the severity was lowered for possible intent** (severity procedure below).
  - Both may appear. If the problem occurs in every normal use and cannot be intended, write neither; never invent one to fill the line.
  - Example:
    ```
    fifo_core가 data_valid가 0인 사이클에 data_last를 1로 낼 때 생긴다.

    - 문제가 되지 않는 조건: fifo_core가 data_last를 항상 data_valid와 같은 사이클에만 1로 낸다.
    - 의도 확인: 빈 프레임도 결과를 한 번 내보내는 것이 의도인가? 의도라면 이슈가 아니다.
    ```

### Writing style (요약, 발생 가능한 문제, 문제 설명, 발생 조건)
Write for a reader who knows digital design but has **not read this code**. The prose explains; the cycle table and the diff prove.
- **Explain by meaning, not by expression.** No Verilog expressions or operators in prose (`~clear & wrproc`, `sizex > 0 && wrent`, `==`, `<=`). Say what the logic does: "clear가 아닌 동안의 wrproc를 한 클럭 늦춘 값". Expressions appear only in the diff. Stating the value of a signal is not an expression and is fine (`ready가 1인 동안`, `valid=0인 사이클`).
- **One fact per sentence, at most two signal names per sentence.** Split a sentence that lists what several signals do.
- **Give a signal its role the first time it appears in an issue**: `` `wrstt`(프레임 시작 표시) ``. After that the name alone is enough.
- **요약** and **발생 가능한 문제** must read without knowing any internal signal: name only ports and things the reader can see from outside (입력 프레임, 출력 구간, 남은 바이트). 요약 says what the block is doing at that point and what goes wrong.
- **문제 설명** follows this order, one or two sentences each:
  1. what the logic is meant to do
  2. the situation in which it goes wrong
  3. what the logic actually does in that situation
  4. what is seen from outside as a result
  When it is not a problem goes in 발생 조건, not here.
- **No shorthand in prose**: cycle labels such as `L+1`, `N-1`, or stage numbers are used only inside the cycle table and its reading lines. In prose say "마지막 입력 다음 사이클".
- Do not pack a derivation into parentheses. If a reason needs a sentence, give it a sentence.
- Numbers come with what they count: "32단" → "조건부 증가 32단", "512비트" → "mem 64칸 × 8비트 = 512비트".

Example (문제 설명):
- Bad: `alwrproc는 ~clear & wrproc로 만들어져 clear 사이클 다음에 0이 되고, wrstt는 wrproc & ~alwrproc라서 clear가 풀린 첫 사이클에 wrproc가 아직 1이면 프레임 시작으로 판단한다.`
- Good: `이 블록은 wrproc가 0에서 1로 바뀌는 순간을 프레임 시작으로 본다. 이를 위해 한 클럭 전의 wrproc를 alwrproc(이전 사이클의 구간 표시)에 기억해 둔다. 그런데 clear가 오면 이 기억이 0으로 지워진다. clear가 풀렸을 때 wrproc가 아직 1이면, 블록은 구간이 방금 시작된 것으로 착각한다. 그 결과 프레임의 남은 뒷부분이 새 프레임처럼 따로 출력된다.`

### Fix proposal (수정 제안)
The diff must be **complete enough to apply as it is**. A reader should be able to fix the code from the diff alone.
- **Include every line that changes**: the declaration of each new signal, its reset or initial value, and every place that uses it. Do not show only the key line.
- **Do not cut a block open**: if the diff shows the opening of an `always`, `function`, `case`, `generate`, or `begin`, it also shows its closing line. A long unchanged middle part may be shortened to one line `// ... (변경 없음)`; never drop it silently.
- **Several places → several diff blocks**, in source order. Above each block write one Korean line saying which part it is (e.g., `신호 선언`, `쓰기 쪽 always 블록`, `rdpop 조건`).
- **Copy code lines exactly as in the copy** (`reports/.nocomment/`, already read during the analysis; indentation, names, spacing). Context lines start with a space, removed lines with `-`, added lines with `+`.
  - Take the context and `-` lines from the **comment-free copy**, not the original: do not open the original file for the diff (one more call that re-reads the whole conversation). The line numbers are the same as the original, so the reader can find the place.
  - Drop comment-only lines (blank in the copy) from the context; keep a blank line only where it separates code. Do not write `// …` comments of the original back in; the copy has none. The `// ... (변경 없음)` marker is still allowed.
  - A line that had a trailing comment in the original is shown without it; this is expected, and the reader applies the change by the code.
- **Show that the fix works**: below the diff, write one or two lines saying which cycle of the cycle table changes and to what value (e.g., `수정 후: cycle 5에서 wrstt가 0으로 남아 두 번째 프레임이 생기지 않는다`). If the change is not obvious from that, add a short "수정 후" cycle table.
- **State side effects**: if the fix adds a cycle of latency, changes the timing of another signal, or needs a matching change elsewhere (a parent module, a delay chain length), say so and include that change in the diff.
- **One fix as a diff**: if there are alternatives (other ways to fix the same problem), show the recommended one as the diff and mention the others in one line each. A further improvement beyond this issue is not an alternative: put it in the diff or raise it as its own issue (3.4 "Fix re-check").
- A fix that only removes lines still shows the surrounding context lines so the place can be found.

### Design structure (설계 구조)
- In the `hier` code block, write the instance hierarchy from top with 2-space indentation. Each line is `instance : module`; only the first line is the top module name.
- Collapse array/generate instances into one line: `u_lane[0..3] : lane`
- **Append exactly one block-kind tag to every instance.** Decide by reading the code, not by the name. Each kind gets a different color in the PDF figure.

  | Tag | Block kind | Criteria |
  |:--:|------|------|
  | `[CTRL]` | Control | FSM, control/scheduling/arbitration, counter/timer-centric, configuration registers |
  | `[BUF]` | Buffer/Memory | FIFO, line buffer, RAM/ROM, register file, delay buffer |
  | `[DP]` | Datapath | arithmetic/logic, filters, accumulation, saturation, data conversion |
  | `[IF]` | Interface | bus/stream interfaces (AXI, APB, etc.), serial I/O, bridges |
  | `[CLK]` | Clock/Reset | clock generation/gating, reset generation/synchronization, CDC synchronizers |
  | `[BB]` | Black box | modules with no definition in the source folder (this tag regardless of kind) |

  - If several natures are mixed, pick the one main job of the module. For a parent block with submodules, use the kind with the largest share among its children.
  - If it is hard to decide, omit the tag (the figure guesses from the name or uses the generic block color).
  - **Grayboxes** (section 5.5) get one more `[GB]` after the block-kind tag: `u_fft : xfft_core [DP] [GB]`. In the figure they are marked with a dashed border and a `GB` label.
- No tag on the top line (first line).
- Do not reduce depth; write as much as you know. During PDF conversion the depth is reduced automatically so the figure stays within half a page, and hidden sub-instance counts appear as `+n`.
- Under the block, write the clock domains, reset structure, and FSM list on one line (in Korean, as in the example).

### Severity procedure (심각도 판정 절차)
Go through the list below **from the top, in order**, and take the grade of the first matching condition. Write that condition number in the detail's "심각도 근거".

**상**
| No. | Condition |
|:--:|------|
| 상-1 | Occurs under a normal input sequence the spec allows, and wrong data or loss goes out to top outputs |
| 상-2 | A hang/deadlock/state that cannot be escaped without reset |
| 상-3 | Missing synchronization, multi-bit CDC, etc. lead from metastability to a functional error |
| 상-4 | A register missing from the reset branch of a reset block (4.8) whose X after reset release can reach a top output, valid/handshake, FSM state, or an output-deciding control signal |

**중**
| No. | Condition |
|:--:|------|
| 중-1 | Misbehaves only under specific conditions such as boundary values or same-cycle simultaneous events, but those conditions are reachable in normal use |
| 중-2 | Misbehaves only for a few cycles right after reset release |
| 중-3 | A hang that reset does recover from (e.g., escapable via external abort, timeout, or restart) |
| 중-4 | Could become a "상" condition depending on black-box/graybox behavior or spec interpretation (needs confirmation) |
| 중-5 | Cycle optimization that doubles throughput or more, or cuts per-transaction latency by 30% or more, at register/mux-level added cost |
| 중-6 | A path likely to fail timing at the target clock, such as 2+ multiplies or 4+ adds in series within one cycle |
| 중-7 | Power optimization where a wide datapath (32 bits or more in total), a RAM, or a multiplier toggles, or is loaded with no enable, in most of the cycles in which its result is unused or its input cannot change, and one enable can stop it |
| 중-8 | A register missing from the reset branch of a reset block (4.8) that does not meet 상-4, even if no wrong value is shown |

**하**
| No. | Condition |
|:--:|------|
| 하-1 | Cannot occur with the current parameters/usage, but an assumption that breaks if parameters or input conditions change |
| 하-2 | Area optimization (duplicated operations/registers, excess bit width, dead logic including branches that can never be true, shareable resources) |
| 하-3 | Cycle optimization below the 중-5 threshold |
| 하-4 | Unreachable FSM state |
| 하-5 | Power optimization below the 중-7 threshold (including a narrower register missing its load enable), or coding that may keep the tool from inferring clock gating |

**Adjustment rules**
- If several conditions match, use the highest grade (highest in the list).
- If the scenario holds but **may be intended design behavior**, lower it one grade (상→중, 중→하, 하 stays; a 상-4/중-8 issue does not go below 중). Then append "(의도 확인 필요로 한 단계 낮춤)" to the end of the reason, and write the "의도 확인" line in 발생 조건.
- If none of the conditions above match, do not raise it as an issue.
- The 심각도 근거 line is written in Korean: condition number + one sentence. Examples: `상-2: ack가 WAIT_ACK에 들어가기 전에 지나가면 reset 없이는 빠져나오지 못함`, `중-1: 같은 사이클에 flush와 write가 오면 count가 1 어긋남 (의도 확인 필요로 한 단계 낮춤)`

### Coverage (점검 커버리지)
- Copy the 3.3 checklist results as is. Use two tables.
  - In-module: rows = module order from 3.3 (1) (excluding grayboxes and black boxes), columns = M1–M15
  - Inter-module: rows = modules with sub-instances (from top), columns = X1–X4
- Cell values are `-`, `OK`, or an issue link (`[V-001](#v-001)`). No empty cells.
- Write headers and column names exactly as in the example.

### Format rules
- Numbers are `V-` + 3 digits (`V-001`). Anchors are lowercase `{#v-001}`, links are `[보기](#v-001)`.
- Number, severity, and content in the summary table must match number, severity, and title in the details.
- If there are 0 issues, write "발견된 이슈 없음" instead of the summary table, and keep the design structure.

---

## 8. Prohibited

- Running external tools such as simulators, lint, or synthesis / creating testbench or assertion files
- Raising lint-level items or simple missing signals as issues (when no scenario leads to a problem). Exception: a register missing from the reset branch of a reset block is always raised (4.8)
- Generalities without a reachable path (scenario) ("CDC 위험이 있다", "리셋이 없어 위험하다", etc.)
- Classification codes, classification columns, or confidence marks
- Code locations (`file:line`) in the summary table, or in details outside the 위치 row (except the fix diff)
- Conclusions drawn only from previous results without checking the current code
- Modifying RTL
- Silently omitting scope that could not be analyzed
- Reordering the 3.3 checklist or skipping checks; writing the result file before all coverage cells are filled
- Aiming at a number of issues, stopping a check at its first issue, or folding problems with different root causes into one issue
- Deciding severity without a condition number from the severity procedure
- A functional issue without a cycle table (the only exception is an M15 issue shown with concrete values, 3.4); a cycle table without its reading lines
- Verilog expressions or shorthand cycle labels in the prose of 요약 / 발생 가능한 문제 / 문제 설명
- A fix diff that shows only the key line, cuts a block open, or leaves out the declaration of a new signal
- Mentioning a further improvement only in words, without a diff or its own issue
- Reusing working notes, tables, coverage, or conclusions from an earlier analysis in the same session
- Reading or grepping the original source files instead of `reports/.nocomment/` (the fix diff included), or using code comments as evidence
- Filling M1, M7, M9, M11, M12, or M13 cells before every row of the 3.2 tables they depend on has been judged
- Asserting black-box internal behavior by guessing
- Raising problems that start and end inside a graybox; proposing fixes to graybox code
- Using Verilog files outside the source folder in the analysis
- Reading, searching, listing, or writing anything outside the project folder and its subfolders unless the user says so (scripts' own temp files, fonts, session log, and the files linked in the spec's `## 서브모듈 스펙` excepted; CLAUDE.md 일반 원칙)
- Creating analysis result files other than `reports/<top>_review_<tag>/<top>_review_<tag>.md`
- Writing responses or the result file in English (everything the user sees is Korean)
