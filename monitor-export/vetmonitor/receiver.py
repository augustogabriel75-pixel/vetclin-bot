"""Recebe os arquivos que o monitor envia pela rede.

Funciona igual ao programa original:

* a cada 1 segundo o PC anuncia na rede (UDP broadcast, porta 5002) o nome do
  usuário e o IP: [tamanho total][tam. nome][tam. IP][nome][IP];
* o monitor se conecta por TCP na porta 5004 (dados) ou 5003 (relatório PDF)
  e envia: int32 tamanho total, int32 tamanho do nome, nome (QString do Qt),
  e em seguida o conteúdo do arquivo.

Os arquivos são salvos em Documentos/PDTS/data e Documentos/PDTS/report,
as mesmas pastas do programa original.
"""

from __future__ import annotations

import os
import re
import socket
import struct
import threading
import time
from typing import Callable, List, Optional

ANNOUNCE_PORT = 5002
PDF_PORT = 5003
DATA_PORT = 5004

Log = Callable[[str], None]


def documents_dir() -> str:
    home = os.path.expanduser("~")
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            # CSIDL_PERSONAL = 5 (Meus Documentos)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:
                return buf.value
        except Exception:
            pass
    for name in ("Documents", "Documentos"):
        p = os.path.join(home, name)
        if os.path.isdir(p):
            return p
    return home


def data_dir() -> str:
    return os.path.join(documents_dir(), "PDTS", "data")


def report_dir() -> str:
    return os.path.join(documents_dir(), "PDTS", "report")


def local_ipv4_addresses() -> List[str]:
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return sorted(ip for ip in ips if not ip.startswith("127."))


def announce_packet(user: str, ip: str) -> bytes:
    u = user.encode("utf-8")[:120]
    i = ip.encode("utf-8")[:120]
    return bytes([len(u) + len(i) + 3, len(u), len(i)]) + u + i


def user_name() -> str:
    return os.path.basename(os.path.expanduser("~").rstrip("\\/")) or "PC"


def decode_qstring(buf: bytes) -> str:
    """Decodifica um QString serializado pelo QDataStream (com tolerância)."""
    if len(buf) >= 4:
        n_be = struct.unpack(">I", buf[:4])[0]
        n_le = struct.unpack("<I", buf[:4])[0]
        body = buf[4:]
        if n_be == len(body) or (n_be <= len(body) and n_be % 2 == 0):
            return body[:n_be].decode("utf-16-be", errors="replace")
        if n_le <= len(body) and n_le % 2 == 0:
            return body[:n_le].decode("utf-16-le", errors="replace")
    # Sem prefixo: tenta texto puro
    for enc in ("utf-16-be", "utf-8", "latin-1"):
        try:
            return buf.decode(enc)
        except UnicodeDecodeError:
            continue
    return ""


_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_filename(name: str, default: str) -> str:
    name = name.replace("\\", "/").split("/")[-1].strip()
    name = _BAD.sub("_", name).strip(". ")
    return name or default


def unique_path(folder: str, name: str) -> str:
    path = os.path.join(folder, name)
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(name)
    i = 2
    while True:
        p = os.path.join(folder, f"{base} ({i}){ext}")
        if not os.path.exists(p):
            return p
        i += 1


def _recv_exact(conn: socket.socket, n: int) -> bytes:
    chunks = []
    got = 0
    while got < n:
        chunk = conn.recv(min(65536, n - got))
        if not chunk:
            break
        chunks.append(chunk)
        got += len(chunk)
    return b"".join(chunks)


def parse_transfer_header(head: bytes):
    """Retorna (tamanho_total, tamanho_do_nome, big_endian)."""
    for fmt, be in ((">ii", True), ("<ii", False)):
        total, name_len = struct.unpack(fmt, head)
        if 0 < name_len < 4096 and total >= 0:
            return total, name_len, be
    raise ValueError("Cabeçalho de transferência não reconhecido: " + head.hex())


class Receiver:
    """Servidor que fica escutando o monitor."""

    def __init__(self, log: Log, on_file: Optional[Callable[[str, str], None]] = None,
                 data_folder: Optional[str] = None, report_folder: Optional[str] = None,
                 data_port: int = DATA_PORT, pdf_port: int = PDF_PORT,
                 announce_port: int = ANNOUNCE_PORT, announce: bool = True):
        self.log = log
        self.on_file = on_file
        self.data_folder = data_folder or data_dir()
        self.report_folder = report_folder or report_dir()
        self.ports = {"data": data_port, "pdf": pdf_port}
        self.announce_port = announce_port
        self.announce_enabled = announce
        self._stop = threading.Event()
        self._threads: List[threading.Thread] = []
        self._servers: List[socket.socket] = []

    # -- ciclo de vida ---------------------------------------------------
    def start(self) -> None:
        self._stop.clear()
        os.makedirs(self.data_folder, exist_ok=True)
        os.makedirs(self.report_folder, exist_ok=True)
        for kind, port in self.ports.items():
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            if os.name != "nt":
                srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                srv.bind(("0.0.0.0", port))
            except OSError as e:
                srv.close()
                self.stop()
                raise OSError(
                    f"Não foi possível abrir a porta {port}. Feche o programa chinês (PDTS) "
                    f"se ele estiver aberto e tente de novo. Detalhe: {e}"
                ) from e
            srv.listen(100)
            srv.settimeout(0.5)
            self._servers.append(srv)
            t = threading.Thread(target=self._accept_loop, args=(srv, kind), daemon=True)
            t.start()
            self._threads.append(t)
        if self.announce_enabled:
            t = threading.Thread(target=self._announce_loop, daemon=True)
            t.start()
            self._threads.append(t)
        ips = ", ".join(local_ipv4_addresses()) or "desconhecido"
        self.log(f"Aguardando o monitor. IP deste computador: {ips}")

    def stop(self) -> None:
        self._stop.set()
        for s in self._servers:
            try:
                s.close()
            except OSError:
                pass
        self._servers.clear()
        for t in self._threads:
            t.join(timeout=2)
        self._threads.clear()

    @property
    def running(self) -> bool:
        return bool(self._servers) and not self._stop.is_set()

    # -- anúncio UDP -----------------------------------------------------
    def _announce_loop(self) -> None:
        user = user_name()
        warned = False
        while not self._stop.is_set():
            for ip in local_ipv4_addresses() or ["0.0.0.0"]:
                try:
                    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                    if ip != "0.0.0.0":
                        s.bind((ip, 0))
                    s.sendto(announce_packet(user, ip), ("255.255.255.255", self.announce_port))
                    s.close()
                except OSError as e:
                    if not warned:
                        self.log(f"Aviso: falha ao anunciar na rede ({e}).")
                        warned = True
            self._stop.wait(1.0)

    # -- TCP -------------------------------------------------------------
    def _accept_loop(self, srv: socket.socket, kind: str) -> None:
        while not self._stop.is_set():
            try:
                conn, addr = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle, args=(conn, addr, kind), daemon=True).start()

    def _handle(self, conn: socket.socket, addr, kind: str) -> None:
        folder = self.data_folder if kind == "data" else self.report_folder
        conn.settimeout(60)
        self.log(f"Monitor conectado ({addr[0]}).")
        try:
            # Um arquivo por conexão; depois a conexão é fechada (igual ao original).
            for _ in range(1):
                head = _recv_exact(conn, 8)
                if len(head) < 8:
                    self.log("Conexão encerrada antes de enviar um arquivo.")
                    break
                total, name_len, _ = parse_transfer_header(head)
                name_raw = _recv_exact(conn, name_len)
                default = time.strftime("monitor_%Y%m%d_%H%M%S") + (".pdf" if kind == "pdf" else ".dat")
                name = safe_filename(decode_qstring(name_raw), default)
                size = total - 8 - name_len
                if size < 0:
                    size = total
                path = unique_path(folder, name)
                got = 0
                with open(path + ".parcial", "wb") as fh:
                    while got < size:
                        chunk = conn.recv(min(65536, size - got))
                        if not chunk:
                            break
                        fh.write(chunk)
                        got += len(chunk)
                if got < size:
                    self.log(f"Arquivo {name} incompleto ({got} de {size} bytes). Salvo como .parcial")
                    break
                os.replace(path + ".parcial", path)
                self.log(f"Arquivo recebido: {os.path.basename(path)} ({got} bytes)")
                if self.on_file:
                    self.on_file(path, kind)
        except Exception as e:  # noqa: BLE001 - registrar qualquer falha para o usuário
            self.log(f"Erro ao receber arquivo: {e}")
        finally:
            try:
                conn.close()
            except OSError:
                pass
