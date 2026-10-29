"""Ponto de entrada usado pelo PyInstaller para gerar o VetMonitorExport.exe."""
import sys

from vetmonitor.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
