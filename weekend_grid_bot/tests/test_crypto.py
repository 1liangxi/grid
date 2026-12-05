"""Crypto primitives tests (keccak256 vectors, address derivation, ECDSA)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from weekend_grid_bot import crypto  # noqa: E402


def test_keccak_vectors():
    assert crypto.keccak256(b"").hex() == "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470"
    assert crypto.keccak256(b"abc").hex() == "4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45"


def test_address_derivation():
    # well-known address for private key = 1
    addr = crypto.private_key_to_address(1)
    assert addr == "0x7e5f4552091a69125d5dfcb7b8c2659029395bdf"


def test_signature_deterministic_and_recoverable():
    key = 12345  # test-only scalar; not a real private key
    digest = crypto.keccak256(b"payload-test")
    sig1 = crypto.sign_secp256k1_digest(key, digest)
    sig2 = crypto.sign_secp256k1_digest(key, digest)
    assert sig1 == sig2  # RFC6979 deterministic
    assert len(sig1) == 65
    r = int.from_bytes(sig1[:32], "big")
    s = int.from_bytes(sig1[32:64], "big")
    rec_id = sig1[64]
    recovered = _recover_public_key(digest, r, s, rec_id)
    addr = "0x" + crypto.keccak256(recovered)[-20:].hex()
    assert addr == crypto.private_key_to_address(key)


def _recover_public_key(digest: bytes, r: int, s: int, rec_id: int) -> bytes:
    # x = r (+ n if recid & 2); y from curve; point R = (x, y)
    p = crypto.SECP_P
    n = crypto.SECP_N
    x = r + (n if rec_id & 2 else 0)
    y2 = (pow(x, 3, p) + 7) % p
    y = pow(y2, (p + 1) // 4, p)
    if (y & 1) != (rec_id & 1):
        y = p - y
    r_point = (x, y)
    z = int.from_bytes(digest, "big")
    inv_r = pow(r, -1, n)
    u1 = (-z * inv_r) % n
    u2 = (s * inv_r) % n
    q = crypto._point_add(crypto._point_mul(u1, crypto.SECP_G), crypto._point_mul(u2, r_point))
    assert q is not None
    return q[0].to_bytes(32, "big") + q[1].to_bytes(32, "big")


def test_eip712_digest_stable():
    # digest must be deterministic for same inputs
    payload_hash = crypto.keccak256(b'{"type":"newOrder","params":{}}')
    d1 = crypto.eip712_exchange_action_digest(286623, payload_hash, 1780000000000)
    d2 = crypto.eip712_exchange_action_digest(286623, payload_hash, 1780000000000)
    assert d1 == d2 and len(d1) == 32


if __name__ == "__main__":
    test_keccak_vectors()
    test_address_derivation()
    test_signature_deterministic_and_recoverable()
    test_eip712_digest_stable()
    print("test_crypto OK")
