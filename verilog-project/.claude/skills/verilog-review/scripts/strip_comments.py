#!/usr/bin/env python3
"""주석을 뺀 분석용 사본을 만든다 (verilog-review 3.0).

- --src 폴더 아래 *.v *.sv *.vh *.svh 파일과 include 파일(*.inc *.h *.vinc *.svi)을 같은 상대 경로로 --out 폴더에 복사한다.
- // 줄 주석과 /* */ 블록 주석을 지우고 공백 한 칸만 남긴다. 줄바꿈은 그대로 두므로 줄 번호가 원본과 같다.
- 각 줄 끝의 공백을 지운다 (주석만 있던 줄은 빈 줄이 된다). 토큰을 아끼기 위해서다.
- 문자열 "..." 안과 escaped identifier(\\name) 안의 //, /* 는 주석으로 보지 않는다.
- pragma 주석(synopsys, synthesis, pragma, translate_off 등으로 시작)은 남긴다.
- 스펙(analysis-spec.md)은 다루지 않는다 (세션 시작 때 원본을 그대로 읽는다).
- --out 은 reports/.nocomment 이거나 그 아래여야 한다. 실행할 때마다 지우고 새로 만든다.
- 원본은 읽기만 한다.
- --top <모듈> 을 주면 사본을 만든 뒤 사전 확인(3.0)용 구성 스캔 결과도 출력한다 (호출 하나로 끝내기 위해서다).
  파일별 줄 수, 모듈 정의 위치, 모듈별 인스턴스(모듈 이름, 인스턴스 이름, 위치), `include 와 사본에 없는 include 파일,
  top부터 따라간 분류(분석 / 그레이박스 / 블랙박스 / 미사용 / 중복 정의).
  인스턴스는 "<모듈> [#(...)] <인스턴스> [배열] (" 형태를 사본 글자로 찾은 것이다. 키워드로 시작하는 문장은 뺀다.
"""
import argparse
import os
import re
import shutil
import sys

# include 파일(.inc .h .vinc .svi)도 사본에 넣는다 (분석 소스 줄 수 집계는 session_usage.py가 .v .sv .vh .svh만 센다)
EXTS = ('.v', '.sv', '.vh', '.svh', '.inc', '.h', '.vinc', '.svi')
PRAGMA = re.compile(
    r'\s*(synopsys|synthesis|pragma|cadence|ambit|xilinx|altera|'
    r'translate_off|translate_on|full_case|parallel_case)\b', re.I)


def blank(text):
    """주석 text를 공백 한 칸과 줄바꿈만 남긴다 (토큰 절약, 줄 번호 유지)."""
    return ' ' + ''.join(c for c in text if c in '\r\n')


TRAIL = re.compile(r'[ \t]+(?=\r?\n|\Z)')


def strip(src):
    out = []
    i, n = 0, len(src)
    removed = kept = 0
    while i < n:
        c = src[i]
        if c == '"':                                   # 문자열
            j = i + 1
            while j < n and src[j] != '"' and src[j] != '\n':
                j += 2 if src[j] == '\\' else 1
            j = min(j + 1, n)
            out.append(src[i:j]); i = j
        elif c == '\\':                                # escaped identifier
            j = i + 1
            while j < n and not src[j].isspace():
                j += 1
            out.append(src[i:j]); i = j
        elif src.startswith('//', i):                  # 줄 주석
            j = src.find('\n', i)
            j = n if j < 0 else j
            if j > i and src[j - 1] == '\r':
                j -= 1
            body = src[i:j]
            if PRAGMA.match(body[2:]):
                out.append(body); kept += 1
            else:
                out.append(blank(body)); removed += 1
            i = j
        elif src.startswith('/*', i):                  # 블록 주석
            j = src.find('*/', i + 2)
            j = n if j < 0 else j + 2
            body = src[i:j]
            if PRAGMA.match(body[2:]):
                out.append(body); kept += 1
            else:
                out.append(blank(body)); removed += 1
            i = j
        else:
            j = i + 1
            while j < n and src[j] not in '"\\/':
                j += 1
            out.append(src[i:j]); i = j
    return TRAIL.sub('', ''.join(out)), removed, kept


def read(path):
    raw = open(path, 'rb').read()
    for enc in ('utf-8', 'latin-1'):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', required=True, help='소스 폴더 (Verilog 사본을 만든다)')
    ap.add_argument('--out', default='reports/.nocomment')
    ap.add_argument('--top', help='주면 사본을 만든 뒤 사전 확인용 구성 스캔 결과도 출력한다')
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    guard = os.path.abspath('reports/.nocomment')
    if not (out == guard or out.startswith(guard + os.sep)):
        sys.exit(f'오류: --out은 reports/.nocomment 아래여야 합니다: {a.out}')
    src = os.path.abspath(a.src)
    if not os.path.isdir(src):
        sys.exit(f'오류: 소스 폴더가 없습니다: {a.src}')
    if out == src or out.startswith(src + os.sep) or src.startswith(out + os.sep):
        sys.exit('오류: --src와 --out이 겹칩니다')

    if os.path.exists(out):
        shutil.rmtree(out)
    os.makedirs(out)
    files = removed = kept = 0
    for root, dirs, names in os.walk(src):
        dirs.sort()
        for name in sorted(names):
            if not name.lower().endswith(EXTS):
                continue
            p = os.path.join(root, name)
            text, enc = read(p)
            new, r, k = strip(text)
            if new.count('\n') != text.count('\n'):
                sys.exit(f'오류: 줄 수가 달라졌습니다: {p}')
            q = os.path.join(out, os.path.relpath(p, src))
            os.makedirs(os.path.dirname(q), exist_ok=True)
            with open(q, 'w', encoding=enc, newline='') as f:
                f.write(new)
            files += 1; removed += r; kept += k
    print(f'사본: {a.out} (파일 {files}개, 지운 주석 {removed}개, 남긴 pragma {kept}개)')
    if a.top:
        scan(out, a.top)


# ---- 구성 스캔 (--top) ----
KEYWORDS = set('''
always always_comb always_ff always_latch and assert assign assume automatic begin bit buf bufif0 bufif1 byte case casex casez
class clocking cmos const constraint cover covergroup coverpoint deassign default defparam disable do else end endcase endclass
endclocking endfunction endgenerate endgroup endinterface endmodule endpackage endprogram endproperty endsequence endspecify
endtask enum event export extends extern final for force foreach forever fork function generate genvar if iff import initial inout
input int integer interface join join_any join_none localparam logic longint macromodule modport module nand negedge new nmos nor
not notif0 notif1 or output package parameter pmos posedge primitive priority program property pull0 pull1 pulldown pullup rcmos
real realtime reg release repeat restrict return rnmos rpmos rtran rtranif0 rtranif1 scalared sequence shortint shortreal signed
specify specparam static string struct super supply0 supply1 table task this time timeprecision timeunit tran tranif0 tranif1 tri
tri0 tri1 triand trior trireg type typedef union unique unique0 unsigned var vectored virtual void wait wand while wire with wor
xnor xor'''.split())
IDENT = re.compile(r"[A-Za-z_][\w$]*|\\\S+")
CAND = re.compile(r"(?<![\w$.'`\\])([A-Za-z_][\w$]*)")
MODDEF = re.compile(r'^[ \t]*(module|macromodule|interface|program)\s+(?:automatic\s+|static\s+)?([A-Za-z_][\w$]*|\\\S+)', re.M)
ENDDEF = {'module': 'endmodule', 'macromodule': 'endmodule', 'interface': 'endinterface', 'program': 'endprogram'}
INCLUDE = re.compile(r'`include\s+"([^"]+)"')


def blank_strings(t):
    return re.sub(r'"(?:\\.|[^"\\\n])*"', lambda m: '"' + ' ' * (len(m.group(0)) - 2) + '"', t)


def skip_ws(t, i):
    while i < len(t) and t[i].isspace():
        i += 1
    return i


def skip_group(t, i, o, c):
    """t[i] == o 인 괄호 묶음을 건너뛴 위치. 짝이 없으면 -1."""
    d = 0
    for j in range(i, len(t)):
        if t[j] == o:
            d += 1
        elif t[j] == c:
            d -= 1
            if d == 0:
                return j + 1
        elif t[j] == ';' and o == '(':
            return -1
    return -1


def instances(body):
    """(모듈, 인스턴스, body 안 위치) 목록."""
    found, i = [], 0
    while True:
        m = CAND.search(body, i)
        if not m:
            return found
        i = m.end()
        mod = m.group(1)
        if mod in KEYWORDS:
            continue
        j = skip_ws(body, i)
        if j < len(body) and body[j] == '#':
            j = skip_ws(body, j + 1)
            if j >= len(body) or body[j] != '(':
                continue
            j = skip_group(body, j, '(', ')')
            if j < 0:
                continue
            j = skip_ws(body, j)
        n = IDENT.match(body, j)
        if not n or n.group(0) in KEYWORDS:
            continue
        k = skip_ws(body, n.end())
        while k < len(body) and body[k] == '[':
            k = skip_group(body, k, '[', ']')
            if k < 0:
                break
            k = skip_ws(body, k)
        if k < 0 or k >= len(body) or body[k] != '(':
            continue
        found.append((mod, n.group(0), m.start()))
        i = k


def scan(out, top):
    files, defs, inst, incs = [], {}, {}, []
    for root, dirs, names in os.walk(out):
        dirs.sort()
        for name in sorted(names):
            p = os.path.join(root, name)
            rel = os.path.relpath(p, out).replace(os.sep, '/')
            raw = read(p)[0]
            for m in INCLUDE.finditer(raw):
                incs.append((rel, raw.count('\n', 0, m.start()) + 1, m.group(1)))
            t = blank_strings(raw)
            gb = 'graybox' in rel.split('/')[:-1]
            files.append((rel, t.count('\n') + (0 if t.endswith('\n') else 1), gb))
            for m in MODDEF.finditer(t):
                e = t.find(ENDDEF[m.group(1)], m.end())
                e = len(t) if e < 0 else e
                defs.setdefault(m.group(2), []).append((rel, t.count('\n', 0, m.start()) + 1, gb))
                lst = inst.setdefault(m.group(2), [])
                if len(defs[m.group(2)]) == 1:
                    for mod, name_, pos in instances(t[m.end():e]):
                        lst.append((mod, name_, f'{rel}:{t.count(chr(10), 0, m.end() + pos) + 1}'))

    print('\n[구성 스캔] (사본 기준, 줄 번호는 원본과 같음)')
    print('파일 (줄 수):')
    for rel, n, gb in files:
        print(f'  {rel} {n}' + (' [graybox]' if gb else ''))
    print('모듈 정의:')
    for mod, locs in defs.items():
        print(f'  {mod}: ' + ', '.join(f'{r}:{l}' for r, l, _ in locs))
    print('인스턴스 (모듈 인스턴스 위치):')
    for mod, lst in inst.items():
        if lst:
            print(f'  {mod} 안: ' + '; '.join(f'{m} {n} {loc}' for m, n, loc in lst))
    names = {os.path.basename(r) for r, _, _ in files}
    if incs:
        print('include: ' + ', '.join(f'{r}:{l} "{f}"' + ('' if os.path.basename(f) in names else ' (사본에 없음)')
                                      for r, l, f in incs))

    if top not in defs:
        print(f'분류: top {top} 정의 없음. 어디서도 인스턴스되지 않는 모듈: '
              + (', '.join(m for m in defs if not any(m == x for l in inst.values() for x, _, _ in l)) or '없음'))
        return
    used, order, where = set(), [], {}
    queue = [(top, top)]                      # (모듈, 계층 경로)
    while queue:
        mod, path = queue.pop(0)
        where.setdefault(mod, []).append('(top)' if path == top else path)
        if mod in used:
            continue
        used.add(mod); order.append(mod)
        for m, n, _ in inst.get(mod, []):
            queue.append((m, f'{path}.{n}'))
    rows = {'분석': [], '그레이박스': [], '블랙박스': []}
    for mod in order:
        locs = ', '.join(where[mod][:3]) + (f' 외 {len(where[mod]) - 3}곳' if len(where[mod]) > 3 else '')
        if mod not in defs:
            rows['블랙박스'].append(f'{mod} [{locs}]')
        else:
            r, _, gb = defs[mod][0]
            rows['그레이박스' if gb else '분석'].append(f'{mod} ({r}) [{locs}]')
    print('분류 (top부터 따라감):')
    for k, v in rows.items():
        if v:
            print(f'  {k}: ' + '; '.join(v))
    unused = [f'{m} ({defs[m][0][0]})' for m in defs if m not in used]
    if unused:
        print('  미사용: ' + ', '.join(unused))
    dup = [f'{m} (' + ', '.join(f'{r}:{l}' for r, l, _ in v) + ')' for m, v in defs.items() if len(v) > 1]
    if dup:
        print('  중복 정의: ' + '; '.join(dup))


if __name__ == '__main__':
    main()
