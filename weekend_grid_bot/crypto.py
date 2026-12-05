"""EIP-712 signing primitives for SoDEX (chainId 286623).

Ported from the user's production codebase `<PRIVATE_PROJECT>/btc_bot.py`
(zero-dependency pure-Python keccak256 / secp256k1 / ECDSA).
"""

from __future__ import annotations

import hashlib
import hmac
import json

MASK_64 = (1 << 64) - 1

KECCAK_ROUNDS = [
    0x0000000000000001,
    0x0000000000008082,
    0x800000000000808A,
    0x8000000080008000,
    0x000000000000808B,
    0x0000000080000001,
    0x8000000080008081,
    0x8000000000008009,
    0x000000000000008A,
    0x0000000000000088,
    0x0000000080008009,
    0x000000008000000A,
    0x000000008000808B,
    0x800000000000008B,
    0x8000000000008089,
    0x8000000000008003,
    0x8000000000008002,
    0x8000000000000080,
    0x000000000000800A,
    0x800000008000000A,
    0x8000000080008081,
    0x8000000000008080,
    0x0000000080000001,
    0x8000000080008008,
]

KECCAK_ROTATION = [
    [0, 36, 3, 41, 18],
    [1, 44, 10, 45, 2],
    [62, 6, 43, 15, 61],
    [28, 55, 25, 21, 56],
    [27, 20, 39, 8, 14],
]

SECP_P = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
SECP_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
SECP_GX = 55066263022277343669578718895168534326250603453777594175500187360389116729240
SECP_GY = 32670510020758816978083085130507043184471273380659243275938904335757337482424
SECP_G = (SECP_GX, SECP_GY)


def compact_json(data) -> str:
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False)


def _rotl64(value: int, shift: int) -> int:
    shift %= 64
    return ((value << shift) | (value >> (64 - shift))) & MASK_64


def _keccak_f(state: list[int]) -> None:
    for rc in KECCAK_ROUNDS:
        c = [state[x] ^ state[x + 5] ^ state[x + 10] ^ state[x + 15] ^ state[x + 20] for x in range(5)]
        d = [c[(x - 1) % 5] ^ _rotl64(c[(x + 1) % 5], 1) for x in range(5)]
        for x in range(5):
            for y in range(5):
                state[x + 5 * y] ^= d[x]
        b = [0] * 25
        for x in range(5):
            for y in range(5):
                b[y + 5 * ((2 * x + 3 * y) % 5)] = _rotl64(state[x + 5 * y], KECCAK_ROTATION[x][y])
        for x in range(5):
            for y in range(5):
                state[x + 5 * y] = b[x + 5 * y] ^ ((~b[((x + 1) % 5) + 5 * y]) & b[((x + 2) % 5) + 5 * y])
        state[0] ^= rc


def keccak256(data: bytes) -> bytes:
    rate = 136
    state = [0] * 25
    padded = bytearray(data)
    padded.append(0x01)
    while len(padded) % rate != rate - 1:
        padded.append(0)
    padded.append(0x80)
    for offset in range(0, len(padded), rate):
        block = padded[offset : offset + rate]
        for i in range(rate // 8):
            state[i] ^= int.from_bytes(block[i * 8 : i * 8 + 8], "little")
        _keccak_f(state)
    output = bytearray()
    while len(output) < 32:
        for i in range(rate // 8):
            output.extend(state[i].to_bytes(8, "little"))
            if len(output) >= 32:
                break
        if len(output) < 32:
            _keccak_f(state)
    return bytes(output[:32])


def _inverse_mod(value: int, modulus: int) -> int:
    return pow(value, -1, modulus)


def _point_add(p1, p2):
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1 = p1
    x2, y2 = p2
    if x1 == x2 and (y1 + y2) % SECP_P == 0:
        return None
    if p1 == p2:
        slope = (3 * x1 * x1) * _inverse_mod(2 * y1 % SECP_P, SECP_P)
    else:
        slope = (y2 - y1) * _inverse_mod((x2 - x1) % SECP_P, SECP_P)
    slope %= SECP_P
    x3 = (slope * slope - x1 - x2) % SECP_P
    y3 = (slope * (x1 - x3) - y1) % SECP_P
    return x3, y3


def _point_mul(scalar: int, point):
    result = None
    addend = point
    while scalar:
        if scalar & 1:
            result = _point_add(result, addend)
        addend = _point_add(addend, addend)
        scalar >>= 1
    return result


def _rfc6979_k(private_key_int: int, digest: bytes) -> int:
    x = private_key_int.to_bytes(32, "big")
    v = b"\x01" * 32
    k = b"\x00" * 32
    k = hmac.new(k, v + b"\x00" + x + digest, hashlib.sha256).digest()
    v = hmac.new(k, v, hashlib.sha256).digest()
    k = hmac.new(k, v + b"\x01" + x + digest, hashlib.sha256).digest()
    v = hmac.new(k, v, hashlib.sha256).digest()
    while True:
        v = hmac.new(k, v, hashlib.sha256).digest()
        candidate = int.from_bytes(v, "big")
        if 1 <= candidate < SECP_N:
            return candidate
        k = hmac.new(k, v + b"\x00", hashlib.sha256).digest()
        v = hmac.new(k, v, hashlib.sha256).digest()


def clean_private_key(private_key: str) -> int:
    key = private_key.strip()
    if key.startswith("0x"):
        key = key[2:]
    value = int(key, 16)
    if not 1 <= value < SECP_N:
        raise ValueError("私钥不在 secp256k1 有效范围内")
    return value


def private_key_to_address(private_key_int: int) -> str:
    public_key = _point_mul(private_key_int, SECP_G)
    if public_key is None:
        raise ValueError("无法从私钥生成公钥")
    x, y = public_key
    public_bytes = x.to_bytes(32, "big") + y.to_bytes(32, "big")
    address = keccak256(public_bytes)[-20:]
    return "0x" + address.hex()


def sign_secp256k1_digest(private_key_int: int, digest: bytes) -> bytes:
    z = int.from_bytes(digest, "big")
    while True:
        k = _rfc6979_k(private_key_int, digest)
        point = _point_mul(k, SECP_G)
        if point is None:
            continue
        r = point[0] % SECP_N
        if r == 0:
            continue
        s = (_inverse_mod(k, SECP_N) * (z + r * private_key_int)) % SECP_N
        if s == 0:
            continue
        rec_id = point[1] & 1
        if point[0] >= SECP_N:
            rec_id |= 2
        if s > SECP_N // 2:
            s = SECP_N - s
            rec_id ^= 1
        return r.to_bytes(32, "big") + s.to_bytes(32, "big") + bytes([rec_id])


def _uint256(value: int) -> bytes:
    return value.to_bytes(32, "big")


def _address_bytes(address: str) -> bytes:
    clean = address[2:] if address.startswith("0x") else address
    return bytes.fromhex(clean).rjust(32, b"\x00")


def eip712_exchange_action_digest(chain_id: int, payload_hash: bytes, nonce: int) -> bytes:
    domain_type = b"EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)"
    action_type = b"ExchangeAction(bytes32 payloadHash,uint64 nonce)"
    domain_separator = keccak256(
        keccak256(domain_type)
        + keccak256(b"futures")
        + keccak256(b"1")
        + _uint256(chain_id)
        + _address_bytes("0x0000000000000000000000000000000000000000")
    )
    struct_hash = keccak256(keccak256(action_type) + payload_hash + _uint256(nonce))
    return keccak256(b"\x19\x01" + domain_separator + struct_hash)


def normalize_address(value: str) -> str:
    clean = value.strip()
    if clean and not clean.startswith("0x"):
        clean = "0x" + clean
    return clean.lower()
