"""Exportação para Excel, CSV e PDF."""

from __future__ import annotations

import csv
import datetime as _dt
import os
from typing import List, Optional

from .pdts_format import (
    TREND_PARAMS,
    TrendFile,
    average_records,
    fmt_time,
)

RESOLUTIONS = {
    "1 segundo": 1,
    "1 minuto": 60,
    "5 minutos": 300,
    "10 minutos": 600,
    "30 minutos": 1800,
    "1 hora": 3600,
}

EXCEL_MAX_ROWS = 1_048_000


def _header(p) -> str:
    return f"{p.label} ({p.unit})" if p.unit else p.label


def _dt_of(t: int) -> _dt.datetime:
    return _dt.datetime.fromtimestamp(t)


def trim_empty(rows):
    """Tira o começo e o fim sem nenhum valor (monitor ligado sem paciente)."""
    has = [i for i, (_, _, v) in enumerate(rows) if any(x is not None for x in v)]
    if not has:
        return rows
    return rows[has[0] : has[-1] + 1]


def data_records(tf: TrendFile):
    recs = tf.records()
    has = [i for i, r in enumerate(recs) if any(v is not None for v in r.values)]
    return recs[has[0] : has[-1] + 1] if has else recs


def trend_rows(tf: TrendFile, seconds: int):
    params = tf.present_params()
    idx = [p.index for p in params]
    rows = []
    for t, event, vals in average_records(data_records(tf), seconds):
        rows.append((t, event, [vals[i] for i in idx]))
    return params, rows


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------


def export_csv(tf: TrendFile, folder: str, seconds: int = 1, waves: bool = True) -> List[str]:
    os.makedirs(folder, exist_ok=True)
    base = os.path.splitext(os.path.basename(tf.path))[0]
    written = []

    params, rows = trend_rows(tf, seconds)
    path = os.path.join(folder, f"{base}_tendencias.csv")
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["Data/hora", "Evento"] + [_header(p) for p in params])
        for t, event, vals in rows:
            w.writerow([fmt_time(t), event or ""] + ["" if v is None else _num(v) for v in vals])
    written.append(path)

    nibp = tf.nibp_readings()
    if nibp:
        path = os.path.join(folder, f"{base}_PNI.csv")
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh, delimiter=";")
            w.writerow(["Data/hora", "Sistólica (mmHg)", "Diastólica (mmHg)", "Média (mmHg)"])
            for r in nibp:
                w.writerow([fmt_time(r.time), _opt(r.sys), _opt(r.dia), _opt(r.mean)])
        written.append(path)

    path = os.path.join(folder, f"{base}_paciente.csv")
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, delimiter=";")
        for k, v in tf.patient.as_rows():
            w.writerow([k, v])
        w.writerow(["Início", fmt_time(tf.data_start)])
        w.writerow(["Fim", fmt_time(tf.data_end)])
    written.append(path)

    if waves:
        for wave in tf.present_waves():
            rate, chunks = tf.wave(wave.key)
            if not chunks or not rate:
                continue
            path = os.path.join(folder, f"{base}_onda_{wave.key}.csv")
            with open(path, "w", newline="", encoding="utf-8-sig") as fh:
                w = csv.writer(fh, delimiter=";")
                w.writerow([f"# {wave.label}: {rate} amostras por segundo; valores brutos (0-255)"])
                w.writerow(["Data/hora", "Segundos", "Valor"])
                t0 = chunks[0][0]
                for t, buf in chunks:
                    stamp = fmt_time(t)
                    for i, b in enumerate(buf):
                        w.writerow([stamp if i == 0 else "", f"{(t - t0) + i / rate:.3f}", b])
            written.append(path)
    return written


def _num(v):
    if isinstance(v, float):
        return f"{v:g}".replace(".", ",")
    return v


def _opt(v):
    return "" if v is None else v


# ---------------------------------------------------------------------------
# Excel
# ---------------------------------------------------------------------------


def export_xlsx(tf: TrendFile, path: str, seconds: int = 1) -> str:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    bold = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="2F6B5E")

    ws = wb.active
    ws.title = "Paciente"
    rows = tf.patient.as_rows() + [
        ("Início do registro", fmt_time(tf.data_start)),
        ("Fim do registro", fmt_time(tf.data_end)),
        ("Duração", _duration(tf)),
        ("Arquivo", os.path.basename(tf.path)),
    ]
    for k, v in rows:
        ws.append([k, v])
        ws.cell(ws.max_row, 1).font = Font(bold=True)
    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 40

    params, trows = trend_rows(tf, seconds)
    ws = wb.create_sheet("Tendências")
    ws.append(["Data/hora", "Evento"] + [_header(p) for p in params])
    for c in ws[1]:
        c.font, c.fill = bold, fill
        c.alignment = Alignment(horizontal="center", wrap_text=True)
    if len(trows) > EXCEL_MAX_ROWS:
        trows = trows[:EXCEL_MAX_ROWS]
    for t, event, vals in trows:
        ws.append([_dt_of(t), event or None] + list(vals))
    for row in ws.iter_rows(min_row=2, max_col=1):
        for c in row:
            c.number_format = "dd/mm/yyyy hh:mm:ss"
    ws.column_dimensions["A"].width = 20
    for i in range(2, len(params) + 3):
        ws.column_dimensions[get_column_letter(i)].width = 12
    ws.freeze_panes = "B2"

    nibp = tf.nibp_readings()
    ws = wb.create_sheet("PNI")
    ws.append(["Data/hora", "Sistólica (mmHg)", "Diastólica (mmHg)", "Média (mmHg)"])
    for c in ws[1]:
        c.font, c.fill = bold, fill
    for r in nibp:
        ws.append([_dt_of(r.time), r.sys, r.dia, r.mean])
        ws.cell(ws.max_row, 1).number_format = "dd/mm/yyyy hh:mm:ss"
    ws.column_dimensions["A"].width = 20
    for col in "BCD":
        ws.column_dimensions[col].width = 16

    events = tf.events()
    if events:
        ws = wb.create_sheet("Eventos")
        ws.append(["Data/hora", "Código do evento"])
        for c in ws[1]:
            c.font, c.fill = bold, fill
        for t, e in events:
            ws.append([_dt_of(t), e])
            ws.cell(ws.max_row, 1).number_format = "dd/mm/yyyy hh:mm:ss"
        ws.column_dimensions["A"].width = 20

    wb.save(path)
    return path


def _duration(tf: TrendFile) -> str:
    if tf.data_start is None:
        return ""
    secs = tf.data_end - tf.data_start + 1
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    return f"{h:d}h {m:02d}min {s:02d}s"


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------

CHART_GROUPS = [
    ("Frequência cardíaca e pulso", ["HR", "PR"], "bpm"),
    ("SpO2", ["SpO2"], "%"),
    ("Frequência respiratória", ["RR", "AwRR"], "rpm"),
    ("Temperatura", ["Temp1", "Temp2"], "°C"),
    ("Pressão invasiva", ["IBP1_SYS", "IBP1_DIA", "IBP1_MEAN", "IBP2_SYS", "IBP2_DIA", "IBP2_MEAN"], "mmHg"),
    ("Capnografia", ["EtCO2", "FiCO2"], ""),
    ("Segmento ST", ["ST1", "ST2"], "mV"),
]


def export_pdf(tf: TrendFile, path: str, seconds: int = 60, ecg_strip_at: Optional[int] = None) -> str:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    records = data_records(tf)
    rows = average_records(records, max(1, seconds))
    times = [_dt_of(t) for t, _, _ in rows]
    present = {p.key for p in tf.present_params()}
    by_key = {p.key: p.index for p in TREND_PARAMS}

    with PdfPages(path) as pdf:
        # Página 1: dados do paciente + resumo
        fig = plt.figure(figsize=(8.27, 11.69))
        fig.text(0.08, 0.95, "Relatório do monitor multiparamétrico", fontsize=16, weight="bold")
        fig.text(0.08, 0.925, f"Arquivo: {os.path.basename(tf.path)}", fontsize=9, color="#555")
        y = 0.88
        info = tf.patient.as_rows() + [
            ("Início", fmt_time(tf.data_start)),
            ("Fim", fmt_time(tf.data_end)),
            ("Duração", _duration(tf)),
        ]
        for k, v in info:
            if v in ("", None):
                continue
            fig.text(0.08, y, f"{k}:", fontsize=10, weight="bold")
            fig.text(0.32, y, str(v), fontsize=10)
            y -= 0.025
        y -= 0.02
        fig.text(0.08, y, "Resumo dos parâmetros", fontsize=12, weight="bold")
        y -= 0.03
        fig.text(0.08, y, "Parâmetro", fontsize=9, weight="bold")
        for x, h in ((0.40, "Mínimo"), (0.55, "Média"), (0.70, "Máximo")):
            fig.text(x, y, h, fontsize=9, weight="bold")
        y -= 0.022
        for p in tf.present_params():
            xs = [r.values[p.index] for r in records if r.values[p.index] is not None]
            if not xs:
                continue
            fig.text(0.08, y, _header(p), fontsize=9)
            fig.text(0.40, y, f"{min(xs):g}", fontsize=9)
            fig.text(0.55, y, f"{sum(xs) / len(xs):.1f}", fontsize=9)
            fig.text(0.70, y, f"{max(xs):g}", fontsize=9)
            y -= 0.02
            if y < 0.08:
                break
        nibp = tf.nibp_readings()
        if nibp and y > 0.15:
            y -= 0.02
            fig.text(0.08, y, "Pressão não invasiva (PNI)", fontsize=12, weight="bold")
            y -= 0.025
            for r in nibp:
                fig.text(0.08, y, f"{fmt_time(r.time)}   {_opt(r.sys)}/{_opt(r.dia)} ({_opt(r.mean)}) mmHg", fontsize=9)
                y -= 0.018
                if y < 0.05:
                    break
        pdf.savefig(fig)
        plt.close(fig)

        # Gráficos de tendência
        groups = [(t, [k for k in keys if k in present], u) for t, keys, u in CHART_GROUPS]
        groups = [g for g in groups if g[1]]
        nibp = tf.nibp_readings()
        per_page = 4
        pages = [groups[i : i + per_page] for i in range(0, len(groups), per_page)] or [[]]
        if nibp:
            if len(pages[-1]) < per_page:
                pages[-1].append(("PNI", ["__nibp__"], "mmHg"))
            else:
                pages.append([("PNI", ["__nibp__"], "mmHg")])
        for page in pages:
            if not page:
                continue
            fig, axes = plt.subplots(len(page), 1, figsize=(11.69, 8.27), sharex=True, squeeze=False)
            for ax, (title, keys, unit) in zip(axes[:, 0], page):
                if keys == ["__nibp__"]:
                    nt = [_dt_of(r.time) for r in nibp]
                    for label, vals in (("Sist", [r.sys for r in nibp]), ("Média", [r.mean for r in nibp]), ("Diast", [r.dia for r in nibp])):
                        ax.plot(nt, vals, marker="o", linestyle="-", label=label)
                else:
                    for k in keys:
                        i = by_key[k]
                        ys = [v[i] for _, _, v in rows]
                        ax.plot(times, ys, label=k, linewidth=1)
                ax.set_title(title, fontsize=10, loc="left")
                ax.set_ylabel(unit)
                ax.grid(True, alpha=0.3)
                ax.legend(fontsize=8, loc="upper right")
            axes[-1, 0].xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
            fig.autofmt_xdate()
            fig.tight_layout()
            pdf.savefig(fig)
            plt.close(fig)

        # Tira de ECG
        for wave_key in ("ECG1", "ECG2", "ECG3"):
            rate, chunks = tf.wave(wave_key)
            if not chunks or not tf.wave_has_signal(wave_key):
                continue
            start = ecg_strip_at if ecg_strip_at is not None else chunks[len(chunks) // 2][0]
            sel = [c for c in chunks if start <= c[0] < start + 10]
            if not sel:
                sel = chunks[:10]
            samples = [b for _, buf in sel for b in buf]
            xs = [i / rate for i in range(len(samples))]
            fig, ax = plt.subplots(figsize=(11.69, 4))
            ax.plot(xs, samples, color="black", linewidth=0.7)
            ax.set_xticks([i * 0.2 for i in range(int(len(samples) / rate / 0.2) + 1)], minor=True)
            ax.grid(True, which="both", color="#f2a0a0", linewidth=0.5)
            ax.set_facecolor("#fff5f5")
            ax.set_title(f"{wave_key} - 10 s a partir de {fmt_time(sel[0][0])} (valores brutos)", fontsize=10, loc="left")
            ax.set_xlabel("segundos")
            fig.tight_layout()
            pdf.savefig(fig)
            plt.close(fig)
            break
    return path
