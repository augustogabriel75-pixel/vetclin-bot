"""Laudo de eletrocardiograma em papel milimetrado (estilo dos aparelhos de ECG).

O monitor grava até 3 canais de ECG a 250 amostras/s, 1 byte por amostra,
com a linha de base em 128. A relação "unidades por mV" não está no arquivo,
por isso é uma opção (units_per_mv) que pode ser calibrada com o sinal de
calibração de 1 mV do monitor.
"""

from __future__ import annotations

import datetime as _dt
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

from .pdts_format import TrendFile, fmt_time

ECG_KEYS = ("ECG1", "ECG2", "ECG3")
FLAT_ECG_MSG = (
    "O monitor gravou o ECG deste arquivo como uma linha reta (sem sinal). "
    "Só os números (FC, SpO2, temperatura etc.) foram salvos. "
    "Veja no monitor se a gravação/armazenamento de ondas está ligada e "
    "exporte logo depois do exame: o monitor guarda as ondas só dos últimos 15 minutos."
)
BASELINE = 128

# Papel A4
A4_W, A4_H = 210.0, 297.0
GRID_MINOR = "#f7caca"
GRID_MAJOR = "#e48c8c"
TRACE = "#c00000"
ACCENT = "#2f6b5e"


@dataclass
class EcgOptions:
    start: Optional[int] = None  # horário Unix do início do trecho (None = início do ECG)
    duration: int = 60  # segundos analisados (FC e variabilidade)
    strip_seconds: int = 10  # segundos de traçado impressos
    speed: float = 50.0  # mm/s
    gain: float = 10.0  # mm/mV
    units_per_mv: float = 32.0  # calibração do monitor
    derive_six: bool = False  # canais 1 e 2 são D1 e D2 -> calcula D3, aVR, aVL, aVF
    channel_names: Dict[str, str] = field(default_factory=lambda: {"ECG1": "ECG 1", "ECG2": "ECG 2", "ECG3": "ECG 3"})
    baseline_filter: bool = True
    species: str = ""
    breed: str = ""
    age: str = ""
    owner: str = ""
    requester: str = ""
    vet: str = ""
    crmv: str = ""
    clinic: str = ""
    comments: str = ""
    conclusions: str = ""


@dataclass
class EcgData:
    t0: int
    fs: int
    leads: Dict[str, np.ndarray]  # nome -> sinal em mV
    raw_leads: Dict[str, np.ndarray]


@dataclass
class HrvResult:
    r_index: np.ndarray
    rr_ms: np.ndarray
    hr_min: Optional[float]
    hr_mean: Optional[float]
    hr_max: Optional[float]
    rr_mean: Optional[float]
    sdnn: Optional[float]
    rmssd: Optional[float]
    pnn: Optional[float]
    lead: str


# ---------------------------------------------------------------------------
# Sinal
# ---------------------------------------------------------------------------


def ecg_time_range(tf: TrendFile) -> Optional[Tuple[int, int]]:
    for key in ECG_KEYS:
        _, chunks = tf.wave(key)
        if chunks:
            return chunks[0][0], chunks[-1][0] + 1
    return None


def _median_filter(x: np.ndarray, w: int) -> np.ndarray:
    if w < 3 or len(x) < w:
        return np.full_like(x, np.median(x) if len(x) else 0.0)
    w |= 1
    pad = w // 2
    xp = np.pad(x, pad, mode="edge")
    view = np.lib.stride_tricks.sliding_window_view(xp, w)
    return np.median(view, axis=1)


def remove_baseline(x: np.ndarray, fs: int) -> np.ndarray:
    """Remove a oscilação da linha de base (dois filtros de mediana: 200 ms e 600 ms)."""
    b = _median_filter(x, int(0.2 * fs))
    b = _median_filter(b, int(0.6 * fs))
    return x - b


def load_ecg(tf: TrendFile, opts: EcgOptions) -> EcgData:
    per_lead = {}
    fs = 250
    for key in ECG_KEYS:
        rate, chunks = tf.wave(key)
        if chunks:
            fs = rate
            per_lead[key] = {t: buf for t, buf in chunks}
    if not per_lead:
        raise ValueError("Este arquivo não tem ECG gravado.")
    if not any(tf.wave_has_signal(k) for k in per_lead):
        raise ValueError(FLAT_ECG_MSG)
    common = sorted(set.intersection(*(set(d) for d in per_lead.values())))
    start = opts.start if opts.start is not None else common[0]
    times = [t for t in common if start <= t < start + opts.duration]
    if not times:
        raise ValueError(f"Não há ECG no trecho escolhido ({fmt_time(start)}).")
    raw: Dict[str, np.ndarray] = {}
    for key, d in per_lead.items():
        sig = np.frombuffer(b"".join(d[t] for t in times), dtype=np.uint8).astype(float)
        raw[key] = sig
    mv = {k: (v - BASELINE) / opts.units_per_mv for k, v in raw.items()}
    if opts.baseline_filter:
        mv = {k: remove_baseline(v, fs) for k, v in mv.items()}

    leads: Dict[str, np.ndarray] = {}
    if opts.derive_six and "ECG1" in mv and "ECG2" in mv:
        d1, d2 = mv["ECG1"], mv["ECG2"]
        leads = {
            "D1": d1,
            "D2": d2,
            "D3": d2 - d1,
            "aVR": -(d1 + d2) / 2,
            "aVL": d1 - d2 / 2,
            "aVF": d2 - d1 / 2,
        }
    else:
        for key in ECG_KEYS:
            if key in mv:
                leads[opts.channel_names.get(key) or key] = mv[key]
    return EcgData(times[0], fs, leads, raw)


def detect_r_peaks(x: np.ndarray, fs: int) -> np.ndarray:
    """Detector simples de QRS (derivada, energia e limiar adaptativo)."""
    if len(x) < fs:
        return np.array([], dtype=int)
    d = np.diff(x, prepend=x[0])
    e = d * d
    w = max(3, int(0.06 * fs))
    integ = np.convolve(e, np.ones(w) / w, mode="same")
    refractory = int(0.12 * fs)  # até 500 bpm (gatos)
    peaks: List[int] = []
    block = 2 * fs
    for s in range(0, len(integ), block):
        seg = integ[max(0, s - fs) : s + block + fs]
        thr = 0.3 * np.percentile(seg, 99)
        above = integ[s : s + block] > thr
        idx = np.flatnonzero(np.diff(above.astype(int)) == 1) + s + 1
        for i in idx:
            lo, hi = max(0, i - int(0.06 * fs)), min(len(x), i + int(0.1 * fs))
            win = x[lo:hi]
            ref = np.median(x[max(0, i - fs // 2) : i + fs // 2])
            p = lo + int(np.argmax(np.abs(win - ref)))
            if peaks and p - peaks[-1] < refractory:
                if abs(x[p] - ref) > abs(x[peaks[-1]] - ref):
                    peaks[-1] = p
                continue
            peaks.append(p)
    return np.array(sorted(set(peaks)), dtype=int)


def analyze_hrv(data: EcgData) -> HrvResult:
    # Usa a derivação com o QRS mais evidente
    best, best_amp = None, -1.0
    for name, sig in data.leads.items():
        amp = float(np.percentile(np.abs(np.diff(sig)), 99.5))
        if name in ("D2", "ECG 2"):
            amp *= 1.15  # D2 é a derivação de referência
        if amp > best_amp:
            best, best_amp = name, amp
    sig = data.leads[best]
    r = detect_r_peaks(sig, data.fs)
    rr = np.diff(r) / data.fs * 1000.0
    rr = rr[(rr > 120) & (rr < 3000)]
    if len(rr) < 2:
        return HrvResult(r, rr, None, None, None, None, None, None, None, best)
    hr = 60000.0 / rr
    drr = np.diff(rr)
    return HrvResult(
        r,
        rr,
        float(hr.min()),
        float(60000.0 / rr.mean()),
        float(hr.max()),
        float(rr.mean()),
        float(rr.std(ddof=1)),
        float(np.sqrt(np.mean(drr ** 2))),
        float(np.mean(np.abs(drr) > 50) * 100) if len(drr) else None,
        best,
    )


# ---------------------------------------------------------------------------
# Desenho
# ---------------------------------------------------------------------------


def _mm_axes(fig, x, y, w, h, page_w, page_h):
    ax = fig.add_axes([x / page_w, y / page_h, w / page_w, h / page_h])
    ax.set_xlim(0, w)
    ax.set_ylim(0, h)
    ax.set_axis_off()
    return ax


def _draw_grid(ax, w, h):
    from matplotlib.collections import LineCollection

    minor, major = [], []
    for i in range(int(w) + 1):
        (major if i % 5 == 0 else minor).append([(i, 0), (i, h)])
    for j in range(int(h) + 1):
        (major if j % 5 == 0 else minor).append([(0, j), (w, j)])
    ax.add_collection(LineCollection(minor, colors=GRID_MINOR, linewidths=0.25))
    ax.add_collection(LineCollection(major, colors=GRID_MAJOR, linewidths=0.55))
    ax.add_patch(__import__("matplotlib.patches", fromlist=["Rectangle"]).Rectangle(
        (0, 0), w, h, fill=False, edgecolor="#555", linewidth=0.8))


def _cal_pulse(ax, x0, y0, gain):
    xs = [x0, x0 + 2, x0 + 2, x0 + 7, x0 + 7, x0 + 9]
    ys = [y0, y0, y0 + gain, y0 + gain, y0, y0]
    ax.plot(xs, ys, color="black", linewidth=0.7)


def _patient_line(tf: TrendFile, opts: EcgOptions, t0: int) -> str:
    p = tf.patient
    parts = [p.name or "Paciente", p.sex_label, opts.species, opts.breed]
    who = ", ".join(x for x in parts if x)
    return f"Exame: {who} - {fmt_time(t0)} - {opts.speed:g} mm/s {opts.gain:g} mm/mV"


def _page_footer(fig, opts: EcgOptions, page_no: int, total: int, page_w: float):
    left = opts.clinic or "VetMonitor Export"
    fig.text(10 / page_w, 0.012, left, fontsize=7, color="#666", style="italic")
    fig.text(1 - 10 / page_w, 0.012, f"Página {page_no} de {total}", fontsize=7, color="#666", ha="right")


def _strip_data(data: EcgData, opts: EcgOptions) -> EcgData:
    n = int(max(1, opts.strip_seconds) * data.fs)
    return EcgData(data.t0, data.fs, {k: v[:n] for k, v in data.leads.items()}, data.raw_leads)


def _strip_pages(tf, opts, data: EcgData, start_page: int, total_pages: int):
    """Gera as figuras com o traçado (paisagem)."""
    import matplotlib.pyplot as plt

    data = _strip_data(data, opts)
    page_w, page_h = A4_H, A4_W  # paisagem
    gx, gy, gw, gh = 12.0, 14.0, page_w - 22.0, page_h - 30.0
    gw, gh = float(int(gw / 5) * 5), float(int(gh / 5) * 5)
    names = list(data.leads)
    n_leads = len(names)
    blocks_per_page = max(1, 6 // n_leads)
    rows = n_leads * blocks_per_page
    row_h = gh / rows
    trace_x0 = 11.0
    secs_per_row = (gw - trace_x0 - 1) / opts.speed
    samples_per_row = int(secs_per_row * data.fs)
    n = len(next(iter(data.leads.values())))
    n_blocks = max(1, int(np.ceil(n / samples_per_row)))
    figs = []
    page = start_page
    for b0 in range(0, n_blocks, blocks_per_page):
        fig = plt.figure(figsize=(page_w / 25.4, page_h / 25.4))
        fig.text(gx / page_w, (gy + gh + 4) / page_h, _patient_line(tf, opts, data.t0), fontsize=8)
        ax = _mm_axes(fig, gx, gy, gw, gh, page_w, page_h)
        _draw_grid(ax, gw, gh)
        for bi in range(blocks_per_page):
            blk = b0 + bi
            if blk >= n_blocks:
                break
            s0, s1 = blk * samples_per_row, min(n, (blk + 1) * samples_per_row)
            t_label = fmt_time(data.t0 + s0 // data.fs, "%H:%M:%S")
            for li, name in enumerate(names):
                row = bi * n_leads + li
                yc = gh - (row + 0.5) * row_h
                _cal_pulse(ax, 1.0, yc, opts.gain)
                sig = data.leads[name][s0:s1]
                xs = trace_x0 + np.arange(len(sig)) / data.fs * opts.speed
                ys = np.clip(yc + sig * opts.gain, yc - row_h * 0.95, yc + row_h * 0.95)
                ax.plot(xs, ys, color=TRACE, linewidth=0.55, solid_joinstyle="round")
                ax.text(trace_x0 + 1, yc + row_h * 0.32, name, fontsize=7, weight="bold", color="#333")
                if li == 0:
                    ax.text(gw - 1, yc + row_h * 0.32, t_label, fontsize=6, color="#555", ha="right")
        _page_footer(fig, opts, page, total_pages, page_w)
        figs.append(fig)
        page += 1
    return figs


def count_strip_pages(data: EcgData, opts: EcgOptions) -> int:
    data = _strip_data(data, opts)
    gw = float(int((A4_H - 22.0) / 5) * 5)
    n_leads = len(data.leads)
    blocks_per_page = max(1, 6 // n_leads)
    samples_per_row = int((gw - 12.0) / opts.speed * data.fs)
    n = len(next(iter(data.leads.values())))
    n_blocks = max(1, int(np.ceil(n / samples_per_row)))
    return int(np.ceil(n_blocks / blocks_per_page))


def _section(fig, y, title, page_w, page_h):
    from matplotlib.patches import Rectangle

    fig.patches.append(Rectangle((12 / page_w, y / page_h), 3 / page_w, 6 / page_h,
                                 transform=fig.transFigure, color=ACCENT))
    fig.text(18 / page_w, (y + 1.2) / page_h, title, fontsize=11, weight="bold", color=ACCENT)


def _wrap(text: str, width: int = 95) -> List[str]:
    import textwrap

    out: List[str] = []
    for para in (text or "").splitlines():
        out += textwrap.wrap(para, width) or [""]
    return out


def _fmt(v, unit, nd=0):
    if v is None:
        return "-"
    return f"{v:.{nd}f} {unit}".replace(".", ",")


def _summary_page(tf, opts, data: EcgData, hrv: HrvResult, total_pages: int):
    import matplotlib.pyplot as plt

    pw, ph = A4_W, A4_H
    fig = plt.figure(figsize=(pw / 25.4, ph / 25.4))
    fig.text(0.5, (ph - 18) / ph, "Eletrocardiograma", fontsize=18, weight="bold", ha="center", color="#222")
    p = tf.patient
    y = ph - 34
    _section(fig, y, "Identificação", pw, ph)
    rows = [
        [("Paciente", p.name), ("Data", fmt_time(data.t0)), ("Peso", f"{p.weight_kg} kg" if p.weight_kg else "")],
        [("Espécie", opts.species), ("Raça", opts.breed), ("Sexo", p.sex_label)],
        [("Idade", opts.age), ("Tutor", opts.owner), ("Solicitante", opts.requester)],
    ]
    y -= 9
    for row in rows:
        for i, (k, v) in enumerate(row):
            x = 14 + i * 64
            fig.text(x / pw, y / ph, f"{k}:", fontsize=8.5, weight="bold")
            fig.text((x + 22) / pw, y / ph, str(v or ""), fontsize=8.5)
        y -= 7

    y -= 4
    _section(fig, y, "Parâmetros observados", pw, ph)
    y -= 9
    secs = len(next(iter(data.leads.values()))) / data.fs
    m, s = divmod(int(round(secs)), 60)
    params = [
        ("FC mínima", _fmt(hrv.hr_min, "bpm")),
        ("FC média", _fmt(hrv.hr_mean, "bpm")),
        ("FC máxima", _fmt(hrv.hr_max, "bpm")),
        ("Intervalo R-R médio", _fmt(hrv.rr_mean, "ms", 1)),
        ("SDNN", _fmt(hrv.sdnn, "ms", 1)),
        ("RMSSD", _fmt(hrv.rmssd, "ms", 1)),
        ("Batimentos", str(len(hrv.r_index))),
        ("Tempo de registro", f"{m:02d} min {s:02d} s"),
    ]
    for i, (k, v) in enumerate(params):
        col, line = i % 3, i // 3
        x = 14 + col * 64
        yy = y - line * 7
        fig.text(x / pw, yy / ph, f"{k}:", fontsize=8.5, weight="bold")
        fig.text((x + 34) / pw, yy / ph, v, fontsize=8.5)
    y -= 7 * ((len(params) + 2) // 3) + 2
    fig.text(14 / pw, y / ph,
             f"Derivações: {', '.join(data.leads)}. Frequência e intervalos calculados automaticamente "
             f"na derivação {hrv.lead}.", fontsize=7, color="#555")
    y -= 4.5
    fig.text(14 / pw, y / ph,
             f"Escala: {opts.speed:g} mm/s, {opts.gain:g} mm/mV "
             f"(calibração: {opts.units_per_mv:g} unidades do monitor = 1 mV).", fontsize=7, color="#555")

    for title, text in (("Comentários", opts.comments), ("Conclusões", opts.conclusions)):
        y -= 12
        _section(fig, y, title, pw, ph)
        y -= 8
        lines = _wrap(text) if text.strip() else []
        if lines:
            for ln in lines[:18]:
                fig.text(16 / pw, y / ph, ln, fontsize=9)
                y -= 5
        else:
            for _ in range(5):  # linhas para preencher à mão
                fig.add_artist(plt.Line2D([16 / pw, (pw - 16) / pw], [y / ph, y / ph],
                                          color="#bbb", linewidth=0.5))
                y -= 7

    # Assinatura
    y_sig = 34
    fig.add_artist(plt.Line2D([(pw - 90) / pw, (pw - 16) / pw], [y_sig / ph, y_sig / ph], color="#333", linewidth=0.6))
    fig.text((pw - 53) / pw, (y_sig - 5) / ph, opts.vet or p.doctor or "Médico(a) veterinário(a)", fontsize=9, ha="center")
    fig.text((pw - 53) / pw, (y_sig - 10) / ph, f"CRMV: {opts.crmv}" if opts.crmv else "CRMV:", fontsize=8, ha="center")
    _page_footer(fig, opts, 1, total_pages, pw)
    return fig


def _hrv_page(tf, opts, data: EcgData, hrv: HrvResult, page_no: int, total_pages: int):
    import matplotlib.pyplot as plt

    pw, ph = A4_H, A4_W  # paisagem
    fig = plt.figure(figsize=(pw / 25.4, ph / 25.4))
    fig.text(12 / pw, (ph - 12) / ph, _patient_line(tf, opts, data.t0), fontsize=8)
    fig.text(12 / pw, (ph - 22) / ph, "Variabilidade da frequência cardíaca", fontsize=13, weight="bold", color=ACCENT)

    secs = len(next(iter(data.leads.values()))) / data.fs
    m, s = divmod(int(round(secs)), 60)
    table = [
        ("Intervalo analisado", f"00:00 - {m:02d}:{s:02d}"),
        ("Batimentos", str(len(hrv.r_index))),
        ("R-R médio", _fmt(hrv.rr_mean, "ms", 1)),
        ("SDNN", _fmt(hrv.sdnn, "ms", 2)),
        ("RMSSD", _fmt(hrv.rmssd, "ms", 2)),
        ("pNN50", _fmt(hrv.pnn, "%", 1)),
        ("FC mínima", _fmt(hrv.hr_min, "bpm")),
        ("FC média", _fmt(hrv.hr_mean, "bpm")),
        ("FC máxima", _fmt(hrv.hr_max, "bpm")),
    ]
    y = ph - 36
    for k, v in table:
        fig.text(14 / pw, y / ph, k, fontsize=9, weight="bold")
        fig.text(62 / pw, y / ph, v, fontsize=9)
        y -= 7

    rr = hrv.rr_ms
    ax = fig.add_axes([105 / pw, 30 / ph, 75 / pw, 140 / ph])
    if len(rr) > 1:
        ax.scatter(rr[:-1], rr[1:], s=9, color="#b00000", alpha=0.75, edgecolors="none")
        pad = max(50.0, (rr.max() - rr.min()) * 0.3)
        lim = (max(0.0, rr.min() - pad), rr.max() + pad)
        ax.set_xlim(lim)
        ax.set_ylim(lim)
        ax.plot(lim, lim, color="#999", linewidth=0.6, linestyle="--")
    ax.set_title("Plot de Lorenz (Poincaré)", fontsize=9)
    ax.set_xlabel("RR(n) ms", fontsize=8)
    ax.set_ylabel("RR(n+1) ms", fontsize=8)
    ax.tick_params(labelsize=7)
    ax.grid(True, alpha=0.3)
    ax.set_aspect("equal", adjustable="box")

    ax2 = fig.add_axes([200 / pw, 30 / ph, 85 / pw, 140 / ph])
    if len(rr):
        hr = 60000.0 / rr
        lo = int(hr.min() // 5 * 5)
        hi = int(hr.max() // 5 * 5 + 10)
        ax2.hist(hr, bins=range(lo, hi, 2), color="#b00000", edgecolor="white", linewidth=0.3)
    ax2.set_title("Histograma da frequência cardíaca", fontsize=9)
    ax2.set_xlabel("bpm", fontsize=8)
    ax2.set_ylabel("batimentos", fontsize=8)
    ax2.tick_params(labelsize=7)
    ax2.grid(True, axis="y", alpha=0.3)
    _page_footer(fig, opts, page_no, total_pages, pw)
    return fig


def _tachogram_page(tf, opts, data: EcgData, hrv: HrvResult, page_no: int, total_pages: int):
    import matplotlib.pyplot as plt

    pw, ph = A4_H, A4_W
    fig = plt.figure(figsize=(pw / 25.4, ph / 25.4))
    fig.text(12 / pw, (ph - 12) / ph, _patient_line(tf, opts, data.t0), fontsize=8)
    fig.text(12 / pw, (ph - 22) / ph, "Frequência cardíaca batimento a batimento", fontsize=13, weight="bold", color=ACCENT)
    ax = fig.add_axes([20 / pw, 25 / ph, (pw - 32) / pw, (ph - 60) / ph])
    r = hrv.r_index
    if len(r) > 2:
        t = r[1:] / data.fs
        hr = 60.0 * data.fs / np.diff(r)
        ok = (hr > 20) & (hr < 500)
        ax.plot(t[ok], hr[ok], color="#b00000", linewidth=0.8, marker="o", markersize=1.5)
    ax.set_xlabel("segundos", fontsize=8)
    ax.set_ylabel("bpm", fontsize=8)
    ax.tick_params(labelsize=7)
    ax.grid(True, alpha=0.3)
    _page_footer(fig, opts, page_no, total_pages, pw)
    return fig


def export_ecg_report(tf: TrendFile, path: str, opts: Optional[EcgOptions] = None) -> str:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    opts = opts or EcgOptions()
    data = load_ecg(tf, opts)
    hrv = analyze_hrv(data)
    n_strip = count_strip_pages(data, opts)
    total = 1 + n_strip + 2
    with PdfPages(path) as pdf:
        info = pdf.infodict()
        info["Title"] = f"Eletrocardiograma - {tf.patient.name}"
        info["Creator"] = "VetMonitor Export"
        fig = _summary_page(tf, opts, data, hrv, total)
        pdf.savefig(fig)
        plt.close(fig)
        for fig in _strip_pages(tf, opts, data, 2, total):
            pdf.savefig(fig)
            plt.close(fig)
        fig = _tachogram_page(tf, opts, data, hrv, total - 1, total)
        pdf.savefig(fig)
        plt.close(fig)
        fig = _hrv_page(tf, opts, data, hrv, total, total)
        pdf.savefig(fig)
        plt.close(fig)
    return path


def estimate_units_per_mv(tf: TrendFile, start: Optional[int] = None, duration: int = 10) -> Optional[float]:
    """Mede a altura do pulso quadrado de calibração (1 mV) gravado no ECG.

    Use com um trecho em que o monitor estava mostrando o sinal de calibração.
    """
    for key in ECG_KEYS:
        _, chunks = tf.wave(key)
        if not chunks:
            continue
        sel = [b for t, b in chunks if start is None or start <= t < start + duration] or [b for _, b in chunks[:duration]]
        x = np.frombuffer(b"".join(sel), dtype=np.uint8).astype(float)
        if len(x) < 50:
            continue
        lo, hi = np.percentile(x, 10), np.percentile(x, 90)
        if hi - lo >= 4:
            return float(hi - lo)
    return None
