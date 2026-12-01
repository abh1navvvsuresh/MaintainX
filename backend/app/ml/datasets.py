"""Dataset registry: download, verify, version and load the public benchmarks.

Each downloaded archive is recorded in data/manifest.json with its SHA-256, which is the
dataset version logged with every training run.
"""

from __future__ import annotations

import hashlib
import io
import json
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from app.core.config import BACKEND_DIR

DATA_DIR = BACKEND_DIR / "data"
RAW_DIR = DATA_DIR / "raw"
MANIFEST = DATA_DIR / "manifest.json"


@dataclass(frozen=True)
class DatasetSpec:
    key: str
    title: str
    url: str
    filename: str
    publisher: str


CMAPSS = DatasetSpec(
    key="cmapss",
    title="NASA C-MAPSS Turbofan Engine Degradation Simulation",
    url="https://phm-datasets.s3.amazonaws.com/NASA/6.+Turbofan+Engine+Degradation+Simulation+Data+Set.zip",
    filename="cmapss.zip",
    publisher="NASA Prognostics Center of Excellence",
)
AI4I = DatasetSpec(
    key="ai4i",
    title="AI4I 2020 Predictive Maintenance Dataset",
    url="https://archive.ics.uci.edu/static/public/601/ai4i+2020+predictive+maintenance+dataset.zip",
    filename="ai4i2020.zip",
    publisher="UCI Machine Learning Repository",
)
# The Microsoft Azure Predictive Maintenance dataset is distributed through Kaggle and
# needs an account, so it is not downloaded automatically. Place the CSV files in
# data/raw/azure_pdm/ to enable it (loader planned alongside the Phase 6 analytics).
SPECS = {spec.key: spec for spec in (CMAPSS, AI4I)}

CMAPSS_COLUMNS = ["unit", "cycle", "setting1", "setting2", "setting3"] + [f"s{i}" for i in range(1, 22)]
CMAPSS_SENSOR_NAMES = {
    "s1": "Fan inlet temperature", "s2": "LPC outlet temperature", "s3": "HPC outlet temperature",
    "s4": "LPT outlet temperature", "s5": "Fan inlet pressure", "s6": "Bypass-duct pressure",
    "s7": "HPC outlet pressure", "s8": "Physical fan speed", "s9": "Physical core speed",
    "s10": "Engine pressure ratio", "s11": "HPC outlet static pressure", "s12": "Fuel flow / Ps30 ratio",
    "s13": "Corrected fan speed", "s14": "Corrected core speed", "s15": "Bypass ratio",
    "s16": "Burner fuel-air ratio", "s17": "Bleed enthalpy", "s18": "Demanded fan speed",
    "s19": "Demanded corrected fan speed", "s20": "HPT coolant bleed", "s21": "LPT coolant bleed",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_manifest() -> dict:
    return json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}


def ensure_downloaded(spec: DatasetSpec) -> Path:
    """Download the archive once and record its checksum. Returns the local path."""
    path = RAW_DIR / spec.filename
    manifest = _read_manifest()
    if path.exists() and spec.key in manifest:
        return path
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {spec.title} from {spec.publisher} ...")
    request = urllib.request.Request(spec.url, headers={"User-Agent": "maintainx-dataset-fetch"})
    with urllib.request.urlopen(request, timeout=120) as response, path.open("wb") as out:
        while block := response.read(1 << 20):
            out.write(block)
    manifest[spec.key] = {
        "title": spec.title,
        "publisher": spec.publisher,
        "url": spec.url,
        "sha256": _sha256(path),
        "bytes": path.stat().st_size,
        "downloaded_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    MANIFEST.write_text(json.dumps(manifest, indent=2))
    return path


def dataset_version(key: str) -> str:
    """Short content hash identifying the exact archive a model was trained on."""
    return _read_manifest()[key]["sha256"][:12]


def _find_member(archive: zipfile.ZipFile, basename: str) -> bytes:
    """Read a file by base name, descending into nested zip archives."""
    for name in archive.namelist():
        if name.rsplit("/", 1)[-1] == basename:
            return archive.read(name)
    for name in archive.namelist():
        if name.lower().endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(archive.read(name))) as nested:
                try:
                    return _find_member(nested, basename)
                except FileNotFoundError:
                    continue
    raise FileNotFoundError(basename)


def _validate(frame: pd.DataFrame, name: str, expected_columns: int) -> None:
    if frame.shape[1] != expected_columns:
        raise ValueError(f"{name}: expected {expected_columns} columns, found {frame.shape[1]}")
    if frame.isna().any().any():
        raise ValueError(f"{name}: contains missing values")
    if len(frame) == 0:
        raise ValueError(f"{name}: is empty")


def load_cmapss(subset: str = "FD001") -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    """Return (train, test, test_rul). test_rul is indexed by unit: the true remaining
    cycles after each test unit's last recorded cycle."""
    with zipfile.ZipFile(ensure_downloaded(CMAPSS)) as archive:
        frames = []
        for part in ("train", "test"):
            raw = _find_member(archive, f"{part}_{subset}.txt")
            frame = pd.read_csv(io.BytesIO(raw), sep=r"\s+", header=None, names=CMAPSS_COLUMNS)
            _validate(frame, f"{part}_{subset}", len(CMAPSS_COLUMNS))
            if not (frame.groupby("unit")["cycle"].diff().dropna() == 1).all():
                raise ValueError(f"{part}_{subset}: cycles are not consecutive within units")
            frames.append(frame)
        rul = pd.read_csv(io.BytesIO(_find_member(archive, f"RUL_{subset}.txt")), sep=r"\s+", header=None)[0]
    train, test = frames
    rul.index = pd.Index(sorted(test["unit"].unique()), name="unit")
    if len(rul) != test["unit"].nunique():
        raise ValueError("RUL file does not match the number of test units")
    return train, test, rul.rename("rul")


AI4I_FAILURE_COLUMNS = {"TWF": "tool_wear", "HDF": "heat_dissipation", "PWF": "power", "OSF": "overstrain"}


def load_ai4i() -> pd.DataFrame:
    with zipfile.ZipFile(ensure_downloaded(AI4I)) as archive:
        frame = pd.read_csv(io.BytesIO(_find_member(archive, "ai4i2020.csv")))
    _validate(frame, "ai4i2020", 14)
    return frame.rename(
        columns={
            "Type": "quality",
            "Air temperature [K]": "air_temp_k",
            "Process temperature [K]": "process_temp_k",
            "Rotational speed [rpm]": "speed_rpm",
            "Torque [Nm]": "torque_nm",
            "Tool wear [min]": "tool_wear_min",
            "Machine failure": "machine_failure",
        }
    )
