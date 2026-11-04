"""Janela principal do VetMonitor Export."""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import __version__
from .exporters import RESOLUTIONS, export_csv, export_pdf, export_xlsx
from .pdts_format import PdtsError, TrendFile, fmt_time
from .receiver import Receiver, data_dir, local_ipv4_addresses

TITLE = "VetMonitor Export"


def open_folder(path: str) -> None:
    os.makedirs(path, exist_ok=True)
    try:
        if os.name == "nt":
            os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception:
        pass


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{TITLE} {__version__}")
        self.geometry("900x620")
        self.minsize(760, 520)
        self.msgs: "queue.Queue[tuple]" = queue.Queue()
        self.receiver: Receiver | None = None
        self.current: TrendFile | None = None

        style = ttk.Style(self)
        try:
            style.theme_use("vista" if os.name == "nt" else "clam")
        except tk.TclError:
            pass

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=8, pady=8)
        self.nb = nb
        nb.add(self._build_receive_tab(nb), text="  1. Receber do monitor  ")
        nb.add(self._build_files_tab(nb), text="  2. Abrir e exportar  ")

        self.after(200, self._poll)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.refresh_files()

    # ------------------------------------------------------------------
    # Aba 1: receber
    # ------------------------------------------------------------------
    def _build_receive_tab(self, parent):
        f = ttk.Frame(parent, padding=12)
        ttk.Label(
            f,
            text=(
                "Deixe esta janela aberta e envie os dados pelo monitor (menu de exportação / envio para o PC).\n"
                "O computador e o monitor precisam estar na mesma rede (cabo ou Wi-Fi).\n"
                "Na primeira vez o Windows pode pedir permissão do Firewall: clique em \"Permitir acesso\"."
            ),
            justify="left",
        ).pack(anchor="w")

        row = ttk.Frame(f)
        row.pack(fill="x", pady=10)
        self.btn_start = ttk.Button(row, text="Iniciar recebimento", command=self.toggle_receiver)
        self.btn_start.pack(side="left")
        ttk.Button(row, text="Abrir pasta dos arquivos", command=lambda: open_folder(data_dir())).pack(side="left", padx=8)
        self.status = ttk.Label(row, text="Parado", foreground="#a33")
        self.status.pack(side="left", padx=12)

        ips = ", ".join(local_ipv4_addresses()) or "não encontrado"
        ttk.Label(f, text=f"IP deste computador: {ips}    Portas: 5002 (anúncio), 5003 (PDF), 5004 (dados)").pack(anchor="w")
        ttk.Label(f, text=f"Pasta onde os arquivos são salvos: {data_dir()}").pack(anchor="w", pady=(2, 8))

        self.log_box = tk.Text(f, height=18, state="disabled", wrap="word")
        self.log_box.pack(fill="both", expand=True)
        return f

    def log(self, text: str) -> None:
        self.msgs.put(("log", text))

    def _append_log(self, text: str) -> None:
        import time

        self.log_box.configure(state="normal")
        self.log_box.insert("end", time.strftime("%H:%M:%S  ") + text + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def toggle_receiver(self):
        if self.receiver and self.receiver.running:
            self.receiver.stop()
            self.receiver = None
            self.btn_start.configure(text="Iniciar recebimento")
            self.status.configure(text="Parado", foreground="#a33")
            self._append_log("Recebimento parado.")
            return
        rec = Receiver(self.log, on_file=lambda p, k: self.msgs.put(("file", p, k)))
        try:
            rec.start()
        except OSError as e:
            messagebox.showerror(TITLE, str(e))
            return
        self.receiver = rec
        self.btn_start.configure(text="Parar recebimento")
        self.status.configure(text="Aguardando o monitor...", foreground="#2a7")

    # ------------------------------------------------------------------
    # Aba 2: arquivos
    # ------------------------------------------------------------------
    def _build_files_tab(self, parent):
        f = ttk.Frame(parent, padding=12)
        top = ttk.Frame(f)
        top.pack(fill="x")
        ttk.Button(top, text="Abrir outro arquivo...", command=self.browse).pack(side="left")
        ttk.Button(top, text="Atualizar lista", command=self.refresh_files).pack(side="left", padx=6)

        body = ttk.Frame(f)
        body.pack(fill="both", expand=True, pady=8)
        left = ttk.Frame(body)
        left.pack(side="left", fill="y")
        ttk.Label(left, text="Arquivos recebidos:").pack(anchor="w")
        self.file_list = tk.Listbox(left, width=34, height=20)
        self.file_list.pack(fill="y", expand=True)
        self.file_list.bind("<<ListboxSelect>>", self._on_select)
        self.file_list.bind("<Double-Button-1>", self._on_select)

        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True, padx=(12, 0))
        self.info = tk.Text(right, height=16, state="disabled", wrap="word")
        self.info.pack(fill="both", expand=True)

        opts = ttk.Frame(right)
        opts.pack(fill="x", pady=6)
        ttk.Label(opts, text="Intervalo das tendências:").pack(side="left")
        self.res = tk.StringVar(value="1 minuto")
        ttk.Combobox(opts, textvariable=self.res, values=list(RESOLUTIONS), state="readonly", width=12).pack(side="left", padx=6)

        btns = ttk.Frame(right)
        btns.pack(fill="x")
        ttk.Button(btns, text="Exportar Excel", command=self.do_xlsx).pack(side="left")
        ttk.Button(btns, text="Exportar PDF", command=self.do_pdf).pack(side="left", padx=6)
        ttk.Button(btns, text="Exportar CSV", command=self.do_csv).pack(side="left")
        ttk.Button(btns, text="Diagnóstico", command=self.do_diag).pack(side="right")

        ecg = ttk.Frame(right)
        ecg.pack(fill="x", pady=(8, 0))
        ttk.Button(ecg, text="♥  Laudo de ECG (PDF)...", command=self.do_ecg).pack(side="left")
        ttk.Label(ecg, text="Traçado em papel milimetrado, FC e variabilidade", foreground="#555").pack(side="left", padx=8)
        return f

    def do_ecg(self):
        tf = self._need_file()
        if not tf:
            return
        from .ecg_dialog import EcgDialog

        EcgDialog(self, tf, on_export=lambda fn, path: self._run("gerar o laudo de ECG", fn, path))

    def refresh_files(self):
        folder = data_dir()
        self.file_list.delete(0, "end")
        self._files = []
        if os.path.isdir(folder):
            names = [n for n in os.listdir(folder) if not n.endswith(".parcial")]
            names.sort(key=lambda n: os.path.getmtime(os.path.join(folder, n)), reverse=True)
            for n in names:
                self._files.append(os.path.join(folder, n))
                self.file_list.insert("end", n)

    def browse(self):
        path = filedialog.askopenfilename(title="Escolha o arquivo do monitor", initialdir=data_dir())
        if path:
            self.load(path)

    def _on_select(self, _evt=None):
        sel = self.file_list.curselection()
        if sel:
            self.load(self._files[sel[0]])

    def load(self, path: str):
        try:
            tf = TrendFile(path)
        except (PdtsError, OSError) as e:
            self.current = None
            self._show_info(f"Não foi possível ler {os.path.basename(path)}:\n{e}\n\n"
                            "Use \"Gerar diagnóstico\" e envie o arquivo para análise.")
            self._failed_path = path
            return
        self.current = tf
        p = tf.patient
        lines = [f"Arquivo: {os.path.basename(path)}", ""]
        for k, v in p.as_rows():
            if v not in ("", None):
                lines.append(f"{k}: {v}")
        lines += [
            "",
            f"Com dados: {fmt_time(tf.data_start)} até {fmt_time(tf.data_end)}",
            f"Memória do monitor no arquivo: {fmt_time(tf.start_time)} até {fmt_time(tf.end_time)}",
            f"Registros (segundos): {tf.record_count}",
            "Parâmetros: " + ", ".join(x.label for x in tf.present_params()),
            "Ondas: " + (", ".join(
                x.label + ("" if tf.wave_has_signal(x.key) else " (linha reta, sem sinal)")
                for x in tf.present_waves()) or "nenhuma"),
            f"Medições de PNI: {len(tf.nibp_readings())}",
        ]
        if tf.warnings:
            lines += ["", "Avisos:"] + ["- " + w for w in tf.warnings]
        self._show_info("\n".join(lines))

    def _show_info(self, text: str):
        self.info.configure(state="normal")
        self.info.delete("1.0", "end")
        self.info.insert("end", text)
        self.info.configure(state="disabled")

    def _need_file(self) -> TrendFile | None:
        if not self.current:
            messagebox.showinfo(TITLE, "Escolha um arquivo na lista primeiro.")
        return self.current

    def _seconds(self) -> int:
        return RESOLUTIONS.get(self.res.get(), 60)

    def _base(self) -> str:
        return os.path.splitext(os.path.basename(self.current.path))[0]

    def _run(self, label: str, fn, done_path: str):
        self.config(cursor="watch")

        def work():
            try:
                fn()
                self.msgs.put(("done", label, done_path))
            except Exception as e:  # noqa: BLE001
                self.msgs.put(("error", f"Erro ao {label}: {e}"))

        threading.Thread(target=work, daemon=True).start()

    def do_xlsx(self):
        tf = self._need_file()
        if not tf:
            return
        path = filedialog.asksaveasfilename(defaultextension=".xlsx", initialfile=self._base() + ".xlsx",
                                            filetypes=[("Excel", "*.xlsx")])
        if path:
            self._run("exportar Excel", lambda: export_xlsx(tf, path, self._seconds()), path)

    def do_pdf(self):
        tf = self._need_file()
        if not tf:
            return
        path = filedialog.asksaveasfilename(defaultextension=".pdf", initialfile=self._base() + ".pdf",
                                            filetypes=[("PDF", "*.pdf")])
        if path:
            self._run("exportar PDF", lambda: export_pdf(tf, path, self._seconds()), path)

    def do_csv(self):
        tf = self._need_file()
        if not tf:
            return
        folder = filedialog.askdirectory(title="Escolha a pasta para salvar os CSV")
        if folder:
            self._run("exportar CSV", lambda: export_csv(tf, folder, self._seconds()), folder)

    def do_diag(self):
        path = getattr(self.current, "path", None) or getattr(self, "_failed_path", None)
        if not path:
            messagebox.showinfo(TITLE, "Escolha um arquivo na lista primeiro.")
            return
        out = filedialog.asksaveasfilename(defaultextension=".txt",
                                           initialfile=os.path.basename(path) + "_diagnostico.txt")
        if not out:
            return
        from .diagnostics import write_report

        self._run("gerar diagnóstico", lambda: write_report(path, out), out)

    # ------------------------------------------------------------------
    def _poll(self):
        try:
            while True:
                msg = self.msgs.get_nowait()
                kind = msg[0]
                if kind == "log":
                    self._append_log(msg[1])
                elif kind == "file":
                    self.refresh_files()
                    if msg[2] == "data":
                        if messagebox.askyesno(TITLE, "Novos dados recebidos do monitor. Abrir agora?"):
                            self.nb.select(1)
                            self.load(msg[1])
                elif kind == "done":
                    self.config(cursor="")
                    if messagebox.askyesno(TITLE, f"Pronto! Arquivo salvo em:\n{msg[2]}\n\nAbrir a pasta?"):
                        open_folder(msg[2] if os.path.isdir(msg[2]) else os.path.dirname(msg[2]))
                elif kind == "error":
                    self.config(cursor="")
                    messagebox.showerror(TITLE, msg[1])
        except queue.Empty:
            pass
        self.after(200, self._poll)

    def _on_close(self):
        if self.receiver:
            self.receiver.stop()
        self.destroy()


def main():
    App().mainloop()
