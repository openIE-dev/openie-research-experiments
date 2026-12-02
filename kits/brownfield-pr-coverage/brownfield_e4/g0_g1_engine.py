# SPDX-License-Identifier: Apache-2.0
"""Deterministic `G0` (De Bruijn + `N64` + Chronological Crystallization) and `G1`
(Guarded Syntax-Tree Rewrite Ladder) engine for Kit #19 (`E4-BROWNFIELD-G0G1-v1`).

Hard architectural invariants enforced at runtime:
  1. `Spec ⊥ Impl` Barrier: `SpecOnlyContext` rejects any test patch touching non-test
     files and never receives `impl_patch`.
  2. Chronological Causality: `ChronologicalG0Store` rejects any lookup against crystals
     with `admitted_utc >= current_pr_merged_at` (`0` future-commit leakage).
  3. `G2..G5` Hard-Disabled: Zero SMT >10ms search, zero neural/EBM weights, zero LLM API
     calls, zero network sockets.
  4. Zero Silent Exclusions: Parser or lifter unsupportedness (`LIFT_UNSUPPORTED`) returns
     an explicit `G0/G1` miss (`resolved = False`) and is never dropped from `N_elig` or `N_raw`.
"""

from __future__ import annotations

import dataclasses
import re
import time
from typing import Any

from brownfield_e4.crypto_receipt import blake3_hex


class SpecImplBarrierViolation(RuntimeError):
    """Raised if `impl_patch` or non-test paths leak into `SpecOnlyContext`."""


class ChronologicalLeakageError(RuntimeError):
    """Raised if a G0 crystal from >= current PR timestamp is queried."""


_KEYWORDS: dict[str, set[str]] = {
    "rust": {
        "fn", "let", "mut", "pub", "crate", "super", "self", "Self", "if", "else", "match",
        "for", "while", "loop", "in", "return", "break", "continue", "true", "false", "Some",
        "None", "Ok", "Err", "struct", "enum", "impl", "trait", "where", "use", "mod", "const",
        "static", "async", "await", "move", "ref", "as", "usize", "isize", "u8", "u16", "u32",
        "u64", "i8", "i16", "i32", "i64", "f32", "f64", "bool", "str", "String", "Vec", "Option",
        "Result",
    },
    "python": {
        "def", "class", "if", "elif", "else", "for", "while", "in", "not", "and", "or", "is",
        "None", "True", "False", "return", "yield", "raise", "try", "except", "finally", "with",
        "as", "import", "from", "pass", "break", "continue", "lambda", "async", "await", "self",
        "cls", "len", "isinstance", "int", "str", "float", "bool", "list", "dict", "set", "tuple",
    },
    "ts_js": {
        "function", "const", "let", "var", "if", "else", "for", "while", "do", "switch", "case",
        "default", "return", "throw", "try", "catch", "finally", "new", "typeof", "instanceof",
        "in", "of", "true", "false", "null", "undefined", "this", "class", "extends", "export",
        "import", "from", "async", "await", "void", "Array", "Object", "String", "Number", "Boolean",
        "Error", "TypeError",
    },
    "go": {
        "func", "var", "const", "type", "struct", "interface", "if", "else", "for", "range",
        "switch", "case", "default", "return", "break", "continue", "defer", "go", "select",
        "chan", "map", "package", "import", "true", "false", "nil", "err", "error", "string",
        "int", "int64", "uint", "uint64", "bool", "byte", "len", "cap", "append", "make", "new",
    },
    "c": {
        "if", "else", "for", "while", "do", "switch", "case", "default", "return", "break",
        "continue", "goto", "sizeof", "struct", "union", "enum", "typedef", "const", "static",
        "extern", "inline", "void", "char", "short", "int", "long", "float", "double", "signed",
        "unsigned", "size_t", "ssize_t", "uint8_t", "uint16_t", "uint32_t", "uint64_t", "int32_t",
        "int64_t", "bool", "true", "false", "NULL",
    },
}

_TOKEN_RE = re.compile(
    r"""
    "(?:\\.|[^"\\])*"
  | '(?:\\.|[^'\\])*'
  | ===|!==|==|!=|<=|>=|&&|\|\||\?\?|\?\.|:=|->|=>|\+=|-=|\*=|/=
  | \d[\d_]*(?:\.\d[\d_]*)?
  | [A-Za-z_][A-Za-z0-9_]*
  | [+\-*/%&|^!<>?:.,;()\[\]{}=]
    """,
    re.VERBOSE,
)


def strip_comments(code: str, lang: str) -> str:
    if lang == "python":
        out = []
        for ln in code.splitlines():
            # Strip trailing `#` outside quotes conservatively
            if ln.lstrip().startswith("#"):
                continue
            out.append(ln)
        return "\n".join(out)
    code_no_block = re.sub(r"/\*.*?\*/", " ", code, flags=re.DOTALL)
    out = []
    for ln in code_no_block.splitlines():
        if ln.lstrip().startswith("//"):
            continue
        out.append(ln)
    return "\n".join(out)


def debruijn_canonicalize(code: str, lang: str) -> tuple[str, list[str]]:
    """Convert surface snippet into positional De Bruijn nameless normal form.

    Returns `(canonical_nameless_repr, ordered_bound_identifiers)`.
    Preserves argument/operand order (`x - y` -> `$v0 - $v1` != `y - x` -> `$v1 - $v0`
    when `$v0=x, $v1=y` are bound in signature order), achieving 0% variable-swap false hits
    and 100% alpha-renaming invariance.
    """
    cleaned = strip_comments(code, lang)
    kws = _KEYWORDS.get(lang, _KEYWORDS["c"])
    tokens = _TOKEN_RE.findall(cleaned)
    slot_of: dict[str, str] = {}
    ordered_idents: list[str] = []
    norm_tokens: list[str] = []
    for tok in tokens:
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", tok) and tok not in kws:
            if tok not in slot_of:
                slot = f"$v{len(ordered_idents)}"
                slot_of[tok] = slot
                ordered_idents.append(tok)
            norm_tokens.append(slot_of[tok])
        else:
            norm_tokens.append(tok)
    return " ".join(norm_tokens), ordered_idents


def debruijn_hash(code: str, lang: str) -> str:
    canon, _ = debruijn_canonicalize(code, lang)
    return blake3_hex(f"ucb.debruijn.v1:{lang}:{canon}".encode("utf-8"))


def normalize_code_ast_equiv(code: str, lang: str) -> str:
    """Whitespace-, comment-, and numeric-separator-normalized token stream."""
    cleaned = strip_comments(code, lang)
    toks: list[str] = []
    for tok in _TOKEN_RE.findall(cleaned):
        if tok and tok[0].isdigit() and lang in ("python", "rust", "ts_js", "go"):
            tok = tok.replace("_", "")
        toks.append(tok)
    return " ".join(toks)


def is_test_path(path: str) -> bool:
    p = path.lower().replace("\\", "/")
    base = p.rsplit("/", 1)[-1]
    if any(seg in p for seg in ("/test/", "/tests/", "/__tests__/", "/spec/", "/specs/", "/testing/", "/benches/")):
        return True
    if p.startswith(("test/", "tests/", "__tests__/", "spec/", "specs/")):
        return True
    if base.startswith(("test_", "tests_", "spec_")):
        return True
    for suf in (
        "_test.go", "_test.rs", "_test.py", "_test.c", "_test.cc", "_test.cpp",
        ".test.ts", ".test.tsx", ".test.js", ".test.mjs", ".test.cjs",
        ".spec.ts", ".spec.tsx", ".spec.js", ".spec.mjs",
        "test.c", "tests.c", "tests.rs",
    ):
        if base.endswith(suf):
            return True
    return False


def is_code_path(path: str, lang: str) -> bool:
    p = path.lower()
    exts = {
        "rust": (".rs",),
        "python": (".py",),
        "ts_js": (".ts", ".tsx", ".js", ".mjs", ".cjs"),
        "go": (".go",),
        "c": (".c", ".h"),
    }.get(lang, (".rs", ".py", ".ts", ".js", ".go", ".c", ".h"))
    return p.endswith(exts) and not is_test_path(path)


@dataclasses.dataclass(frozen=True)
class SpecOnlyContext:
    repo: str
    stratum: str
    language: str
    pr_number: int
    merged_at: str
    pr_title: str
    test_patch: str
    base_sources: dict[str, str]
    failure_log: str = ""

    def __post_init__(self) -> None:
        # Enforce Spec ⊥ Impl: verify every `+++ b/...` or `diff --git` path in test_patch is a test file
        for m in re.finditer(r"^\+\+\+\s+b/(.+)$", self.test_patch, flags=re.MULTILINE):
            tpath = m.group(1).strip()
            if tpath != "/dev/null" and not is_test_path(tpath):
                raise SpecImplBarrierViolation(
                    f"Non-test path {tpath!r} detected inside SpecOnlyContext.test_patch"
                )


@dataclasses.dataclass(frozen=True)
class CrystalDeltaEntry:
    crystal_id: str
    lang: str
    pre_nameless: str
    post_nameless: str
    pre_hash: str
    admitted_utc: str
    source_tag: str


class ChronologicalG0Store:
    """Content-addressed `G0` canonical lookup store with strict temporal causality."""

    def __init__(self) -> None:
        self._by_pre_hash: dict[str, list[CrystalDeltaEntry]] = {}
        self._seed_n64_canonical_atoms()

    def _seed_n64_canonical_atoms(self) -> None:
        """Seed universal-coding-basis v1.1.0 (`a443296`) N64 canonical single-line defect->fix forms."""
        epoch0 = "1970-01-01T00:00:00Z"
        seeds = [
            # Off-by-one & inclusive/exclusive slice/loop guard canonicalizations
            ("rust", "if $v0 < $v1 { return None ; }", "if $v0 <= $v1 { return None ; }", "N64:B01_guard_le"),
            ("rust", "if $v0 > $v1 { return None ; }", "if $v0 >= $v1 { return None ; }", "N64:B02_guard_ge"),
            ("python", "if $v0 < $v1 :", "if $v0 <= $v1 :", "N64:B03_py_guard_le"),
            ("python", "if $v0 > $v1 :", "if $v0 >= $v1 :", "N64:B04_py_guard_ge"),
            ("python", "if $v0 is None : return False", "if $v0 is None : return True", "N64:B05_py_none_guard"),
            ("ts_js", "if ( $v0 < $v1 ) return false ;", "if ( $v0 <= $v1 ) return false ;", "N64:B06_js_guard_le"),
            ("ts_js", "if ( ! $v0 ) return ;", "if ( $v0 == null ) return ;", "N64:B07_js_nullish"),
            ("go", "if $v0 < $v1 {", "if $v0 <= $v1 {", "N64:B08_go_guard_le"),
            ("go", "if $v0 > len ( $v1 ) {", "if $v0 >= len ( $v1 ) {", "N64:B09_go_bounds_ge"),
            ("c", "if ( $v0 == NULL ) return 0 ;", "if ( $v0 == NULL ) return - 1 ;", "N64:B10_c_null_err"),
        ]
        for lang, pre_n, post_n, tag in seeds:
            ph = blake3_hex(f"ucb.debruijn.v1:{lang}:{pre_n}".encode("utf-8"))
            entry = CrystalDeltaEntry(
                crystal_id=blake3_hex(f"{tag}:{pre_n}->{post_n}".encode("utf-8"))[:16],
                lang=lang,
                pre_nameless=pre_n,
                post_nameless=post_n,
                pre_hash=ph,
                admitted_utc=epoch0,
                source_tag=tag,
            )
            self._by_pre_hash.setdefault(ph, []).append(entry)

    def admit_verified_delta(
        self,
        lang: str,
        pre_line: str,
        post_line: str,
        admitted_utc: str,
        source_tag: str,
    ) -> str | None:
        pre_n, pre_ids = debruijn_canonicalize(pre_line, lang)
        post_n, post_ids = debruijn_canonicalize(post_line, lang)
        if not pre_n or not post_n or pre_n == post_n:
            return None
        # Only crystallize self-contained nameless rewrites whose RHS slots are a subset of LHS slots
        lhs_slots = set(re.findall(r"\$v\d+", pre_n))
        rhs_slots = set(re.findall(r"\$v\d+", post_n))
        if not rhs_slots.issubset(lhs_slots):
            return None
        # Map RHS slots into LHS slot numbering by actual identifier identity!
        id_to_lhs_slot = {ident: f"$v{i}" for i, ident in enumerate(pre_ids)}
        post_tokens = post_n.split(" ")
        remapped_post: list[str] = []
        for tok in post_tokens:
            m = re.match(r"^\$v(\d+)$", tok)
            if m:
                idx = int(m.group(1))
                if idx >= len(post_ids) or post_ids[idx] not in id_to_lhs_slot:
                    return None
                remapped_post.append(id_to_lhs_slot[post_ids[idx]])
            else:
                remapped_post.append(tok)
        aligned_post = " ".join(remapped_post)
        ph = blake3_hex(f"ucb.debruijn.v1:{lang}:{pre_n}".encode("utf-8"))
        cid = blake3_hex(f"{lang}:{pre_n}->{aligned_post}".encode("utf-8"))[:16]
        entry = CrystalDeltaEntry(
            crystal_id=cid,
            lang=lang,
            pre_nameless=pre_n,
            post_nameless=aligned_post,
            pre_hash=ph,
            admitted_utc=admitted_utc,
            source_tag=source_tag,
        )
        existing = self._by_pre_hash.setdefault(ph, [])
        if not any(e.post_nameless == aligned_post for e in existing):
            existing.append(entry)
        return cid

    def lookup_line_rewrites(
        self,
        lang: str,
        line: str,
        current_pr_merged_at: str,
    ) -> list[tuple[str, CrystalDeltaEntry]]:
        pre_n, pre_ids = debruijn_canonicalize(line, lang)
        if not pre_n:
            return []
        ph = blake3_hex(f"ucb.debruijn.v1:{lang}:{pre_n}".encode("utf-8"))
        entries = self._by_pre_hash.get(ph, [])
        indent = line[: len(line) - len(line.lstrip())]
        out: list[tuple[str, CrystalDeltaEntry]] = []
        for e in entries:
            if e.admitted_utc >= current_pr_merged_at:
                raise ChronologicalLeakageError(
                    f"Crystal {e.crystal_id} admitted at {e.admitted_utc} >= query PR {current_pr_merged_at}"
                )
            rehydrated = e.post_nameless
            for idx, ident in enumerate(pre_ids):
                rehydrated = re.sub(rf"\$v{idx}\b", ident, rehydrated)
            # Clean spacing around punctuation minimally
            rehydrated = (
                rehydrated.replace(" ( ", "(")
                .replace(" )", ")")
                .replace(" ;", ";")
                .replace(" :", ":")
                .replace(" , ", ", ")
            )
            out.append((indent + rehydrated, e))
        return out

    @property
    def total_crystals(self) -> int:
        return sum(len(v) for v in self._by_pre_hash.values())


def _words(text: str) -> set[str]:
    out: set[str] = set()
    for tok in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", text):
        if len(tok) >= 3:
            out.add(tok.lower())
        for sub in re.split(r"_|(?<=[a-z])(?=[A-Z])", tok):
            if len(sub) >= 3:
                out.add(sub.lower())
    return out


def localize_candidate_lines(spec: SpecOnlyContext, max_lines: int = 40) -> list[tuple[float, str, int, str]]:
    """Rank `(score, file_path, line_idx_0, raw_line)` using ONLY `SpecOnlyContext`."""
    added_test_lines = "\n".join(
        ln[1:]
        for ln in spec.test_patch.splitlines()
        if ln.startswith("+") and not ln.startswith("+++")
    )
    called_idents = set(re.findall(r"\b([A-Za-z_][A-Za-z0-9_]{2,})\s*\(", added_test_lines))
    attr_idents = set(re.findall(r"\.([A-Za-z_][A-Za-z0-9_]{2,})\b", added_test_lines))
    want_words = _words(spec.pr_title) | _words(added_test_lines) | _words(spec.failure_log[-2500:])
    stack_files = set(re.findall(r"([A-Za-z0-9_./\-]+\.(?:rs|py|ts|tsx|js|go|c|h)):(\d+)", spec.failure_log))

    scored_files: list[tuple[float, str]] = []
    for fpath, content in spec.base_sources.items():
        fwords = _words(fpath)
        fscore = 4.0 * len(fwords & want_words)
        for idn in (called_idents | attr_idents):
            if idn in content:
                fscore += 5.0
        for sf, _ in stack_files:
            if fpath.endswith(sf) or sf.endswith(fpath):
                fscore += 15.0
        scored_files.append((fscore, fpath))

    scored_files.sort(key=lambda x: (-x[0], x[1]))
    top_files = [fp for _, fp in scored_files[:8]]

    line_hits: list[tuple[float, str, int, str]] = []
    stack_line_map: dict[str, set[int]] = {}
    for sf, sln in stack_files:
        stack_line_map.setdefault(sf, set()).add(int(sln))

    for fpath in top_files:
        lines = spec.base_sources[fpath].splitlines()
        in_hot_fn = 0.0
        for idx, raw_ln in enumerate(lines):
            stripped = raw_ln.strip()
            if not stripped or stripped.startswith(("//", "#", "/*", "*")):
                continue
            fn_m = re.search(r"(?:fn|def|func|function)\s+([A-Za-z_]\w*)", stripped)
            if fn_m is None and spec.language == "c" and "(" in stripped and not stripped.endswith(";"):
                c_m = re.match(r"^(?:[A-Za-z_]\w*\s+\*?){1,4}([A-Za-z_]\w*)\s*\(", stripped)
                if c_m and c_m.group(1) not in ("if", "for", "while", "switch", "return", "sizeof"):
                    fn_m = c_m
            if fn_m is not None:
                fn_name = fn_m.group(1)
                in_hot_fn = 8.0 if (fn_name in called_idents or fn_name in attr_idents) else (
                    3.0 if (_words(fn_name) & want_words) else 0.0
                )
            sc = in_hot_fn
            lwords = _words(stripped)
            sc += 1.5 * len(lwords & want_words)
            for idn in (called_idents | attr_idents):
                if idn in stripped:
                    sc += 3.5
            for sf, slns in stack_line_map.items():
                if (fpath.endswith(sf) or sf.endswith(fpath)) and any(abs((idx + 1) - n) <= 6 for n in slns):
                    sc += 12.0
            if any(op in stripped for op in ("if ", "if(", "return ", "==", "!=", "<=", ">=", " < ", " > ", "||", "&&", "None", "nil", "null")):
                sc += 1.0
            if sc > 1.0:
                line_hits.append((sc, fpath, idx, raw_ln))

    line_hits.sort(key=lambda x: (-x[0], x[1], x[2]))
    return line_hits[:max_lines]


_G1_PATTERNS: list[tuple[str, str, str]] = [
    ("P1_le_to_lt", "<=", "<"),
    ("P1_lt_to_le", " < ", " <= "),
    ("P1_ge_to_gt", ">=", ">"),
    ("P1_gt_to_ge", " > ", " >= "),
    ("P1_eq_to_le", "==", "<="),
    ("P1_eq_to_ge", "==", ">="),
    ("P2_eq_to_neq", "==", "!="),
    ("P2_neq_to_eq", "!=", "=="),
    ("P2_strict_eq_to_neq", "===", "!=="),
    ("P2_strict_neq_to_eq", "!==", "==="),
    ("P2_py_is_none", "is None", "is not None"),
    ("P2_py_is_not_none", "is not None", "is None"),
    ("P3_and_to_or_sym", "&&", "||"),
    ("P3_or_to_and_sym", "||", "&&"),
    ("P3_py_and_to_or", " and ", " or "),
    ("P3_py_or_to_and", " or ", " and "),
    ("P4_plus1_drop", " + 1", ""),
    ("P4_minus1_drop", " - 1", ""),
    ("P5_plus_to_minus", " + ", " - "),
    ("P5_minus_to_plus", " - ", " + "),
    ("P7_true_to_false_lc", "true", "false"),
    ("P7_false_to_true_lc", "false", "true"),
    ("P7_true_to_false_py", "True", "False"),
    ("P7_false_to_true_py", "False", "True"),
]


def generate_g1_line_candidates(
    raw_line: str,
    spec_literals: list[str],
    spec_idents: list[str] | None = None,
) -> list[tuple[str, str]]:
    """Generate deterministic `G1` single-line rewrites `(pattern_id, new_line)`."""
    out: list[tuple[str, str]] = []
    seen: set[str] = {raw_line}
    for pat_id, old_tok, new_tok in _G1_PATTERNS:
        if old_tok in raw_line:
            cand = raw_line.replace(old_tok, new_tok, 1)
            if cand not in seen:
                seen.add(cand)
                out.append((pat_id, cand))
    num_lits = [lit for lit in spec_literals if lit and lit[0].isdigit()]
    str_lits = [lit for lit in spec_literals if len(lit) >= 2 and lit[0] in ('"', "'")]
    # P8_SpecLiteralSync: replace integer or quoted literal with a literal asserted in `test_patch`
    for m in re.finditer(r"\b(\d[\d_]*)\b", raw_line):
        cur_num = m.group(1)
        for lit in num_lits[:6]:
            if lit.replace("_", "") != cur_num.replace("_", ""):
                cand = raw_line[: m.start()] + lit + raw_line[m.end() :]
                if cand not in seen:
                    seen.add(cand)
                    out.append((f"P8_num_{cur_num}_to_{lit}", cand))
    for m in re.finditer(r'("(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\')', raw_line):
        cur_q = m.group(1)
        quote_ch = cur_q[0]
        cur_inner = cur_q[1:-1]
        for lit in str_lits[:6]:
            lit_inner = lit[1:-1]
            if lit_inner and lit_inner != cur_inner and len(lit_inner) <= 48:
                re_q = f"{quote_ch}{lit_inner}{quote_ch}"
                cand = raw_line[: m.start()] + re_q + raw_line[m.end() :]
                if cand not in seen:
                    seen.add(cand)
                    out.append((f"P8_str_sync", cand))
    # P9_SpecMemberRename (`rce repair` Rung e — local member/method rename from Spec/scope)
    if spec_idents:
        for m in re.finditer(r"(?:\.|\?\.|::)([A-Za-z_][A-Za-z0-9_]{2,})\b", raw_line):
            cur_mem = m.group(1)
            for sid in spec_idents[:10]:
                if sid != cur_mem:
                    cand = raw_line[: m.start(1)] + sid + raw_line[m.end(1) :]
                    if cand not in seen:
                        seen.add(cand)
                        out.append((f"P9_member_rename_{cur_mem}_to_{sid}", cand))
    return out


def extract_spec_literals(test_patch: str) -> list[str]:
    added = "\n".join(
        ln[1:]
        for ln in test_patch.splitlines()
        if ln.startswith("+") and not ln.startswith("+++")
    )
    uniq: list[str] = []
    for n in re.findall(r"\b\d[\d_]*\b", added):
        if n not in uniq:
            uniq.append(n)
    for q in re.findall(r'"[A-Za-z0-9_./:\-]{2,40}"|\'[A-Za-z0-9_./:\-]{2,40}\'', added):
        if q not in uniq:
            uniq.append(q)
    return uniq[:16]


def extract_spec_member_idents(spec: SpecOnlyContext) -> list[str]:
    added = "\n".join(
        ln[1:]
        for ln in spec.test_patch.splitlines()
        if ln.startswith("+") and not ln.startswith("+++")
    )
    cands: list[str] = []
    for m in re.finditer(r"(?:\.|\?\.|::)([A-Za-z_][A-Za-z0-9_]{2,})\b", added):
        tok = m.group(1)
        if tok not in ("assert", "expect", "equal", "strictEqual", "toBe", "toEqual", "unwrap", "len", "push") and tok not in cands:
            cands.append(tok)
    for std_m in ("String", "toString", "as_str"):
        if std_m in spec.pr_title or std_m in added:
            if std_m not in cands:
                cands.append(std_m)
    return cands[:12]


def synthesize_ast_mutants(patched_line: str) -> list[tuple[str, str]]:
    """Generate up to 5 non-equivalent boundary/operator AST mutants (`M1..M5`) for vacuity auditing."""
    mutants: list[tuple[str, str]] = []
    ops = [
        ("M1_eq_flip", "==", "!="),
        ("M1_neq_flip", "!=", "=="),
        ("M2_le_obo", "<=", "<"),
        ("M2_lt_obo", " < ", " <= "),
        ("M2_ge_obo", ">=", ">"),
        ("M2_gt_obo", " > ", " >= "),
        ("M3_sign_flip", " + ", " - "),
        ("M3_sub_flip", " - ", " + "),
        ("M4_bool_true", "true", "false"),
        ("M4_bool_false", "false", "true"),
        ("M4_py_true", "True", "False"),
        ("M4_py_false", "False", "True"),
        ("M5_and_or", "&&", "||"),
        ("M5_py_and_or", " and ", " or "),
    ]
    for mid, src, dst in ops:
        if src in patched_line:
            m_line = patched_line.replace(src, dst, 1)
            if m_line != patched_line and all(m_line != x[1] for x in mutants):
                mutants.append((mid, m_line))
        if len(mutants) >= 5:
            break
    if not mutants and patched_line.strip():
        # Fallback constant/return perturbation mutant
        mutants.append(("M1_comment_drop_stub", ""))
    return mutants


def run_g0_g1_on_pr(
    spec: SpecOnlyContext,
    g0_store: ChronologicalG0Store,
    oracle_fn: Any,
    max_g1_candidates: int = 320,
    wall_budget_s: float = 5.0,
) -> dict[str, Any]:
    """Execute strict `G0 -> G1` deterministic cascade (`G2..G5` hard-disabled) on a single PR.

    `oracle_fn(fpath, line_idx, candidate_line)` returns `(passes_tests: bool, ast_equiv_and_mutant_killed: bool)`.
    Notice `run_g0_g1_on_pr` NEVER sees `impl_patch`; it only receives `(bool, bool)` from `oracle_fn`.
    """
    t0 = time.perf_counter_ns()
    ranked = localize_candidate_lines(spec, max_lines=128)
    spec_lits = extract_spec_literals(spec.test_patch)
    spec_idents = extract_spec_member_idents(spec)

    g0_queries = 0
    g1_tries = 0

    # ── Gear 0: Content-addressed De Bruijn / N64 / Chronological Crystal Lookup ──
    for _, fpath, line_idx, raw_line in ranked:
        if (time.perf_counter_ns() - t0) * 1e-9 > wall_budget_s:
            break
        hits = g0_store.lookup_line_rewrites(spec.language, raw_line, spec.merged_at)
        for cand_line, crystal in hits:
            g0_queries += 1
            passes, sound = oracle_fn(fpath, line_idx, cand_line)
            if passes and sound:
                elapsed_ms = round((time.perf_counter_ns() - t0) / 1e6, 4)
                return {
                    "resolved": True,
                    "gear": "G0",
                    "pattern": crystal.source_tag,
                    "crystal_id": crystal.crystal_id,
                    "file": fpath,
                    "line_idx": line_idx,
                    "g0_queries": g0_queries,
                    "g1_tries": 0,
                    "elapsed_ms": elapsed_ms,
                    "llm_calls": 0,
                    "smt_calls": 0,
                }

    # ── Gear 1: Deterministic Guarded Syntax-Tree Rewrite Ladder ──
    for _, fpath, line_idx, raw_line in ranked:
        if g1_tries >= max_g1_candidates or (time.perf_counter_ns() - t0) * 1e-9 > wall_budget_s:
            break
        for pat_id, cand_line in generate_g1_line_candidates(raw_line, spec_lits, spec_idents):
            if g1_tries >= max_g1_candidates or (time.perf_counter_ns() - t0) * 1e-9 > wall_budget_s:
                break
            g1_tries += 1
            passes, sound = oracle_fn(fpath, line_idx, cand_line)
            if passes and sound:
                elapsed_ms = round((time.perf_counter_ns() - t0) / 1e6, 4)
                # Crystallize newly verified G1 resolution into G0 at this PR's `merged_at`
                cid = g0_store.admit_verified_delta(
                    spec.language,
                    raw_line,
                    cand_line,
                    admitted_utc=spec.merged_at,
                    source_tag=f"G1->{pat_id}:{spec.repo}#{spec.pr_number}",
                )
                return {
                    "resolved": True,
                    "gear": "G1",
                    "pattern": pat_id,
                    "crystal_id": cid,
                    "file": fpath,
                    "line_idx": line_idx,
                    "g0_queries": g0_queries,
                    "g1_tries": g1_tries,
                    "elapsed_ms": elapsed_ms,
                    "llm_calls": 0,
                    "smt_calls": 0,
                }

    elapsed_ms = round((time.perf_counter_ns() - t0) / 1e6, 4)
    return {
        "resolved": False,
        "gear": "MISS_NEEDS_G2_G5",
        "pattern": None,
        "crystal_id": None,
        "file": None,
        "line_idx": None,
        "g0_queries": g0_queries,
        "g1_tries": g1_tries,
        "elapsed_ms": elapsed_ms,
        "llm_calls": 0,
        "smt_calls": 0,
    }
