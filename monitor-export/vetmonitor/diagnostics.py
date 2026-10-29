"""Relatório técnico para ajudar a ajustar o leitor com arquivos reais."""

from __future__ import annotations

import os
import struct

from .pdts_format import FOOTER_SIZE, TrendFile, fmt_time


def _hexdump(buf: bytes, base: int = 0, width: int = 16) -> str:
    out = []
    for i in range(0, len(buf), width):
        chunk = buf[i : i + width]
        hexs = " ".join(f"{b:02x}" for b in chunk)
        text = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        out.append(f"{base + i:08x}  {hexs:<{width * 3}} {text}")
    return "\n".join(out)


def report(path: str) -> str:
    with open(path, "rb") as fh:
        data = fh.read()
    parts = [f"=== Diagnóstico de {os.path.basename(path)} ({len(data)} bytes) ==="]
    try:
        tf = TrendFile(path)
        parts.append(tf.describe())
        recs = tf.records()
        if recs:
            parts.append("\nPrimeiros registros de tendência:")
            for r in recs[:5] + recs[-3:]:
                parts.append(f"  {fmt_time(r.time)} ev={r.event} {r.values}")
        nibp = tf.nibp_readings()
        parts.append(f"\nPNI ({len(nibp)}):")
        for n in nibp[:10]:
            parts.append(f"  {fmt_time(n.time)} {n.raw}")
    except Exception as e:  # noqa: BLE001
        parts.append(f"Leitura falhou: {e}")
    parts.append("\nCabeçalho (0x150 bytes):")
    parts.append(_hexdump(data[:0x150]))
    parts.append("\nÚltimos 40 bytes (rodapé):")
    parts.append(_hexdump(data[-FOOTER_SIZE:], len(data) - FOOTER_SIZE))
    if len(data) >= FOOTER_SIZE:
        ints = struct.unpack("<10i", data[-FOOTER_SIZE:])
        parts.append("como int32: " + str(ints))
    parts.append("\nBytes 0x150..0x350:")
    parts.append(_hexdump(data[0x150:0x350], 0x150))
    return "\n".join(parts)


def write_report(path: str, out: str) -> str:
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(report(path))
    return out
