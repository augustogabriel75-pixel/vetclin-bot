import os
import socket
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from fake_monitor import build_file, build_segment, hr_at, send_file  # noqa: E402

from vetmonitor.exporters import export_csv, export_pdf, export_xlsx  # noqa: E402
from vetmonitor.pdts_format import PdtsError, TrendFile  # noqa: E402
from vetmonitor.receiver import Receiver, announce_packet, parse_transfer_header  # noqa: E402

END = 1_761_740_000


def write(tmp_path, data, name="exame.dat"):
    p = tmp_path / name
    p.write_bytes(data)
    return str(p)


def test_patient_and_summary(tmp_path):
    tf = TrendFile(write(tmp_path, build_file(name="Thor", weight=8)))
    assert tf.patient.name == "Thor"
    assert tf.patient.weight_kg == 8
    assert tf.patient.sex_label == "Macho"
    assert tf.patient.department == "Centro cirúrgico"
    assert tf.patient.birthday == "2020-05-17"
    assert tf.record_count == 120
    assert tf.end_time == END
    assert tf.start_time == END - 119
    assert not tf.warnings


def test_trend_values_in_time_order(tmp_path):
    tf = TrendFile(write(tmp_path, build_file()))
    recs = tf.records()
    assert [r.time for r in recs] == list(range(END - 119, END + 1))
    hr = {r.time: r.values[0] for r in recs}
    assert all(hr[t] == hr_at(t) for t in hr)
    r = recs[0]
    assert r.values[8] == 97  # SpO2
    assert r.values[6] == 38.5  # Temp1
    assert r.values[2] == -0.12  # ST1
    assert r.values[3] is None  # ST2 inválido
    assert [p.key for p in tf.present_params()] == ["HR", "ST1", "RR", "Temp1", "SpO2", "PR"]
    assert tf.events() == [(END - 5, 7)]


@pytest.mark.parametrize("forward", [False, True])
def test_order_detected_from_nibp(tmp_path, forward):
    seg = build_segment(END, 120, nibp_at={END - 50: (130, 85, 100)}, forward=forward)
    tf = TrendFile(write(tmp_path, build_file([seg])))
    assert tf.order_used == ("forward" if forward else "reverse")
    hr = {r.time: r.values[0] for r in tf.records()}
    assert all(hr[t] == hr_at(t) for t in hr)
    nibp = tf.nibp_readings()
    assert [(n.time, n.sys, n.dia, n.mean) for n in nibp] == [(END - 50, 130, 85, 100)]


def test_multiple_segments(tmp_path):
    a = build_segment(END - 1000, 60)
    b = build_segment(END, 30)
    tf = TrendFile(write(tmp_path, build_file([a, b])))
    assert len(tf.segments) == 2
    assert tf.record_count == 90
    times = [r.time for r in tf.records()]
    assert times[0] == END - 1000 - 59 and times[-1] == END


def test_waves(tmp_path):
    tf = TrendFile(write(tmp_path, build_file()))
    assert [w.key for w in tf.present_waves()] == ["ECG1", "Resp", "SpO2"]
    rate, chunks = tf.wave("ECG1")
    assert rate == 250 and len(chunks) == 120
    assert chunks[0][0] == END - 119


def test_garbage_is_rejected(tmp_path):
    with pytest.raises(PdtsError):
        TrendFile(write(tmp_path, os.urandom(5000)))


def test_exports(tmp_path):
    tf = TrendFile(write(tmp_path, build_file()))
    xlsx = export_xlsx(tf, str(tmp_path / "out.xlsx"), 1)
    pdf = export_pdf(tf, str(tmp_path / "out.pdf"), 60)
    csvs = export_csv(tf, str(tmp_path / "csv"), 1)
    assert os.path.getsize(xlsx) > 1000
    assert open(pdf, "rb").read(4) == b"%PDF"
    names = sorted(os.path.basename(p) for p in csvs)
    assert "exame_tendencias.csv" in names and "exame_onda_ECG1.csv" in names
    from openpyxl import load_workbook

    wb = load_workbook(xlsx)
    assert wb.sheetnames[:3] == ["Paciente", "Tendências", "PNI"]
    assert wb["Tendências"].max_row == 121


def test_announce_packet():
    pkt = announce_packet("Augusto", "192.168.0.10")
    assert pkt[0] == len(pkt) and pkt[1] == 7 and pkt[2] == 12
    assert pkt[3:] == b"Augusto192.168.0.10"


def test_transfer_header_endianness():
    assert parse_transfer_header(bytes.fromhex("0000010000000010"))[:2] == (256, 16)
    assert parse_transfer_header(bytes.fromhex("0001000010000000"))[:2] == (256, 16)


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.mark.parametrize("big_endian", [True, False])
def test_receiver_saves_file(tmp_path, big_endian):
    got = []
    data_port, pdf_port = _free_port(), _free_port()
    rec = Receiver(lambda m: None, on_file=lambda p, k: got.append((p, k)),
                   data_folder=str(tmp_path / "data"), report_folder=str(tmp_path / "report"),
                   data_port=data_port, pdf_port=pdf_port, announce=False)
    rec.start()
    try:
        payload = build_file()
        send_file("127.0.0.1", data_port, "20261029_rex.dat", payload, big_endian)
        send_file("127.0.0.1", pdf_port, "laudo.pdf", b"%PDF-1.4 teste", big_endian)
        for _ in range(50):
            if len(got) == 2:
                break
            time.sleep(0.1)
    finally:
        rec.stop()
    paths = {k: p for p, k in got}
    assert open(paths["data"], "rb").read() == payload
    assert os.path.basename(paths["data"]) == "20261029_rex.dat"
    assert open(paths["pdf"], "rb").read() == b"%PDF-1.4 teste"
    assert TrendFile(paths["data"]).patient.name == "Rex"


def test_real_layout_header_and_flat_waves(tmp_path):
    """Imita a estrutura do primeiro exame real: cabeçalho + bloco de configuração e ondas retas."""
    import struct

    from fake_monitor import patient_header

    head = bytearray(patient_header(name="GATO", weight=4))
    head[0:12] = bytes.fromhex("98badcfe00000001") + struct.pack("<I", 0x15C)
    cfg = bytearray(0x19C)
    cfg[0:12] = bytes.fromhex("3254769800000001") + struct.pack("<I", 0x19C)
    head = bytes(head[:0x144]) + bytes(cfg)
    assert len(head) == 0x2E0
    seg = build_segment(END, 30, wave_mask=0x2 | 0x4 | 0x8 | 0x10 | 0x20,
                        ecg={"ECG1": b"\x80" * 30 * 250, "ECG2": b"\x80" * 30 * 250})
    path = write(tmp_path, head + seg)
    tf = TrendFile(path)
    assert tf.header_size == 0x2E0
    assert not tf.warnings
    assert tf.patient.name == "GATO" and tf.patient.weight_kg == 4
    assert tf.record_count == 30
    assert not tf.wave_has_signal("ECG1")
    from vetmonitor.ecg_report import EcgOptions, load_ecg

    with pytest.raises(ValueError, match="linha reta"):
        load_ecg(tf, EcgOptions())
