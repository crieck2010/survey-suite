"""SurveySuite project model: the ``.sproj`` manifest.

A project ties the whole field-to-finish chain together:

    Emlid CSVs -> .sfield.json job -> weights.json -> .sadj.json
      + justification report -> parcel.json / style.json
      -> GeoTIFF basemap -> plat/plan/map PDF + manifest

All artifact paths are stored *relative to the project directory* so a
project folder is portable (zip it, move it, open it on another machine).

This module is Tk-free and fully testable.
"""
from __future__ import annotations

import datetime
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

FORMAT = "survey-suite/project"
SCHEMA_VERSION = 1

RECENT_FILE = os.path.join(os.path.expanduser("~"), ".survey-suite",
                           "recent.json")
MAX_RECENT = 12


def _utcnow() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(
        timespec="seconds")


@dataclass
class SurveyProject:
    """In-memory project; call :meth:`save` to persist the manifest."""
    name: str
    root: str                      # absolute project directory
    crs: str = ""
    csv_files: list = field(default_factory=list)
    job_path: str | None = None            # .sfield.json
    weights_path: str | None = None        # weights.json
    sadj_path: str | None = None           # .sadj.json
    report_path: str | None = None         # justification report.md
    adjusted_job_path: str | None = None   # .adjusted.sfield.json
    parcel_path: str | None = None         # parcel.json
    style_path: str | None = None          # style.json
    basemap_path: str | None = None        # GeoTIFF orthomosaic
    basemap_overviews_built: bool = False
    figures_path: str | None = None        # figures.json (survey-linework)
    codeset_source: str = "preset:emlid"   # "preset:emlid"|"preset:civil3d"|path
    keys_path: str | None = None           # description-keys JSON (None=builtin)
    prefixes_path: str | None = None       # figure-prefixes JSON (None=builtin)
    figures_strict: bool = True            # refuse flagged linework in Draft
    figures_in_draft: bool = False         # include figures in the plat PDF
    surveyor_name: str = ""
    surveyor_license: str = ""
    surveyor_state: str = ""
    firm: str = ""
    client: str = ""
    deliverables: list = field(default_factory=list)  # manifest dicts
    created_utc: str = ""
    modified_utc: str = ""

    # -- paths ---------------------------------------------------------
    @property
    def sproj_path(self) -> str:
        return os.path.join(self.root, f"{self.name}.sproj")

    def resolve(self, rel: str | None) -> str | None:
        """Absolute path for a project-relative artifact path."""
        if not rel:
            return None
        p = os.path.join(self.root, rel)
        return os.path.normpath(p)

    def relpath(self, abs_path: str) -> str:
        """Store an absolute path as project-relative (portability)."""
        return os.path.relpath(os.path.abspath(abs_path),
                               os.path.abspath(self.root))

    def set_artifact(self, attr: str, abs_path: str | None) -> None:
        setattr(self, attr, self.relpath(abs_path) if abs_path else None)
        self.touch()

    def artifact_exists(self, attr: str) -> bool:
        rel = getattr(self, attr)
        if not rel:
            return False
        return os.path.isfile(self.resolve(rel))

    def touch(self) -> None:
        self.modified_utc = _utcnow()

    # -- persistence ---------------------------------------------------
    def to_dict(self) -> dict:
        d = asdict(self)
        d["format"] = FORMAT
        d["schema_version"] = SCHEMA_VERSION
        d["generator"] = f"survey-suite {__version__()}"
        return d

    def save(self) -> str:
        """Write the manifest; returns the .sproj path."""
        self.touch()
        if not self.created_utc:
            self.created_utc = self.modified_utc
        os.makedirs(self.root, exist_ok=True)
        with open(self.sproj_path, "w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, indent=2)
        remember_project(self.sproj_path)
        return self.sproj_path

    @classmethod
    def load(cls, sproj_path: str) -> "SurveyProject":
        with open(sproj_path, encoding="utf-8") as fh:
            d = json.load(fh)
        if d.get("format") != FORMAT:
            raise ValueError(f"not a SurveySuite project file: {sproj_path}")
        if d.get("schema_version", 0) > SCHEMA_VERSION:
            raise ValueError(
                f"project schema v{d.get('schema_version')} is newer than "
                f"this app supports (v{SCHEMA_VERSION}); update SurveySuite.")
        d.pop("format", None)
        d.pop("schema_version", None)
        d.pop("generator", None)
        root = os.path.dirname(os.path.abspath(sproj_path))
        d["root"] = root
        known = {f.name for f in cls.__dataclass_fields__.values()}
        return cls(**{k: v for k, v in d.items() if k in known})

    @classmethod
    def new(cls, name: str, directory: str,
            crs: str = "") -> "SurveyProject":
        now = _utcnow()
        return cls(name=name, root=os.path.abspath(directory), crs=crs,
                   created_utc=now, modified_utc=now)


def __version__() -> str:
    from suite import __version__ as v
    return v


# -- recent projects ----------------------------------------------------

def recent_projects() -> list[str]:
    """Most-recent .sproj paths, newest first; prunes missing files."""
    try:
        with open(RECENT_FILE, encoding="utf-8") as fh:
            paths = json.load(fh)
    except (OSError, ValueError):
        return []
    live = [p for p in paths if os.path.isfile(p)]
    if len(live) != len(paths):
        _write_recent(live)
    return live


def _write_recent(paths: list[str]) -> None:
    os.makedirs(os.path.dirname(RECENT_FILE), exist_ok=True)
    with open(RECENT_FILE, "w", encoding="utf-8") as fh:
        json.dump(paths[:MAX_RECENT], fh, indent=2)


def remember_project(sproj_path: str) -> None:
    paths = [p for p in recent_projects() if p != sproj_path]
    _write_recent([sproj_path] + paths)


# -- .sproj v2 additive migration (Wiring Spec Section 4.2) --------------

SCHEMA_VERSION_V2 = 2
VALID_LINEAR_UNITS = frozenset({"ift", "sft", "m"})
VALID_HEIGHT_TYPES = frozenset({"ellipsoidal_only", "orthometric_external"})
VALID_CLASSIFICATIONS = frozenset({
    "CLIENT_CONFIDENTIAL",
    "PUBLIC_RECORD_IN_JOB",
    "SENSITIVE_SEGREGATED",
})


def _validate_d12_vertical_datum(vd: dict) -> None:
    """Enforce D12 bidirectional invariant on vertical_datum metadata."""
    ht = vd.get("height_type", "ellipsoidal_only")
    if ht not in VALID_HEIGHT_TYPES:
        raise ValueError(f"invalid height_type: {ht!r}")
    if vd.get("posture") != "metadata_only":
        raise ValueError("vertical_datum.posture must be 'metadata_only'")
    geoid_name = vd.get("geoid_model_name")
    geoid_ver = vd.get("geoid_model_version")
    suppress = vd.get("suppress_orthometric_outputs")
    if not isinstance(suppress, bool):
        raise ValueError("suppress_orthometric_outputs must be a boolean")
    has_geoid = bool(geoid_name) or bool(geoid_ver)
    if ht == "ellipsoidal_only" and not suppress:
        raise ValueError(
            "VERTICAL_DATUM_INCONSISTENT: ellipsoidal_only requires "
            "suppress_orthometric_outputs=True"
        )
    if ht == "orthometric_external" and not has_geoid:
        raise ValueError(
            "VERTICAL_DATUM_INCONSISTENT: orthometric_external requires "
            "geoid_model_name and geoid_model_version"
        )
    if not suppress and not has_geoid:
        raise ValueError(
            "VERTICAL_DATUM_INCONSISTENT: suppress_orthometric_outputs=False "
            "requires geoid_model_name and geoid_model_version"
        )


def validate_sproj_v2(data: dict) -> dict:
    """Validate a schema_version 2 .sproj manifest dict; raises ValueError on defect."""
    if data.get("format") != FORMAT:
        raise ValueError(f"not a SurveySuite project file: format={data.get('format')!r}")
    ver = data.get("schema_version")
    if ver != SCHEMA_VERSION_V2:
        raise ValueError(f"expected schema_version {SCHEMA_VERSION_V2}, got {ver!r}")
    for key in ("project_id", "created_utc", "modified_utc", "jurisdiction"):
        val = data.get(key)
        if not isinstance(val, str) or not val.strip():
            raise ValueError(f"missing or empty required v2 field: {key}")
    crs = data.get("crs")
    if not isinstance(crs, dict):
        raise ValueError("v2 crs must be an object")
    unit = crs.get("linear_unit")
    if unit not in VALID_LINEAR_UNITS:
        raise ValueError(
            f"UNIT_TAG_REQUIRED: crs.linear_unit must be one of "
            f"{sorted(VALID_LINEAR_UNITS)}, got {unit!r}"
        )
    for req in ("epsg_or_wkt2", "frame", "epoch"):
        if req not in crs or crs[req] in (None, ""):
            raise ValueError(f"missing required crs field: {req}")
    if not isinstance(crs["epoch"], (int, float)):
        raise ValueError("crs.epoch must be a decimal year number")
    vd = data.get("vertical_datum")
    if not isinstance(vd, dict):
        raise ValueError("v2 vertical_datum must be an object")
    _validate_d12_vertical_datum(vd)
    gov = data.get("governance")
    if not isinstance(gov, dict):
        raise ValueError("v2 governance must be an object")
    if gov.get("classification") not in VALID_CLASSIFICATIONS:
        raise ValueError(f"invalid governance.classification: {gov.get('classification')!r}")
    if not isinstance(gov.get("cloud_opt_in"), bool) or not isinstance(gov.get("no_cloud"), bool):
        raise ValueError("governance cloud_opt_in and no_cloud must be booleans")
    if not isinstance(data.get("checklists"), list):
        raise ValueError("v2 checklists must be a list")
    code_ref = data.get("code_set_ref")
    if not isinstance(code_ref, dict) or "path" not in code_ref or "sha256" not in code_ref:
        raise ValueError("v2 code_set_ref must be an object with path and sha256")
    return data


def _utc_rfc3339_z() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def migrate_sproj_v1_to_v2(
    src_path: str | Path,
    dst_path: str | Path,
    *,
    project_id: str,
    jurisdiction: str,
    epsg_or_wkt2: str,
    frame: str,
    epoch: float,
    linear_unit: str,
    combined_scale_factor: float = 1.0,
    vertical_datum: dict | None = None,
    checklists: list | None = None,
    code_set_ref: dict | None = None,
    governance: dict | None = None,
    display_name: str | None = None,
) -> Path:
    """Explicitly migrate a v1 .sproj file to a NEW v2 file without mutating v1."""
    src = Path(src_path).resolve()
    dst = Path(dst_path).resolve()
    if src == dst:
        raise ValueError(
            "Refusing silent in-place mutation of v1 .sproj file; "
            "specify a distinct destination path for schema_version 2."
        )
    if not src.is_file():
        raise FileNotFoundError(f"source .sproj not found: {src}")
    with src.open("r", encoding="utf-8") as fh:
        raw = json.load(fh)
    if raw.get("format") != FORMAT:
        raise ValueError(f"not a SurveySuite project file: {src}")
    if raw.get("schema_version", 1) > SCHEMA_VERSION:
        raise ValueError(
            f"source schema_version {raw.get('schema_version')} is not v1; "
            "refusing migration"
        )

    now = _utc_rfc3339_z()
    migrated = dict(raw)
    migrated["format"] = FORMAT
    migrated["schema_version"] = SCHEMA_VERSION_V2
    migrated["project_id"] = project_id
    if display_name is not None:
        migrated["display_name"] = display_name
    migrated["created_utc"] = raw.get("created_utc") or now
    migrated["modified_utc"] = now
    migrated["jurisdiction"] = jurisdiction
    migrated["crs"] = {
        "epsg_or_wkt2": epsg_or_wkt2,
        "frame": frame,
        "epoch": float(epoch),
        "linear_unit": linear_unit,
        "combined_scale_factor": float(combined_scale_factor),
    }
    migrated["vertical_datum"] = vertical_datum or {
        "datum_name": "NAVD88",
        "height_type": "ellipsoidal_only",
        "geoid_model_name": None,
        "geoid_model_version": None,
        "vertical_unit": "m",
        "posture": "metadata_only",
        "suppress_orthometric_outputs": True,
    }
    migrated["checklists"] = list(checklists) if checklists is not None else []
    migrated["code_set_ref"] = code_set_ref or {"path": "", "sha256": ""}
    migrated["governance"] = governance or {
        "classification": "CLIENT_CONFIDENTIAL",
        "cloud_opt_in": False,
        "no_cloud": True,
        "backup_verified_utc": None,
        "cloud_override_ref": None,
    }
    migrated["generator"] = f"survey-suite {__version__()}"

    validate_sproj_v2(migrated)

    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f"{dst.name}.tmp")
    data_bytes = (json.dumps(migrated, indent=2) + "\n").encode("utf-8")
    try:
        with tmp.open("wb") as fh:
            fh.write(data_bytes)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, dst)
    except Exception:
        if tmp.exists():
            tmp.unlink()
        raise
    return dst
