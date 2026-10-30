"""Janela de opções do laudo de ECG."""

from __future__ import annotations

import datetime as _dt
import json
import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .ecg_report import EcgOptions, ecg_time_range, estimate_units_per_mv, export_ecg_report
from .pdts_format import TrendFile, fmt_time

SETTINGS = os.path.join(os.path.expanduser("~"), ".vetmonitor_export.json")
REMEMBER = ("units_per_mv", "speed", "gain", "vet", "crmv", "clinic", "derive_six", "strip_seconds", "channel_names")


def load_settings() -> dict:
    try:
        with open(SETTINGS, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save_settings(opts: EcgOptions) -> None:
    data = {k: getattr(opts, k) for k in REMEMBER}
    try:
        with open(SETTINGS, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
    except OSError:
        pass


class EcgDialog(tk.Toplevel):
    def __init__(self, master, tf: TrendFile, on_export):
        super().__init__(master)
        self.title("Laudo de ECG")
        self.tf = tf
        self.on_export = on_export
        self.transient(master)
        self.resizable(False, False)
        rng = ecg_time_range(tf)
        if not rng:
            messagebox.showinfo("Laudo de ECG", "Este arquivo não tem ECG gravado.", parent=master)
            self.destroy()
            return
        self.rng = rng
        saved = load_settings()
        d = EcgOptions()
        for k, v in saved.items():
            if hasattr(d, k):
                setattr(d, k, v)
        p = tf.patient
        total = rng[1] - rng[0]

        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)
        self.vars = {}

        def field(row, col, label, key, value, width=24):
            ttk.Label(body, text=label).grid(row=row, column=col * 2, sticky="w", padx=(0, 4), pady=2)
            var = tk.StringVar(value=str(value))
            ttk.Entry(body, textvariable=var, width=width).grid(row=row, column=col * 2 + 1, sticky="we", pady=2)
            self.vars[key] = var

        ttk.Label(body, text="Paciente", font=("", 10, "bold")).grid(row=0, column=0, sticky="w")
        ttk.Label(body, text=f"{p.name or '(sem nome)'}  -  {p.sex_label}  -  {p.weight_kg or '?'} kg").grid(
            row=0, column=1, columnspan=3, sticky="w")
        field(1, 0, "Espécie", "species", "")
        field(1, 1, "Raça", "breed", "")
        field(2, 0, "Idade", "age", "")
        field(2, 1, "Tutor", "owner", "")
        field(3, 0, "Solicitante", "requester", "")
        field(3, 1, "Clínica (rodapé)", "clinic", d.clinic)
        field(4, 0, "Veterinário(a)", "vet", d.vet or p.doctor)
        field(4, 1, "CRMV", "crmv", d.crmv)

        ttk.Separator(body).grid(row=5, column=0, columnspan=4, sticky="we", pady=8)
        ttk.Label(body, text="Trecho", font=("", 10, "bold")).grid(row=6, column=0, sticky="w")
        ttk.Label(body, text=f"ECG gravado de {fmt_time(rng[0])} até {fmt_time(rng[1])}", foreground="#555").grid(
            row=6, column=1, columnspan=3, sticky="w")
        field(7, 0, "Início (hh:mm:ss)", "start", fmt_time(rng[0], "%H:%M:%S"), 12)
        field(7, 1, "Duração analisada (s)", "duration", min(total, 300), 8)
        field(8, 0, "Traçado impresso (s)", "strip_seconds", d.strip_seconds, 8)

        ttk.Label(body, text="Velocidade (mm/s)").grid(row=9, column=0, sticky="w")
        self.speed = tk.StringVar(value=f"{d.speed:g}")
        ttk.Combobox(body, textvariable=self.speed, values=["25", "50"], width=8, state="readonly").grid(
            row=9, column=1, sticky="w")
        ttk.Label(body, text="Ganho (mm/mV)").grid(row=9, column=2, sticky="w")
        self.gain = tk.StringVar(value=f"{d.gain:g}")
        ttk.Combobox(body, textvariable=self.gain, values=["5", "10", "20"], width=8, state="readonly").grid(
            row=9, column=3, sticky="w")

        field(10, 0, "Calibração (unid./mV)", "units_per_mv", f"{d.units_per_mv:g}", 8)
        ttk.Button(body, text="Medir no sinal de calibração", command=self.calibrate).grid(
            row=10, column=2, columnspan=2, sticky="w")

        self.derive = tk.BooleanVar(value=bool(d.derive_six))
        ttk.Checkbutton(body, text="Os canais ECG 1 e ECG 2 são D1 e D2: calcular D1, D2, D3, aVR, aVL e aVF",
                        variable=self.derive).grid(row=11, column=0, columnspan=4, sticky="w", pady=(6, 0))
        names = d.channel_names or {}
        field(12, 0, "Nome do canal ECG 1", "ch1", names.get("ECG1", "ECG 1"), 10)
        field(12, 1, "Nome do canal ECG 2", "ch2", names.get("ECG2", "ECG 2"), 10)
        field(13, 0, "Nome do canal ECG 3", "ch3", names.get("ECG3", "ECG 3"), 10)

        ttk.Separator(body).grid(row=14, column=0, columnspan=4, sticky="we", pady=8)
        ttk.Label(body, text="Comentários (opcional)").grid(row=15, column=0, sticky="nw")
        self.comments = tk.Text(body, width=60, height=4, wrap="word")
        self.comments.grid(row=15, column=1, columnspan=3, sticky="we")
        ttk.Label(body, text="Conclusões (opcional)").grid(row=16, column=0, sticky="nw", pady=(4, 0))
        self.conclusions = tk.Text(body, width=60, height=4, wrap="word")
        self.conclusions.grid(row=16, column=1, columnspan=3, sticky="we", pady=(4, 0))
        ttk.Label(body, text="Se ficar em branco, o laudo sai com linhas para preencher à mão.",
                  foreground="#555").grid(row=17, column=1, columnspan=3, sticky="w")

        btns = ttk.Frame(body)
        btns.grid(row=18, column=0, columnspan=4, sticky="e", pady=(10, 0))
        ttk.Button(btns, text="Cancelar", command=self.destroy).pack(side="right")
        ttk.Button(btns, text="Gerar laudo", command=self.export).pack(side="right", padx=6)

    # ------------------------------------------------------------------
    def _start_time(self) -> int:
        txt = self.vars["start"].get().strip()
        base = _dt.datetime.fromtimestamp(self.rng[0])
        for fmt in ("%H:%M:%S", "%H:%M"):
            try:
                t = _dt.datetime.strptime(txt, fmt).time()
                break
            except ValueError:
                continue
        else:
            raise ValueError("Início inválido. Use hh:mm:ss, por exemplo 14:33:19.")
        cand = _dt.datetime.combine(base.date(), t)
        if cand < base - _dt.timedelta(hours=12):
            cand += _dt.timedelta(days=1)
        return int(cand.timestamp())

    def options(self) -> EcgOptions:
        v = lambda k: self.vars[k].get().strip()
        try:
            upm = float(v("units_per_mv").replace(",", "."))
            duration = int(float(v("duration")))
            strip = int(float(v("strip_seconds")))
        except ValueError as e:
            raise ValueError("Confira os números (duração, traçado e calibração).") from e
        if upm <= 0 or duration <= 0 or strip <= 0:
            raise ValueError("Duração, traçado e calibração precisam ser maiores que zero.")
        return EcgOptions(
            start=self._start_time(),
            duration=duration,
            strip_seconds=strip,
            speed=float(self.speed.get()),
            gain=float(self.gain.get()),
            units_per_mv=upm,
            derive_six=self.derive.get(),
            channel_names={"ECG1": v("ch1"), "ECG2": v("ch2"), "ECG3": v("ch3")},
            species=v("species"),
            breed=v("breed"),
            age=v("age"),
            owner=v("owner"),
            requester=v("requester"),
            vet=v("vet"),
            crmv=v("crmv"),
            clinic=v("clinic"),
            comments=self.comments.get("1.0", "end").strip(),
            conclusions=self.conclusions.get("1.0", "end").strip(),
        )

    def calibrate(self):
        try:
            start = self._start_time()
            dur = int(float(self.vars["duration"].get()))
        except ValueError as e:
            messagebox.showerror("Calibração", str(e), parent=self)
            return
        val = estimate_units_per_mv(self.tf, start, min(dur, 10))
        if not val:
            messagebox.showinfo("Calibração", "Não encontrei um sinal de calibração nesse trecho.", parent=self)
            return
        if messagebox.askyesno(
            "Calibração",
            f"A altura do pulso no trecho escolhido é de {val:g} unidades.\n\n"
            "Use isto só se, nesse trecho, o monitor estava gravando o sinal de calibração de 1 mV.\n"
            "Usar esse valor?",
            parent=self,
        ):
            self.vars["units_per_mv"].set(f"{val:g}")

    def export(self):
        try:
            opts = self.options()
        except ValueError as e:
            messagebox.showerror("Laudo de ECG", str(e), parent=self)
            return
        base = os.path.splitext(os.path.basename(self.tf.path))[0]
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".pdf",
                                            initialfile=f"ECG_{self.tf.patient.name or base}.pdf",
                                            filetypes=[("PDF", "*.pdf")])
        if not path:
            return
        save_settings(opts)
        self.destroy()
        self.on_export(lambda: export_ecg_report(self.tf, path, opts), path)
