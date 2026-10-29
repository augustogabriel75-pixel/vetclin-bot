"""Ponto de entrada.

Sem argumentos abre a janela. Com argumentos funciona pela linha de comando:

    python -m vetmonitor receber
    python -m vetmonitor exportar ARQUIVO --excel saida.xlsx --pdf saida.pdf --csv pasta
    python -m vetmonitor diagnostico ARQUIVO
"""

from __future__ import annotations

import argparse
import sys
import time


def cli(argv) -> int:
    from .exporters import RESOLUTIONS, export_csv, export_pdf, export_xlsx
    from .pdts_format import TrendFile

    ap = argparse.ArgumentParser(prog="vetmonitor")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("receber", help="Recebe arquivos do monitor pela rede")
    ex = sub.add_parser("exportar", help="Exporta um arquivo do monitor")
    ex.add_argument("arquivo")
    ex.add_argument("--excel")
    ex.add_argument("--pdf")
    ex.add_argument("--csv")
    ex.add_argument("--intervalo", default="1 minuto", choices=list(RESOLUTIONS))
    dg = sub.add_parser("diagnostico", help="Mostra a estrutura de um arquivo")
    dg.add_argument("arquivo")
    args = ap.parse_args(argv)

    if args.cmd == "receber":
        from .receiver import Receiver

        rec = Receiver(lambda m: print(m, flush=True))
        rec.start()
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            rec.stop()
        return 0
    if args.cmd == "diagnostico":
        from .diagnostics import report

        print(report(args.arquivo))
        return 0

    tf = TrendFile(args.arquivo)
    secs = RESOLUTIONS[args.intervalo]
    if args.excel:
        print("Excel:", export_xlsx(tf, args.excel, secs))
    if args.pdf:
        print("PDF:", export_pdf(tf, args.pdf, secs))
    if args.csv:
        for p in export_csv(tf, args.csv, secs):
            print("CSV:", p)
    return 0


def main() -> int:
    if len(sys.argv) > 1:
        return cli(sys.argv[1:])
    from .app import main as gui

    gui()
    return 0


if __name__ == "__main__":
    sys.exit(main())
