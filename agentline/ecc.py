"""P-256 (secp256r1) in pure Python: no openssl command or extra packages needed on any OS.

Used for two things:
  - the computer's self-signed TLS certificate (the phone pins its SHA-256), where `openssl` isn't installed
    (Windows, minimal Linux);
  - ES256 JSON Web Tokens for Apple Push Notifications (incoming calls on iPhone), signed with your .p8 key.

Signatures use deterministic nonces (RFC 6979), so no randomness is needed to sign safely.
"""
import base64
import hashlib
import hmac
import json
import secrets
import time

P = 0xffffffff00000001000000000000000000000000ffffffffffffffffffffffff
A = P - 3
B = 0x5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b
N = 0xffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551
G = (0x6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296,
     0x4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5)


# ---------------------------------------------------------------- curve arithmetic (Jacobian coordinates)
def _double(pt):
    x, y, z = pt
    if not y:
        return (0, 1, 0)
    ysq = y * y % P
    s = 4 * x * ysq % P
    zz = z * z % P
    m = 3 * (x - zz) * (x + zz) % P            # a = -3
    nx = (m * m - 2 * s) % P
    ny = (m * (s - nx) - 8 * ysq * ysq) % P
    nz = 2 * y * z % P
    return (nx, ny, nz)


def _add(p1, p2):
    if not p1[2]:
        return p2
    if not p2[2]:
        return p1
    x1, y1, z1 = p1
    x2, y2, z2 = p2
    z1z1, z2z2 = z1 * z1 % P, z2 * z2 % P
    u1, u2 = x1 * z2z2 % P, x2 * z1z1 % P
    s1, s2 = y1 * z2 * z2z2 % P, y2 * z1 * z1z1 % P
    if u1 == u2:
        return _double(p1) if s1 == s2 else (0, 1, 0)
    h = (u2 - u1) % P
    r = (s2 - s1) % P
    hh = h * h % P
    hhh = h * hh % P
    v = u1 * hh % P
    nx = (r * r - hhh - 2 * v) % P
    ny = (r * (v - nx) - s1 * hhh) % P
    nz = h * z1 * z2 % P
    return (nx, ny, nz)


def _affine(pt):
    x, y, z = pt
    zi = pow(z, -1, P)
    return (x * zi * zi % P, y * zi * zi * zi % P)


def mul(k, point=G):
    acc, add = (0, 1, 0), (point[0], point[1], 1)
    while k:
        if k & 1:
            acc = _add(acc, add)
        add = _double(add)
        k >>= 1
    return _affine(acc)


def on_curve(pt):
    x, y = pt
    return (y * y - (x * x * x + A * x + B)) % P == 0


# ---------------------------------------------------------------- ECDSA (RFC 6979 nonces)
def _rfc6979_k(d, h):
    x = d.to_bytes(32, "big")
    h1 = (int.from_bytes(h, "big") % N).to_bytes(32, "big")
    v, k = b"\x01" * 32, b"\x00" * 32
    k = hmac.new(k, v + b"\x00" + x + h1, hashlib.sha256).digest()
    v = hmac.new(k, v, hashlib.sha256).digest()
    k = hmac.new(k, v + b"\x01" + x + h1, hashlib.sha256).digest()
    v = hmac.new(k, v, hashlib.sha256).digest()
    while True:
        v = hmac.new(k, v, hashlib.sha256).digest()
        cand = int.from_bytes(v, "big")
        if 1 <= cand < N:
            yield cand
        k = hmac.new(k, v + b"\x00", hashlib.sha256).digest()
        v = hmac.new(k, v, hashlib.sha256).digest()


def sign(d, message):
    """ECDSA-SHA256 signature of `message` with private key `d`: (r, s)."""
    h = hashlib.sha256(message).digest()
    z = int.from_bytes(h, "big")
    for k in _rfc6979_k(d, h):
        r = mul(k)[0] % N
        if not r:
            continue
        s = pow(k, -1, N) * (z + r * d) % N
        if s:
            return r, s


def verify(pub, message, sig):
    r, s = sig
    if not (1 <= r < N and 1 <= s < N):
        return False
    z = int.from_bytes(hashlib.sha256(message).digest(), "big")
    w = pow(s, -1, N)
    u1, u2 = mul(z * w % N), mul(r * w % N, pub)
    j = _add((u1[0], u1[1], 1), (u2[0], u2[1], 1))
    if not j[2]:
        return False
    return _affine(j)[0] % N == r


def new_key():
    d = secrets.randbelow(N - 1) + 1
    return d, mul(d)


# ---------------------------------------------------------------- DER
def _len(n):
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def _tlv(tag, body):
    return bytes([tag]) + _len(len(body)) + body


def _int(v):
    b = v.to_bytes(max(1, (v.bit_length() + 7) // 8), "big")
    return _tlv(0x02, (b"\x00" + b) if b[0] & 0x80 else b)


def _oid(dotted):
    parts = [int(x) for x in dotted.split(".")]
    out = bytes([40 * parts[0] + parts[1]])
    for p in parts[2:]:
        enc = [p & 0x7F]
        p >>= 7
        while p:
            enc.append(0x80 | (p & 0x7F))
            p >>= 7
        out += bytes(reversed(enc))
    return _tlv(0x06, out)


def _seq(*items):
    return _tlv(0x30, b"".join(items))


def _bits(b):
    return _tlv(0x03, b"\x00" + b)


EC_PUBLIC_KEY, PRIME256V1, ECDSA_SHA256, COMMON_NAME = ("1.2.840.10045.2.1", "1.2.840.10045.3.1.7",
                                                        "1.2.840.10045.4.3.2", "2.5.4.3")


def _point(pub):
    return b"\x04" + pub[0].to_bytes(32, "big") + pub[1].to_bytes(32, "big")


def sig_der(sig):
    return _seq(_int(sig[0]), _int(sig[1]))


def _pem(label, der):
    b = base64.b64encode(der).decode()
    return f"-----BEGIN {label}-----\n" + "\n".join(b[i:i + 64] for i in range(0, len(b), 64)) + \
        f"\n-----END {label}-----\n"


def self_signed(common_name="agentline", days=3650):
    """A new key and self-signed certificate: (cert_pem, key_pem)."""
    d, pub = new_key()
    name = _seq(_tlv(0x31, _seq(_oid(COMMON_NAME), _tlv(0x0C, common_name.encode()))))
    utc = lambda t: _tlv(0x17, time.strftime("%y%m%d%H%M%SZ", time.gmtime(t)).encode())
    now = time.time() - 3600
    alg = _seq(_oid(ECDSA_SHA256))
    tbs = _seq(
        _tlv(0xA0, _int(2)),                                   # v3
        _int(secrets.randbits(63) | 1),
        alg, name, _seq(utc(now), utc(now + days * 86400)), name,
        _seq(_seq(_oid(EC_PUBLIC_KEY), _oid(PRIME256V1)), _bits(_point(pub))))
    cert = _seq(tbs, alg, _bits(sig_der(sign(d, tbs))))
    key = _seq(_int(1), _tlv(0x04, d.to_bytes(32, "big")), _tlv(0xA0, _oid(PRIME256V1)),
               _tlv(0xA1, _bits(_point(pub))))
    return _pem("CERTIFICATE", cert), _pem("EC PRIVATE KEY", key)


# ---------------------------------------------------------------- reading keys
def _read(der, i=0):
    tag = der[i]
    n = der[i + 1]
    i += 2
    if n & 0x80:
        k = n & 0x7F
        n = int.from_bytes(der[i:i + k], "big")
        i += k
    return tag, der[i:i + n], i + n


def _children(der):
    out, i = [], 0
    while i < len(der):
        tag, body, i = _read(der, i)
        out.append((tag, body))
    return out


def private_key_from_pem(pem):
    """The private scalar from a PKCS#8 (Apple .p8, "BEGIN PRIVATE KEY") or SEC1 ("BEGIN EC PRIVATE KEY") PEM."""
    body = "".join(l for l in pem.strip().splitlines() if not l.startswith("-----"))
    der = base64.b64decode(body)
    _, seq, _ = _read(der)
    items = _children(seq)
    if len(items) >= 3 and items[1][0] == 0x30 and items[2][0] == 0x04:      # PKCS#8 wraps a SEC1 key
        _, seq, _ = _read(items[2][1])
        items = _children(seq)
    if items[1][0] != 0x04:
        raise ValueError("not an EC private key")
    return int.from_bytes(items[1][1], "big")


# ---------------------------------------------------------------- JWT
def _b64url(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def jwt_es256(d, header, claims):
    signing = (_b64url(json.dumps(header, separators=(",", ":")).encode()) + "." +
               _b64url(json.dumps(claims, separators=(",", ":")).encode())).encode()
    r, s = sign(d, signing)
    return signing.decode() + "." + _b64url(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
