"""Leitor dos arquivos de tendência do monitor (formato "PDTS").

O formato foi reconstruído a partir do programa original "Animal Data Trend
System" (PDTS.exe). Resumo:

    [cabeçalho do paciente: 0x148 bytes]
    [bloco 1: registros ...][rodapé 40 bytes]
    [bloco 2: registros ...][rodapé 40 bytes]
    ...

Os blocos são encontrados de trás para frente: o último rodapé fica nos 40
bytes finais do arquivo e diz quantos bytes de dados vêm antes dele.

Cada registro corresponde a 1 segundo e é formado por sub-blocos, presentes ou
não conforme a máscara de ondas do rodapé:

    bit 0x0002  tendências: int32 evento + 26 x int16 (56 bytes)
    bit 0x0004  PNI (pressão não invasiva): 18 x int32 (72 bytes)
    bit 0x0008  n x 8076 bytes (conteúdo desconhecido, é pulado)
    bit 0x0010  ECG 1  (250 amostras/s, 1 byte cada)
    bit 0x0020  ECG 2  (250)
    bit 0x0040  ECG 3  (250)
    bit 0x0080  Resp   (125)
    bit 0x0100  SpO2 / pletismografia (125)
    bit 0x0200  PI 1 (pressão invasiva) (125)
    bit 0x0400  PI 2   (125)
    bit 0x0800  CO2    (100)
    bit 0x1000  AA     (100)
    bit 0x2000  EEG    (resto do registro)
"""

from __future__ import annotations

import datetime as _dt
import os
import struct
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

FOOTER_SIZE = 40
HEADER_SIZE_V1 = 0x148
HEADER_SIZE_OLD = 0x120

# ---------------------------------------------------------------------------
# Parâmetros numéricos (ordem usada pelo programa original)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ParamInfo:
    index: int
    key: str
    label: str
    unit: str
    scale: float  # valor real = bruto * scale
    invalid: int
    mask_bit: int


def _p(i, key, label, unit, scale, invalid, bit):
    return ParamInfo(i, key, label, unit, scale, invalid, bit)


# Posição fixa de cada valor dentro dos 26 gravados em cada registro.
# Conferido com um exame real (04/11/2026): a posição 4 é o ST3 (-10000 =
# sem dado), e por isso FR, temperaturas, SpO2 e pulso vêm uma casa depois
# do que a tabela do programa original sugeria.
PARAMS: List[ParamInfo] = [
    _p(0, "HR", "FC (HR)", "bpm", 1, -100, 0x1),
    _p(1, "PVCs", "ESV (PVCs)", "/min", 1, -100, 0x2),
    _p(2, "ST1", "ST1", "mV", 0.01, -10000, 0x4),
    _p(3, "ST2", "ST2", "mV", 0.01, -10000, 0x8),
    _p(4, "ST3", "ST3", "mV", 0.01, -10000, 0x8),
    _p(5, "RR", "FR (RR)", "rpm", 1, -100, 0x10),
    _p(6, "Temp1", "Temp1", "°C", 0.1, -100, 0x20),
    _p(7, "Temp2", "Temp2", "°C", 0.1, -100, 0x40),
    _p(8, "SpO2", "SpO2", "%", 1, -100, 0x80),
    _p(9, "PR", "Pulso (PR)", "bpm", 1, -100, 0x100),
    _p(10, "IBP1_SYS", "PI1 Sist", "mmHg", 1, -100, 0x200),
    _p(11, "IBP1_DIA", "PI1 Diast", "mmHg", 1, -100, 0x200),
    _p(12, "IBP1_MEAN", "PI1 Média", "mmHg", 1, -100, 0x200),
    _p(13, "IBP2_SYS", "PI2 Sist", "mmHg", 1, -100, 0x400),
    _p(14, "IBP2_DIA", "PI2 Diast", "mmHg", 1, -100, 0x400),
    _p(15, "IBP2_MEAN", "PI2 Média", "mmHg", 1, -100, 0x400),
    _p(16, "EtCO2", "EtCO2", "", 1, -100, 0x1000),
    _p(17, "FiCO2", "FiCO2", "", 1, -100, 0x1000),
    _p(18, "AwRR", "AwRR", "rpm", 1, -100, 0x2000),
    _p(19, "X20", "Parâmetro 20 (?)", "", 1, -100, 0x4000),
    _p(20, "X21", "Parâmetro 21 (?)", "", 1, -100, 0x8000),
    _p(21, "X22", "Parâmetro 22 (?)", "", 1, -100, 0x10000),
    _p(22, "X23", "Parâmetro 23 (?)", "", 1, -100, 0x20000),
    _p(23, "X24", "Parâmetro 24 (?)", "", 1, -100, 0x40000),
    _p(24, "X25", "Parâmetro 25 (?)", "", 1, -100, 0x80000),
    _p(25, "X26", "Parâmetro 26 (?)", "", 1, -100, 0x100000),
]
TREND_VALUES_PER_RECORD = 26
TREND_PARAMS = PARAMS

# ---------------------------------------------------------------------------
# Ondas
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WaveInfo:
    wave_id: int
    key: str
    label: str
    mask_bit: int
    rate: int  # amostras por segundo (= bytes por registro); 0 = resto


WAVES: List[WaveInfo] = [
    WaveInfo(1, "ECG1", "ECG 1", 0x10, 250),
    WaveInfo(2, "ECG2", "ECG 2", 0x20, 250),
    WaveInfo(3, "ECG3", "ECG 3", 0x40, 250),
    WaveInfo(9, "Resp", "Respiração", 0x80, 125),
    WaveInfo(8, "SpO2", "Pletismografia (SpO2)", 0x100, 125),
    WaveInfo(10, "IBP1", "PI 1", 0x200, 125),
    WaveInfo(11, "IBP2", "PI 2", 0x400, 125),
    WaveInfo(12, "CO2", "CO2", 0x800, 100),
    WaveInfo(15, "AA", "AA", 0x1000, 100),
    WaveInfo(16, "EEG", "EEG", 0x2000, 0),
]

TREND_BLOCK_SIZE = 56
NIBP_BLOCK_SIZE = 72
MULTI_BLOCK_SIZE = 0x1F8C
MULTI_HEADER_SIZE = 12  # visto no exame real: 12 bytes antes das ondas quando n = 0

SEX_LABELS = {0: "Macho", 1: "Fêmea"}
PATIENT_TYPE_LABELS = {0: "Adulto", 1: "Pediátrico", 2: "Neonatal"}
BLOOD_LABELS = {0: "A", 1: "B", 2: "AB", 3: "O"}


class PdtsError(Exception):
    """Arquivo não reconhecido ou corrompido."""


# ---------------------------------------------------------------------------
# Estruturas
# ---------------------------------------------------------------------------


@dataclass
class Patient:
    name: str = ""
    sex: Optional[int] = None
    medical_no: str = ""
    bed: Optional[int] = None
    birthday: Optional[str] = None
    height_cm: Optional[int] = None
    weight_kg: Optional[int] = None
    doctor: str = ""
    blood_type: Optional[int] = None
    admit_date: Optional[str] = None
    patient_type: Optional[int] = None
    department: str = ""

    @property
    def sex_label(self) -> str:
        return SEX_LABELS.get(self.sex, "" if self.sex is None else str(self.sex))

    @property
    def patient_type_label(self) -> str:
        if self.patient_type is None:
            return ""
        return PATIENT_TYPE_LABELS.get(self.patient_type, str(self.patient_type))

    @property
    def blood_label(self) -> str:
        if self.blood_type is None:
            return ""
        return BLOOD_LABELS.get(self.blood_type, "")

    def as_rows(self) -> List[tuple]:
        return [
            ("Nome", self.name),
            ("Sexo", self.sex_label),
            ("Tipo", self.patient_type_label),
            ("Nº prontuário", self.medical_no),
            ("Leito", "" if self.bed is None else self.bed),
            ("Nascimento", self.birthday or ""),
            ("Altura (cm)", "" if not self.height_cm else self.height_cm),
            ("Peso (kg)", "" if not self.weight_kg else self.weight_kg),
            ("Veterinário", self.doctor),
            ("Tipo sanguíneo", self.blood_label),
            ("Data de admissão", self.admit_date or ""),
            ("Setor", self.department),
        ]


@dataclass
class Footer:
    offset: int  # posição do rodapé no arquivo
    version: int
    data_bytes: int
    count: int
    wave_mask: int
    param_mask: int
    unknown_14: int
    end_time: int
    multi_count: int
    unknown_24: int

    @property
    def record_size(self) -> int:
        return self.data_bytes // self.count if self.count else 0

    @property
    def data_start(self) -> int:
        return self.offset - self.data_bytes


@dataclass
class NibpReading:
    time: int
    sys: Optional[int]
    dia: Optional[int]
    mean: Optional[int]
    raw: tuple = ()


@dataclass
class Segment:
    footer: Footer
    layout: Dict[str, int]  # nome do sub-bloco -> deslocamento no registro
    sizes: Dict[str, int]
    compact_index: List[Optional[int]]  # índice do parâmetro -> posição no registro
    record_times: List[int] = field(default_factory=list)  # por registro (ordem do arquivo)


@dataclass
class Record:
    time: int
    event: int
    values: List[Optional[float]]  # 26 valores já convertidos (None = sem dado)
    segment: int
    index: int  # posição do registro dentro do bloco (ordem do arquivo)


# ---------------------------------------------------------------------------
# Funções auxiliares
# ---------------------------------------------------------------------------


def _utf16(buf: bytes) -> str:
    text = buf.decode("utf-16-le", errors="replace")
    end = text.find("\x00")
    if end >= 0:
        text = text[:end]
    return text.strip()


def _date(buf: bytes, off: int) -> Optional[str]:
    y, m, d = struct.unpack_from("<3H", buf, off)
    if y == 0 and m == 0 and d == 0:
        return None
    return f"{y:04d}-{m:02d}-{d:02d}"


def parse_patient(buf: bytes) -> Patient:
    if len(buf) < HEADER_SIZE_V1:
        buf = buf + b"\x00" * (HEADER_SIZE_V1 - len(buf))
    u16 = lambda off: struct.unpack_from("<H", buf, off)[0]
    return Patient(
        bed=u16(0x0C),
        name=_utf16(buf[0x0E:0x4E]),
        sex=u16(0x4E),
        medical_no=_utf16(buf[0x50:0x90]),
        birthday=_date(buf, 0x90),
        height_cm=u16(0x96),
        weight_kg=u16(0x98),
        doctor=_utf16(buf[0x9A:0xDA]),
        blood_type=u16(0xDA),
        admit_date=_date(buf, 0xDC),
        patient_type=u16(0xE2),
        department=_utf16(buf[0xE4:0x124]),
    )


def parse_footer(buf: bytes, offset: int) -> Footer:
    (version, data_bytes, count, wave_mask, param_mask, unk14, end_time) = struct.unpack_from(
        "<iIIIIIq", buf, 0
    )
    multi = buf[0x20]
    unk24 = struct.unpack_from("<I", buf, 0x24)[0]
    return Footer(offset, version, data_bytes, count, wave_mask, param_mask, unk14, end_time, multi, unk24)


def record_layout(footer: Footer):
    """Calcula onde fica cada sub-bloco dentro de um registro."""
    mask = footer.wave_mask
    layout: Dict[str, int] = {}
    sizes: Dict[str, int] = {}
    off = 0
    if mask & 0x2:
        layout["trend"], sizes["trend"] = off, TREND_BLOCK_SIZE
        off += TREND_BLOCK_SIZE
    if mask & 0x4:
        layout["nibp"], sizes["nibp"] = off, NIBP_BLOCK_SIZE
        off += NIBP_BLOCK_SIZE
    if mask & 0x8:
        size = MULTI_HEADER_SIZE + footer.multi_count * MULTI_BLOCK_SIZE
        layout["multi"], sizes["multi"] = off, size
        off += size
    rec = footer.record_size
    for w in WAVES:
        if mask & w.mask_bit:
            size = w.rate if w.rate else max(0, rec - off)
            if not w.rate and size == 0:
                continue
            layout[w.key], sizes[w.key] = off, size
            off += size
    return layout, sizes, off


def compact_indexes(param_mask: int) -> List[Optional[int]]:
    """Posição de cada parâmetro dentro dos 26 valores gravados (posições fixas)."""
    return [p.index for p in PARAMS]


INVALID_MARKERS = (-100, -10000)


def _scaled(p: ParamInfo, raw: int) -> Optional[float]:
    if raw == p.invalid or raw in INVALID_MARKERS:
        return None
    if p.scale == 1:
        return raw
    return round(raw * p.scale, 3)


# ---------------------------------------------------------------------------
# Arquivo
# ---------------------------------------------------------------------------


class TrendFile:
    """Arquivo de tendência aberto na memória."""

    def __init__(self, path: str, order: str = "auto"):
        """order: "auto", "reverse" (como o programa original) ou "forward"."""
        self.path = path
        with open(path, "rb") as fh:
            self.data = fh.read()
        self.warnings: List[str] = []
        self.segments: List[Segment] = []
        self.order_used = ""
        self._present = None
        self._records = None
        self._parse(order)

    # -- leitura --------------------------------------------------------
    def _parse(self, order: str) -> None:
        data = self.data
        size = len(data)
        if size <= FOOTER_SIZE + HEADER_SIZE_OLD:
            raise PdtsError("Arquivo pequeno demais para ser um arquivo do monitor.")

        last = parse_footer(data[size - FOOTER_SIZE :], size - FOOTER_SIZE)
        self.version = last.version
        header_size = HEADER_SIZE_V1 if last.version == 1 else HEADER_SIZE_OLD
        if last.version != 1:
            self.warnings.append(
                f"Versão do arquivo = {last.version} (esperado 1). Os dados podem sair incorretos."
            )
        # Arquivos reais: cabeçalho do paciente seguido de um bloco de configuração
        # (marca 0x98765432 em 0x144, depois versão e tamanho). Os dados começam depois dele.
        if size > 0x150 and data[0x144:0x148] == b"\x32\x54\x76\x98":
            cfg_size = struct.unpack_from("<I", data, 0x14C)[0]
            if 0 < cfg_size < 0x10000:
                header_size = 0x144 + cfg_size
        self.header_size = header_size
        self.patient = parse_patient(data[:HEADER_SIZE_V1])
        self.data_time = last.end_time

        footers: List[Footer] = []
        pos = size - FOOTER_SIZE
        while pos >= header_size:
            f = parse_footer(data[pos : pos + FOOTER_SIZE], pos)
            if f.count == 0 or f.data_bytes == 0 or f.data_bytes % f.count:
                if footers and pos < header_size + FOOTER_SIZE:
                    break  # chegou no cabeçalho
                if not footers:
                    raise PdtsError("Rodapé inválido no fim do arquivo: formato não reconhecido.")
                self.warnings.append(f"Rodapé inválido na posição {pos}; leitura interrompida.")
                break
            if f.data_start < header_size:
                self.warnings.append(f"Bloco na posição {pos} ultrapassa o cabeçalho; ignorado.")
                break
            footers.append(f)
            pos = f.data_start - FOOTER_SIZE
        footers.reverse()
        gap = footers[0].data_start - header_size
        if gap:
            self.warnings.append(f"{gap} bytes não identificados entre o cabeçalho e os dados.")

        for f in footers:
            layout, sizes, used = record_layout(f)
            if used > f.record_size:
                self.warnings.append(
                    f"Bloco em {f.offset}: tamanho do registro ({f.record_size}) menor que o esperado ({used})."
                )
            self.segments.append(Segment(f, layout, sizes, compact_indexes(f.param_mask)))

        self._assign_times(order)

    def _times_for(self, order: str) -> List[List[int]]:
        """Hora (Unix) de cada registro, na ordem física do arquivo."""
        out = []
        segs = self.segments
        all_same = len({s.footer.end_time for s in segs}) == 1
        if order == "reverse" and all_same and len(segs) > 1:
            # Igual ao programa original: os blocos formam uma linha do tempo
            # contínua que termina no horário do rodapé.
            end = segs[-1].footer.end_time
            acc = 0
            for s in segs:
                n = s.footer.count
                seg_end = end - acc
                out.append([seg_end - j for j in range(n)])
                acc += n
            return out
        for s in segs:
            n, end = s.footer.count, s.footer.end_time
            if order == "reverse":
                out.append([end - j for j in range(n)])
            else:
                out.append([end - (n - 1 - j) for j in range(n)])
        return out

    def _assign_times(self, order: str) -> None:
        if order == "auto":
            order = self._detect_order()
        self.order_used = order
        for seg, times in zip(self.segments, self._times_for(order)):
            seg.record_times = times

    def _detect_order(self) -> str:
        """Usa os horários das medições de PNI para descobrir a ordem dos registros."""
        scores = {}
        for order in ("reverse", "forward"):
            times = self._times_for(order)
            errs = []
            for seg, ts in zip(self.segments, times):
                if "nibp" not in seg.layout:
                    continue
                seen = set()
                pairs = sorted(
                    (t, self._nibp_raw(seg, j)) for j, t in enumerate(ts)
                )
                for t, raw in pairs:
                    if raw is None or raw[1] == 0 or raw[1] in seen:
                        continue
                    seen.add(raw[1])
                    errs.append(abs(t - raw[1]))
            if errs:
                errs.sort()
                scores[order] = errs[len(errs) // 2]
        if len(scores) == 2 and scores["forward"] < scores["reverse"]:
            return "forward"
        return "reverse"

    # -- acesso aos dados ----------------------------------------------
    def _record_offset(self, seg: Segment, j: int) -> int:
        return seg.footer.data_start + j * seg.footer.record_size

    def _nibp_raw(self, seg: Segment, j: int):
        off = seg.layout.get("nibp")
        if off is None:
            return None
        start = self._record_offset(seg, j) + off
        return struct.unpack_from("<18i", self.data, start)

    @property
    def record_count(self) -> int:
        return sum(s.footer.count for s in self.segments)

    @property
    def start_time(self) -> Optional[int]:
        ts = [t for s in self.segments for t in s.record_times]
        return min(ts) if ts else None

    @property
    def end_time(self) -> Optional[int]:
        ts = [t for s in self.segments for t in s.record_times]
        return max(ts) if ts else None

    @property
    def data_start(self) -> Optional[int]:
        """Primeiro segundo com algum valor (o arquivo traz as 12 h da memória do monitor)."""
        rs = [r for r in self.records() if any(v is not None for v in r.values)]
        return rs[0].time if rs else self.start_time

    @property
    def data_end(self) -> Optional[int]:
        rs = [r for r in reversed(self.records()) if any(v is not None for v in r.values)]
        return rs[0].time if rs else self.end_time

    def present_params(self) -> List[ParamInfo]:
        """Parâmetros com pelo menos um valor válido no arquivo."""
        if self._present is None:
            seen = set()
            for r in self.records():
                for i, v in enumerate(r.values):
                    if v is not None:
                        seen.add(i)
            self._present = [p for p in TREND_PARAMS if p.index in seen]
        return self._present

    def wave_has_signal(self, key: str) -> bool:
        """False quando a onda está gravada só como linha reta (todas as amostras iguais)."""
        _, chunks = self.wave(key)
        first = None
        for _, buf in chunks:
            if buf:
                if first is None:
                    first = buf[0]
                if buf.count(first) != len(buf):
                    return True
        return False

    def present_waves(self) -> List[WaveInfo]:
        keys = {k for s in self.segments for k in s.layout}
        return [w for w in WAVES if w.key in keys]

    def records(self) -> List[Record]:
        """Todos os registros de tendência em ordem cronológica."""
        if self._records is not None:
            return self._records
        out: List[Record] = []
        for si, seg in enumerate(self.segments):
            off = seg.layout.get("trend")
            if off is None:
                continue
            for j, t in enumerate(seg.record_times):
                start = self._record_offset(seg, j) + off
                event = struct.unpack_from("<i", self.data, start)[0]
                raw = struct.unpack_from("<26h", self.data, start + 4)
                vals: List[Optional[float]] = []
                for p in TREND_PARAMS:
                    ci = seg.compact_index[p.index]
                    if ci is None or ci >= TREND_VALUES_PER_RECORD:
                        vals.append(None)
                    else:
                        vals.append(_scaled(p, raw[ci]))
                out.append(Record(t, event, vals, si, j))
        out.sort(key=lambda r: (r.time, r.segment, r.index))
        self._records = out
        return out

    def nibp_readings(self) -> List[NibpReading]:
        """Medições de PNI (cada medição aparece uma vez)."""
        found: Dict[int, NibpReading] = {}
        for seg in self.segments:
            if "nibp" not in seg.layout:
                continue
            for j in range(seg.footer.count):
                raw = self._nibp_raw(seg, j)
                if not raw or raw[1] == 0 or raw[1] in found:
                    continue
                vals = [v for v in raw[2:5] if v != -100]
                if not vals:
                    continue
                # Ordena: maior = sistólica, menor = diastólica, meio = média.
                ordered = sorted(raw[2:5])
                sys_, mean, dia = ordered[2], ordered[1], ordered[0]
                fix = lambda v: None if v == -100 else v
                found[raw[1]] = NibpReading(raw[1], fix(sys_), fix(dia), fix(mean), raw)
        return [found[k] for k in sorted(found)]

    def wave(self, key: str):
        """Amostras de uma onda em ordem cronológica: (rate, [(tempo_inicial, bytes)])."""
        chunks = []
        rate = 0
        for seg in self.segments:
            off = seg.layout.get(key)
            if off is None:
                continue
            size = seg.sizes[key]
            rate = size
            for j, t in enumerate(seg.record_times):
                start = self._record_offset(seg, j) + off
                chunks.append((t, self.data[start : start + size]))
        chunks.sort(key=lambda c: c[0])
        return rate, chunks

    def events(self) -> List[tuple]:
        return [(r.time, r.event) for r in self.records() if r.event]

    # -- diagnóstico ---------------------------------------------------
    def describe(self) -> str:
        lines = [
            f"Arquivo: {os.path.basename(self.path)}",
            f"Tamanho: {len(self.data)} bytes",
            f"Versão: {self.version}",
            f"Ordem dos registros usada: {self.order_used}",
            f"Blocos: {len(self.segments)}  Registros: {self.record_count}",
        ]
        if self.start_time is not None:
            lines.append(f"Período: {fmt_time(self.start_time)} até {fmt_time(self.end_time)}")
        for i, s in enumerate(self.segments):
            f = s.footer
            lines.append(
                f"  bloco {i}: pos={f.offset} dados={f.data_bytes} registros={f.count} "
                f"tam_registro={f.record_size} ondas=0x{f.wave_mask:x} params=0x{f.param_mask:x} "
                f"fim={f.end_time} ({fmt_time(f.end_time)}) n={f.multi_count} "
                f"u14=0x{f.unknown_14:x} u24=0x{f.unknown_24:x}"
            )
            lines.append(f"     sub-blocos: {s.layout}")
        lines.append("Parâmetros: " + ", ".join(p.key for p in self.present_params()))
        lines.append("Ondas: " + ", ".join(w.key for w in self.present_waves()))
        for w in self.warnings:
            lines.append("AVISO: " + w)
        return "\n".join(lines)


def fmt_time(t: Optional[int], fmt: str = "%d/%m/%Y %H:%M:%S") -> str:
    if t is None:
        return ""
    try:
        return _dt.datetime.fromtimestamp(t).strftime(fmt)
    except (OverflowError, OSError, ValueError):
        return str(t)


def average_records(records: Sequence[Record], seconds: int) -> List[tuple]:
    """Agrupa os registros em janelas (média de cada parâmetro), como a tabela do original."""
    if seconds <= 1:
        return [(r.time, r.event, list(r.values)) for r in records]
    out = []
    bucket: List[Record] = []
    bucket_start = None
    for r in records:
        b = r.time - (r.time % seconds)
        if bucket_start is None:
            bucket_start = b
        if b != bucket_start:
            out.append(_avg(bucket_start, bucket))
            bucket, bucket_start = [], b
        bucket.append(r)
    if bucket:
        out.append(_avg(bucket_start, bucket))
    return out


def _avg(t: int, rs: Sequence[Record]):
    n = len(rs[0].values)
    vals: List[Optional[float]] = []
    for i in range(n):
        xs = [r.values[i] for r in rs if r.values[i] is not None]
        vals.append(round(sum(xs) / len(xs), 2) if xs else None)
    event = next((r.event for r in rs if r.event), 0)
    return (t, event, vals)
