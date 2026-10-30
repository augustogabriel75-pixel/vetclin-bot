import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from fake_monitor import build_file, build_segment, synthetic_ecg  # noqa: E402

from vetmonitor.ecg_report import (  # noqa: E402
    EcgOptions,
    analyze_hrv,
    ecg_time_range,
    estimate_units_per_mv,
    export_ecg_report,
    load_ecg,
)
from vetmonitor.pdts_format import TrendFile  # noqa: E402

END = 1_761_740_000


@pytest.fixture(scope="module")
def cat(tmp_path_factory):
    d1, d2, beats = synthetic_ecg(seconds=64)
    seg = build_segment(END, 64, wave_mask=0x2 | 0x10 | 0x20, ecg={"ECG1": d1, "ECG2": d2})
    path = tmp_path_factory.mktemp("ecg") / "gata.dat"
    path.write_bytes(build_file([seg], name="Gatona", sex=1, weight=2))
    return TrendFile(str(path)), beats


def test_range(cat):
    tf, _ = cat
    assert ecg_time_range(tf) == (END - 63, END + 1)


def test_hr_detection(cat):
    tf, beats = cat
    data = load_ecg(tf, EcgOptions(duration=64))
    hrv = analyze_hrv(data)
    assert abs(len(hrv.r_index) - len(beats)) <= 2
    true_hr = 60 / np.diff(beats).mean()
    assert abs(hrv.hr_mean - true_hr) < 3


def test_six_leads(cat):
    tf, _ = cat
    data = load_ecg(tf, EcgOptions(derive_six=True, baseline_filter=False))
    assert list(data.leads) == ["D1", "D2", "D3", "aVR", "aVL", "aVF"]
    d1, d2 = data.leads["D1"], data.leads["D2"]
    assert np.allclose(data.leads["D3"], d2 - d1)
    assert np.allclose(data.leads["aVR"] + data.leads["aVL"] + data.leads["aVF"], 0, atol=1e-9)


def test_mv_scale(cat):
    tf, _ = cat
    data = load_ecg(tf, EcgOptions(units_per_mv=32, baseline_filter=False, channel_names={"ECG2": "D2"}))
    assert 0.8 < data.leads["D2"].max() < 1.2  # R de ~1 mV no gerador


def test_report_pdf(cat, tmp_path):
    tf, _ = cat
    out = export_ecg_report(tf, str(tmp_path / "ecg.pdf"), EcgOptions(derive_six=True, comments="Ritmo sinusal."))
    assert open(out, "rb").read(4) == b"%PDF"


def test_calibration_pulse(tmp_path):
    pulse = bytes(([128] * 50 + [160] * 50) * 5)  # 1 mV = 32 unidades, 250 amostras/s
    seg = build_segment(END, 2, wave_mask=0x2 | 0x10, ecg={"ECG1": pulse})
    p = tmp_path / "cal.dat"
    p.write_bytes(build_file([seg]))
    assert estimate_units_per_mv(TrendFile(str(p))) == 32


def test_no_ecg(tmp_path):
    seg = build_segment(END, 5, wave_mask=0x2)
    p = tmp_path / "sem.dat"
    p.write_bytes(build_file([seg]))
    tf = TrendFile(str(p))
    assert ecg_time_range(tf) is None
    with pytest.raises(ValueError):
        load_ecg(tf, EcgOptions())
