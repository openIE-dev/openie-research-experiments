#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Independent Python 3 (stdlib-only + optional OpenSSL libcrypto cross-check) verifier
for Kit #10 (`kits/scholar-jouledb-price-per-distinction`).

Independently verifies:
  1. Full multi-chunk BLAKE3 digests of all deterministic fixtures in `fixtures/`.
  2. Cross-repo Golden Conformance Vector (`kid = "scholar-jouledb-conformance-v1"`,
     `SigningKey::from_bytes(&[7u8; 32])`, 579-byte `COSE_Sign1` Tag-18 envelope).
  3. Every minted E1 & E3 `RFC 9052` `COSE_Sign1` (`Tag 18`, `alg = -8` EdDSA) receipt:
     - Strict RFC 8949 §4.2.1 bytewise canonical CBOR map key ordering
     - Pure-Python RFC 8032 Ed25519 signature verification (+ OpenSSL libcrypto cross-check)
     - Independent `blake3_merkle_root(claim_ids) == claim_root` recomputation
     - Absolute `non_arbiter == True` invariant + negative tamper / arbiter-violation rejection
     - Strict energy orthogonality (`measured_j is None` and `measured_pj` omitted on RAPL host)
  4. Sanitization & provenance checks (`"Signed Provenance · Self-Checked"`, zero private IPs/paths).
"""

from __future__ import annotations

import ctypes
import ctypes.util
import getpass
import hashlib
import json
import re
import socket
import struct
import sys
from pathlib import Path
from typing import Any

PPD_RECEIPT_TAG = "scholar-jouledb-ppd/1"
PROVENANCE_LABEL = "Signed Provenance · Self-Checked"

# ── 1. Full Multi-Chunk Pure-Python BLAKE3 & Merkle Root ─────────────────────

_IV = [
    0x6A09E667, 0xBB67AE85, 0x3C6EF372, 0xA54FF53A,
    0x510E527F, 0x9B05688C, 0x1F83D9AB, 0x5BE0CD19,
]
_PERM = [2, 6, 3, 10, 7, 0, 4, 13, 1, 11, 12, 5, 9, 14, 15, 8]
_CHUNK_START, _CHUNK_END, _PARENT, _ROOT = 1, 2, 4, 8


def _rotr32(x: int, n: int) -> int:
    return ((x >> n) | ((x << (32 - n)) & 0xFFFFFFFF)) & 0xFFFFFFFF


def _g(s: list[int], a: int, b: int, c: int, d: int, mx: int, my: int) -> None:
    s[a] = (s[a] + s[b] + mx) & 0xFFFFFFFF
    s[d] = _rotr32(s[d] ^ s[a], 16)
    s[c] = (s[c] + s[d]) & 0xFFFFFFFF
    s[b] = _rotr32(s[b] ^ s[c], 12)
    s[a] = (s[a] + s[b] + my) & 0xFFFFFFFF
    s[d] = _rotr32(s[d] ^ s[a], 8)
    s[c] = (s[c] + s[d]) & 0xFFFFFFFF
    s[b] = _rotr32(s[b] ^ s[c], 7)


def _compress(cv: list[int], block_words: list[int], counter: int, block_len: int, flags: int) -> list[int]:
    s = list(cv) + _IV[:4] + [counter & 0xFFFFFFFF, (counter >> 32) & 0xFFFFFFFF, block_len, flags]
    m = list(block_words)
    for rnd in range(7):
        _g(s, 0, 4, 8, 12, m[0], m[1])
        _g(s, 1, 5, 9, 13, m[2], m[3])
        _g(s, 2, 6, 10, 14, m[4], m[5])
        _g(s, 3, 7, 11, 15, m[6], m[7])
        _g(s, 0, 5, 10, 15, m[8], m[9])
        _g(s, 1, 6, 11, 12, m[10], m[11])
        _g(s, 2, 7, 8, 13, m[12], m[13])
        _g(s, 3, 4, 9, 14, m[14], m[15])
        if rnd < 6:
            m = [m[p] for p in _PERM]
    return [s[i] ^ s[i + 8] for i in range(8)]


def _chunk_node(chunk_bytes: bytes, chunk_counter: int) -> tuple[list[int], list[int], int, int, int]:
    cv = list(_IV)
    blocks = max(1, (len(chunk_bytes) + 63) // 64)
    for b in range(blocks):
        blk = chunk_bytes[b * 64 : (b + 1) * 64]
        words = list(struct.unpack("<16I", blk.ljust(64, b"\x00")))
        fl = (_CHUNK_START if b == 0 else 0) | (_CHUNK_END if b == blocks - 1 else 0)
        if b == blocks - 1:
            return (cv, words, chunk_counter, len(blk), fl)
        cv = _compress(cv, words, chunk_counter, len(blk), fl)
    raise RuntimeError("unreachable")


def blake3_digest(data: bytes) -> bytes:
    if len(data) == 0:
        return struct.pack("<8I", *_compress(_IV, [0] * 16, 0, 0, _CHUNK_START | _CHUNK_END | _ROOT))
    chunks = [data[i : i + 1024] for i in range(0, len(data), 1024)]
    cv_stack: list[list[int]] = []
    for idx, ch in enumerate(chunks):
        node = _chunk_node(ch, idx)
        if len(chunks) == 1:
            return struct.pack("<8I", *_compress(node[0], node[1], node[2], node[3], node[4] | _ROOT))
        cv = _compress(*node)
        total_chunks = idx + 1
        while (total_chunks & 1) == 0 and idx < len(chunks) - 1:
            left = cv_stack.pop()
            cv = _compress(_IV, left + cv, 0, 64, _PARENT)
            total_chunks >>= 1
        cv_stack.append(cv)
    while len(cv_stack) > 2:
        right = cv_stack.pop()
        left = cv_stack.pop()
        cv_stack.append(_compress(_IV, left + right, 0, 64, _PARENT))
    right = cv_stack.pop()
    left = cv_stack.pop()
    return struct.pack("<8I", *_compress(_IV, left + right, 0, 64, _PARENT | _ROOT))


def blake3_merkle_root(ids: list[str]) -> bytes:
    if not ids:
        return b"\x00" * 32
    level = [blake3_digest(s.encode("utf-8")) for s in sorted(ids)]
    while len(level) > 1:
        nxt: list[bytes] = []
        for i in range(0, len(level), 2):
            left = level[i]
            right = level[i + 1] if i + 1 < len(level) else left
            nxt.append(blake3_digest(left + right))
        level = nxt
    return level[0]


# ── 2. Pure-Python RFC 8032 Ed25519 + Optional OpenSSL `libcrypto` ───────────

_P = (1 << 255) - 19
_L = (1 << 252) + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_I = pow(2, (_P - 1) // 4, _P)
_BY = 4 * pow(5, _P - 2, _P) % _P


def _xrec(y: int) -> int:
    xx = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P != 0:
        x = (x * _I) % _P
    return _P - x if x % 2 != 0 else x


_BX = _xrec(_BY)
_B_EXT = (_BX, _BY, 1, (_BX * _BY) % _P)
_ID_EXT = (0, 1, 1, 0)


def _ed_add(p: tuple[int, int, int, int], q: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    x1, y1, z1, t1 = p
    x2, y2, z2, t2 = q
    a = ((y1 - x1) * (y2 - x2)) % _P
    b = ((y1 + x1) * (y2 + x2)) % _P
    c = (2 * t1 * t2 * _D) % _P
    d = (2 * z1 * z2) % _P
    e, f, g, h = (b - a) % _P, (d - c) % _P, (d + c) % _P, (b + a) % _P
    return ((e * f) % _P, (g * h) % _P, (f * g) % _P, (e * h) % _P)


def _ed_double(p: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    x1, y1, z1, _ = p
    a, b, c = (x1 * x1) % _P, (y1 * y1) % _P, (2 * z1 * z1) % _P
    h = (a + b) % _P
    e = (h - (x1 + y1) * (x1 + y1)) % _P
    g = (a - b) % _P
    f = (c + g) % _P
    return ((e * f) % _P, (g * h) % _P, (f * g) % _P, (e * h) % _P)


def _scalarmult(p: tuple[int, int, int, int], k: int) -> tuple[int, int, int, int]:
    res, cur = _ID_EXT, p
    while k > 0:
        if k & 1:
            res = _ed_add(res, cur)
        cur = _ed_double(cur)
        k >>= 1
    return res


def _enc_pt(p: tuple[int, int, int, int]) -> bytes:
    x, y, z, _ = p
    zi = pow(z, _P - 2, _P)
    xp, yp = (x * zi) % _P, (y * zi) % _P
    return (yp | ((xp & 1) << 255)).to_bytes(32, "little")


def _dec_pt(b: bytes) -> tuple[int, int, int, int]:
    v = int.from_bytes(b, "little")
    y, sign = v & ((1 << 255) - 1), (v >> 255) & 1
    if y >= _P:
        raise ValueError("y out of range")
    xx = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P != 0:
        x = (x * _I) % _P
    if (x * x - xx) % _P != 0:
        raise ValueError("point not on curve")
    if x == 0 and sign == 1:
        raise ValueError("invalid x=0 sign")
    if (x & 1) != sign:
        x = _P - x
    return (x, y, 1, (x * y) % _P)


def ed25519_pubkey_pure(seed32: bytes) -> bytes:
    h = hashlib.sha512(seed32).digest()
    a = (int.from_bytes(h[:32], "little") & ((1 << 254) - 8)) | (1 << 254)
    return _enc_pt(_scalarmult(_B_EXT, a))


def ed25519_verify_pure(pubkey32: bytes, msg: bytes, sig64: bytes) -> bool:
    if len(pubkey32) != 32 or len(sig64) != 64:
        return False
    try:
        a_pt, r_pt = _dec_pt(pubkey32), _dec_pt(sig64[:32])
        s = int.from_bytes(sig64[32:], "little")
        if s >= _L:
            return False
        k = int.from_bytes(hashlib.sha512(sig64[:32] + pubkey32 + msg).digest(), "little") % _L
        return _enc_pt(_scalarmult(_B_EXT, s)) == _enc_pt(_ed_add(r_pt, _scalarmult(a_pt, k)))
    except Exception:
        return False


def ed25519_verify_openssl_optional(pubkey32: bytes, msg: bytes, sig64: bytes) -> bool | None:
    lib_name = ctypes.util.find_library("crypto")
    if not lib_name:
        return None
    try:
        lib = ctypes.CDLL(lib_name)
        lib.EVP_PKEY_new_raw_public_key.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t]
        lib.EVP_PKEY_new_raw_public_key.restype = ctypes.c_void_p
        lib.EVP_PKEY_free.argtypes = [ctypes.c_void_p]
        lib.EVP_MD_CTX_new.restype = ctypes.c_void_p
        lib.EVP_MD_CTX_free.argtypes = [ctypes.c_void_p]
        lib.EVP_DigestVerifyInit.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p
        ]
        lib.EVP_DigestVerifyInit.restype = ctypes.c_int
        lib.EVP_DigestVerify.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t
        ]
        lib.EVP_DigestVerify.restype = ctypes.c_int
        pub = lib.EVP_PKEY_new_raw_public_key(1087, None, pubkey32, 32)
        if not pub:
            return None
        ctx = lib.EVP_MD_CTX_new()
        try:
            if lib.EVP_DigestVerifyInit(ctx, None, None, None, pub) != 1:
                return False
            return bool(lib.EVP_DigestVerify(ctx, sig64, 64, msg, len(msg)) == 1)
        finally:
            lib.EVP_MD_CTX_free(ctx)
            lib.EVP_PKEY_free(pub)
    except Exception:
        return None


# ── 3. Strict RFC 8949 §4.2.1 Deterministic CBOR & RFC 9052 `COSE_Sign1` ─────

def _cbor_uint(major: int, val: int) -> bytes:
    prefix = major << 5
    if val < 24:
        return bytes([prefix | val])
    if val < 0x100:
        return struct.pack(">BB", prefix | 24, val)
    if val < 0x10000:
        return struct.pack(">BH", prefix | 25, val)
    if val < 0x100000000:
        return struct.pack(">BI", prefix | 26, val)
    return struct.pack(">BQ", prefix | 27, val)


def cbor_encode(obj: Any) -> bytes:
    if isinstance(obj, bool):
        return b"\xf5" if obj else b"\xf4"
    if obj is None:
        return b"\xf6"
    if isinstance(obj, int):
        return _cbor_uint(0, obj) if obj >= 0 else _cbor_uint(1, -1 - obj)
    if isinstance(obj, bytes):
        return _cbor_uint(2, len(obj)) + obj
    if isinstance(obj, str):
        raw = obj.encode("utf-8")
        return _cbor_uint(3, len(raw)) + raw
    if isinstance(obj, (list, tuple)):
        return _cbor_uint(4, len(obj)) + b"".join(cbor_encode(x) for x in obj)
    if isinstance(obj, dict):
        pairs = [(cbor_encode(k), cbor_encode(v)) for k, v in obj.items()]
        pairs.sort(key=lambda kv: kv[0])
        return _cbor_uint(5, len(pairs)) + b"".join(k + v for k, v in pairs)
    raise TypeError(f"Unsupported CBOR type: {type(obj)}")


def _cbor_read_len(buf: memoryview, pos: int, ai: int) -> tuple[int, int]:
    if ai < 24:
        return (ai, pos)
    if ai == 24:
        return (buf[pos], pos + 1)
    if ai == 25:
        return (struct.unpack_from(">H", buf, pos)[0], pos + 2)
    if ai == 26:
        return (struct.unpack_from(">I", buf, pos)[0], pos + 4)
    if ai == 27:
        return (struct.unpack_from(">Q", buf, pos)[0], pos + 8)
    raise ValueError(f"Unsupported CBOR additional info {ai}")


def cbor_decode_strict(buf: memoryview, pos: int = 0) -> tuple[Any, int]:
    ib = buf[pos]
    pos += 1
    major = ib >> 5
    ai = ib & 0x1F
    if major == 0:
        val, pos = _cbor_read_len(buf, pos, ai)
        return (val, pos)
    if major == 1:
        val, pos = _cbor_read_len(buf, pos, ai)
        return (-1 - val, pos)
    if major == 2:
        ln, pos = _cbor_read_len(buf, pos, ai)
        return (bytes(buf[pos : pos + ln]), pos + ln)
    if major == 3:
        ln, pos = _cbor_read_len(buf, pos, ai)
        return (bytes(buf[pos : pos + ln]).decode("utf-8"), pos + ln)
    if major == 4:
        ln, pos = _cbor_read_len(buf, pos, ai)
        items = []
        for _ in range(ln):
            it, pos = cbor_decode_strict(buf, pos)
            items.append(it)
        return (items, pos)
    if major == 5:
        ln, pos = _cbor_read_len(buf, pos, ai)
        mp: dict[Any, Any] = {}
        prev_key_wire: bytes | None = None
        for _ in range(ln):
            k_start = pos
            k, pos = cbor_decode_strict(buf, pos)
            k_wire = bytes(buf[k_start:pos])
            if prev_key_wire is not None and prev_key_wire >= k_wire:
                raise ValueError(f"Non-canonical CBOR map key order: {prev_key_wire!r} >= {k_wire!r}")
            prev_key_wire = k_wire
            v, pos = cbor_decode_strict(buf, pos)
            mp[k] = v
        return (mp, pos)
    if major == 6:
        tag, pos = _cbor_read_len(buf, pos, ai)
        inner, pos = cbor_decode_strict(buf, pos)
        return ((tag, inner), pos)
    if major == 7:
        if ai == 20:
            return (False, pos)
        if ai == 21:
            return (True, pos)
        if ai == 22:
            return (None, pos)
    raise ValueError(f"Unsupported CBOR major={major} ai={ai}")


def verify_cose_ppd_receipt(cose_bytes: bytes, vk_bytes: bytes, expected_kid: str) -> dict[str, Any]:
    tagged, end_pos = cbor_decode_strict(memoryview(cose_bytes), 0)
    if end_pos != len(cose_bytes):
        raise ValueError("Trailing bytes after COSE_Sign1")
    if not isinstance(tagged, tuple) or tagged[0] != 18:
        raise ValueError(f"Expected CBOR Tag 18, got {tagged!r}")
    arr = tagged[1]
    if not isinstance(arr, list) or len(arr) != 4:
        raise ValueError("COSE_Sign1 inner must be 4-element array")
    protected_bstr, unprot_map, payload_bstr, sig64 = arr
    if not isinstance(protected_bstr, bytes) or not isinstance(payload_bstr, bytes) or not isinstance(sig64, bytes):
        raise ValueError("Invalid bstr types in COSE_Sign1")
    if unprot_map != {}:
        raise ValueError("Expected empty unprotected header map")

    prot, p_end = cbor_decode_strict(memoryview(protected_bstr), 0)
    if p_end != len(protected_bstr) or prot.get(1) != -8 or prot.get(4) != expected_kid:
        raise ValueError(f"Unexpected COSE protected header: {prot!r}")

    sig_structure = cbor_encode(["Signature1", protected_bstr, b"", payload_bstr])
    if not ed25519_verify_pure(vk_bytes, sig_structure, sig64):
        raise ValueError("Pure-Python RFC 8032 Ed25519 signature verification failed")
    ossl_ok = ed25519_verify_openssl_optional(vk_bytes, sig_structure, sig64)
    if ossl_ok is False:
        raise ValueError("OpenSSL libcrypto Ed25519 cross-verification failed")

    core, c_end = cbor_decode_strict(memoryview(payload_bstr), 0)
    if c_end != len(payload_bstr) or not isinstance(core, dict):
        raise ValueError("Invalid signed_core CBOR payload")
    if core.get("jc_receipt") != PPD_RECEIPT_TAG:
        raise ValueError(f"Invalid jc_receipt tag: {core.get('jc_receipt')!r}")
    if core.get("non_arbiter") is not True:
        raise ValueError("ArbiterViolation: non_arbiter must be True")
    if cbor_encode(core) != payload_bstr:
        raise ValueError("Round-trip canonical CBOR re-encoding mismatch")
    return core


def assert_sanitized(text: str, label: str) -> None:
    patterns = [
        (r"\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b", "RFC6598 CGNAT IP"),
        (r"\b10(?:\.\d{1,3}){3}\b", "RFC1918 class-A private IP"),
        (r"\b192\.168(?:\.\d{1,3}){2}\b", "RFC1918 class-C private IP"),
        (r"/(?:Users|home)/[A-Za-z0-9._-]+", "local user home path"),
    ]
    host = socket.gethostname().strip()
    if host and host.lower() not in ("localhost", "buildkitsandbox") and len(host) >= 4:
        patterns.append((re.escape(host), "local machine hostname"))
    try:
        user = getpass.getuser().strip()
        if user and user.lower() not in ("root", "nobody", "replicator", "ubuntu", "runner") and len(user) >= 4:
            patterns.append((re.escape(user), "local OS username"))
    except Exception:
        pass
    for pat, desc in patterns:
        m = re.search(pat, text, flags=re.IGNORECASE)
        if m:
            raise RuntimeError(f"Sanitization check failed in {label} ({desc}): {m.group(0)!r}")


def main() -> int:
    kit_dir = Path(__file__).resolve().parent
    results_path = kit_dir / "results" / "ppd_benchmark_results.json"
    fixtures_dir = kit_dir / "fixtures"

    raw_json = results_path.read_text(encoding="utf-8")
    assert_sanitized(raw_json, "results/ppd_benchmark_results.json")
    doc = json.loads(raw_json)

    assert doc["provenance_tier"] == PROVENANCE_LABEL, f"Unexpected provenance_tier: {doc['provenance_tier']}"
    assert doc["self_attested_not_third_party_verified"] is True
    assert doc["host_telemetry"]["board_metered"] is False
    assert doc["host_telemetry"]["measured_j"] is None

    # 1. Verify all fixture BLAKE3 digests independently
    fx_expected = doc["fixtures_blake3"]
    fixture_map = {
        "live_scholar_claims_snapshot_json": "live_scholar_claims_snapshot.json",
        "openie_radio_tv_seam_json": "openie_radio_tv_seam.json",
        "bilibili_wild_danmaku_xml": "bilibili_wild_danmaku.xml",
        "bilibili_pbp_curve_json": "bilibili_pbp_curve.json",
    }
    for key, fname in fixture_map.items():
        fpath = fixtures_dir / fname
        fbytes = fpath.read_bytes()
        assert_sanitized(fbytes.decode("utf-8"), f"fixtures/{fname}")
        actual_b3 = blake3_digest(fbytes).hex()
        if actual_b3 != fx_expected[key]:
            raise AssertionError(f"Fixture BLAKE3 mismatch for {fname}: {actual_b3} != {fx_expected[key]}")

    # 2. Verify Golden Conformance Vector independently from scratch
    g = doc["golden_conformance_vector_v1"]
    seed7 = bytes([7] * 32)
    vk7 = ed25519_pubkey_pure(seed7)
    assert vk7.hex() == g["verifying_key_hex"] == "ea4a6c63e29c520abef5507b132ec5f9954776aebebe7b92421eea691446d22c"
    golden_cose = bytes.fromhex(g["cose_sign1_hex"])
    assert len(golden_cose) == 579
    assert g["cose_sign1_hex"] == "d2845824a2012704781e7363686f6c61722d6a6f756c6564622d636f6e666f726d616e63652d7631a05901d5b1657175657279782b6c6b393920616d6269656e74207375706572636f6e64756374697669747920666c75782070696e6e696e67666573745f706a1902d06673656e736f72726c696e75782d7261706c2d7061636b6167656774785f74696d6574323032362d31312d33305431323a30303a30305a68626173696e5f69647839617474726163746f723a436f6d7065746974697665436f6d70617269736f6e23303a626c616b65333a3961346632633831653762303364313669756e6d657465726564f46a636c61696d5f726f6f74582094765ab1447b127b9460d68879b4307e07b9c84cbbe4adbcf5ef57fe073c693d6a6a635f72656365697074757363686f6c61722d6a6f756c6564622d7070642f316b6c65646765725f726f6f745820bd14fca2bb230e891433f89b430d4cd830e065cb2b0bb06f58a2340cac05c04e6b6e6f6e5f61726269746572f56b7265706f727465645f706a1a10b076006e636f6465626f6f6b5f62797465731901806e686f6c6f6772616d5f6279746573190a006f7265747261637465645f636f756e74017163616e646964617465735f70726f62656405747374617465735f64697374696e677569736865640277636f6e74726164696374696f6e735f7375726661636564015840d321c57b6ff2d7bee9cc559b333292f487b12a20b271943d153e0d6bc2bbac1e0776de89a0ca34958afc1d17caf1796c61f0a919abe108471d994eef725e4302"
    assert doc["jouledb_reference"]["commit_short"] == "1790ec04"
    assert blake3_digest(golden_cose).hex() == "b362d29ac9b0a57f88f3b6e8dd49304e8d46feb6e0dc662a898ea12a2851f5c3"

    golden_core = verify_cose_ppd_receipt(golden_cose, vk7, "scholar-jouledb-conformance-v1")
    assert golden_core["claim_root"] == blake3_merkle_root(["claim:pro:1", "claim:con:2"])
    assert golden_core["ledger_root"] == blake3_digest(b"jouledb-ledger-batch-v028-conformance-0001")
    assert "measured_pj" not in golden_core, "Golden conformance vector must omit measured_pj (None)"
    assert list(golden_core.keys()) == [
        "query",
        "est_pj",
        "sensor",
        "tx_time",
        "basin_id",
        "unmetered",
        "claim_root",
        "jc_receipt",
        "ledger_root",
        "non_arbiter",
        "reported_pj",
        "codebook_bytes",
        "hologram_bytes",
        "retracted_count",
        "candidates_probed",
        "states_distinguished",
        "contradictions_surfaced",
    ]

    # Negative tamper test on golden COSE_Sign1
    tampered = bytearray(golden_cose)
    tampered[-10] ^= 0x01
    try:
        verify_cose_ppd_receipt(bytes(tampered), vk7, "scholar-jouledb-conformance-v1")
        raise AssertionError("Tampered COSE_Sign1 signature must fail verification")
    except ValueError:
        pass

    # 3. Verify every minted E1 & E3 COSE_Sign1 receipt
    receipts = doc["cose_sign1_receipts"]
    assert len(receipts) >= 4
    for entry in receipts:
        vk = bytes.fromhex(entry["verifying_key_hex"])
        wire = bytes.fromhex(entry["cose_sign1_hex"])
        core = verify_cose_ppd_receipt(wire, vk, entry["kid"])
        expected_claim_root = blake3_merkle_root(entry["claim_ids"])
        if core["claim_root"] != expected_claim_root:
            raise AssertionError(f"claim_root Merkle mismatch in {entry['receipt_label']}")
        if "measured_pj" in core:
            raise AssertionError(f"measured_pj must not be populated on unmetered RAPL host ({entry['receipt_label']})")
        assert blake3_digest(cbor_encode(core)).hex() == entry["signed_core_blake3"]

    # 4. Verify E1, E2, E3 experimental invariants
    e1 = doc["experiment_e1_price_per_distinction"]
    assert e1["non_arbiter"] is True
    assert e1["suppressed_opposing_claims"] == 0
    assert e1["contradictions_surfaced"] >= 2
    assert e1["retracted_count"] >= 1

    e2 = doc["experiment_e2_five_axis_separability"]
    assert e2["total_atoms"] == 2048
    assert e2["subbasin_count"] == 32
    assert e2["memory_breakdown_bytes"]["hologram_bytes"] == 40960
    assert e2["contradiction_survival"]["survival_rate_pct"] == 100.0
    for ax_row in e2["single_axis_unbinding_snr"]:
        assert ax_row["separation_z_sigma"] > 30.0, f"Low single-axis SNR: {ax_row}"

    e3 = doc["experiment_e3_gravity_well_seam_mapping"]
    assert e3["podcast_2_0_episodes_ingested"] == 19
    assert e3["openie_tv_studies_ingested"] == 31
    assert e3["openie_tv_films_represented"] == 155
    seams = e3["unified_cross_seam_query"]["seams_simultaneously_resolved"]
    assert "openie_radio_rss_vtt" in seams
    assert "openie_tv_wai1_seam" in seams
    assert "bilibili_danmaku_pbp_seam" in seams

    ossl_avail = ed25519_verify_openssl_optional(vk7, b"test", b"\x00" * 64) is not None
    print(
        f"[PASS] verify_receipts.py: 4/4 fixture BLAKE3 digests, golden 579B COSE_Sign1 vector, "
        f"and {len(receipts)}/{len(receipts)} E1/E3 COSE_Sign1 receipts cross-verified "
        f"(Pure-Python RFC 8032 + OpenSSL libcrypto={ossl_avail})."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
