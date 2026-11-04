"""Gera arquivos e transferências no formato do monitor, para testes."""

from __future__ import annotations

import math
import socket
import struct

from vetmonitor.pdts_format import (
    FOOTER_SIZE,
    HEADER_SIZE_V1,
    MULTI_BLOCK_SIZE,
    MULTI_HEADER_SIZE,
    PARAMS,
    WAVES,
)


def _utf16(text: str, size: int) -> bytes:
    raw = text.encode("utf-16-le")[: size - 2]
    return raw + b"\x00" * (size - len(raw))


def patient_header(name="Rex", sex=0, weight=12, doctor="Dra. Ana") -> bytes:
    buf = bytearray(HEADER_SIZE_V1)
    struct.pack_into("<H", buf, 0x0C, 3)
    buf[0x0E:0x4E] = _utf16(name, 0x40)
    struct.pack_into("<H", buf, 0x4E, sex)
    buf[0x50:0x90] = _utf16("12345", 0x40)
    struct.pack_into("<3H", buf, 0x90, 2020, 5, 17)
    struct.pack_into("<H", buf, 0x96, 50)
    struct.pack_into("<H", buf, 0x98, weight)
    buf[0x9A:0xDA] = _utf16(doctor, 0x40)
    struct.pack_into("<H", buf, 0xDA, 1)
    struct.pack_into("<3H", buf, 0xDC, 2026, 10, 29)
    struct.pack_into("<H", buf, 0xE2, 0)
    buf[0xE4:0x124] = _utf16("Centro cirúrgico", 0x40)
    return bytes(buf)


PARAM_MASK = 0x1 | 0x4 | 0x8 | 0x10 | 0x20 | 0x80 | 0x100 | 0x400000
WAVE_MASK = 0x2 | 0x4 | 0x10 | 0x80 | 0x100


def hr_at(t):
    return 80 + (t % 20)


def synthetic_ecg(hr=200.0, seconds=70, fs=250, units_per_mv=32, seed=1):
    """Sinais D1 e D2 (bytes, base 128) com P-QRS-T e variação da FC."""
    import random

    rnd = random.Random(seed)
    n = seconds * fs
    d2 = [0.0] * n
    t, beats = 0.3, []
    while t < seconds:
        beats.append(t)
        t += 60.0 / (hr + 25 * math.sin(t / 6) + rnd.uniform(-8, 8))
    def g(x, mu, sd, a):
        return a * math.exp(-((x - mu) ** 2) / (2 * sd * sd))
    for b in beats:
        for i in range(max(0, int((b - 0.12) * fs)), min(n, int((b + 0.2) * fs))):
            x = i / fs - b
            d2[i] += g(x, -0.05, 0.010, 0.18) + g(x, -0.012, 0.004, -0.05) + g(x, 0, 0.0065, 0.9) \
                + g(x, 0.014, 0.005, -0.12) + g(x, 0.1, 0.022, 0.15)
    d1 = [v * 0.45 + 0.03 * math.sin(2 * math.pi * 0.3 * i / fs) for i, v in enumerate(d2)]
    to_b = lambda xs: bytes(max(0, min(255, int(round(128 + v * units_per_mv)))) for v in xs)
    return to_b(d1), to_b(d2), beats


def build_segment(end_time: int, count: int, wave_mask=WAVE_MASK, param_mask=PARAM_MASK,
                  nibp_at=None, forward=False, multi=0, ecg=None) -> bytes:
    """Bloco de registros + rodapé. Por padrão grava em ordem inversa (como o original lê).

    ecg: dict {"ECG1": bytes, ...} com count*250 amostras para substituir a onda de teste.
    """
    present = list(PARAMS)  # posições fixas
    records = []
    nibp_at = nibp_at or {}
    for k in range(count):
        t = end_time - (count - 1 - k)  # tempo cronológico k
        rec = bytearray()
        if wave_mask & 0x2:
            vals = []
            for p in present[:26]:
                if p.key == "HR":
                    vals.append(hr_at(t))
                elif p.key == "SpO2":
                    vals.append(97)
                elif p.key == "Temp1":
                    vals.append(385)
                elif p.key == "ST1":
                    vals.append(-12)
                elif p.key == "ST2":
                    vals.append(p.invalid)
                elif p.key == "PR":
                    vals.append(hr_at(t))
                elif p.key == "RR":
                    vals.append(18)
                else:
                    vals.append(p.invalid)
            vals += [-100] * (26 - len(vals))
            rec += struct.pack("<i26h", 7 if t == end_time - 5 else 0, *vals)
        if wave_mask & 0x4:
            nib = [0] * 18
            for mt, (s, d, m) in nibp_at.items():
                if t >= mt:
                    nib = [0, mt, s, d, m] + [0] * 13
            rec += struct.pack("<18i", *nib)
        if wave_mask & 0x8:
            rec += b"\x00" * (MULTI_HEADER_SIZE + multi * MULTI_BLOCK_SIZE)
        for w in WAVES:
            if ecg and w.key in ecg and wave_mask & w.mask_bit:
                rec += ecg[w.key][k * w.rate : (k + 1) * w.rate]
                continue
            if wave_mask & w.mask_bit:
                size = w.rate or 10
                rec += bytes(int(128 + 100 * math.sin(2 * math.pi * (t * size + i) / size)) & 0xFF for i in range(size))
        records.append(bytes(rec))
    if not forward:
        records.reverse()
    data = b"".join(records)
    footer = struct.pack("<iIIIIIq", 1, len(data), count, wave_mask, param_mask, 0, end_time)
    footer += bytes([multi]) + b"\x00" * 3 + b"\x00" * 4
    assert len(footer) == FOOTER_SIZE
    return data + footer


def build_file(segments=None, **kw) -> bytes:
    segments = segments or [build_segment(1_761_740_000, 120, nibp_at={1_761_739_950: (120, 80, 95)})]
    return patient_header(**kw) + b"".join(segments)


def send_file(host: str, port: int, name: str, payload: bytes, big_endian=True) -> None:
    qname = name.encode("utf-16-be")
    qstr = struct.pack(">I", len(qname)) + qname
    fmt = ">ii" if big_endian else "<ii"
    head = struct.pack(fmt, 8 + len(qstr) + len(payload), len(qstr))
    with socket.create_connection((host, port), timeout=5) as s:
        s.sendall(head + qstr)
        for i in range(0, len(payload), 1000):
            s.sendall(payload[i : i + 1000])
