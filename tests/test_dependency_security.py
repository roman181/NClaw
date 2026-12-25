"""Security regression checks for PDF parser dependencies."""

from importlib.metadata import version
from pathlib import Path


def test_pypdf_includes_cmap_resource_exhaustion_fix():
    installed = version("pypdf")
    release = tuple(int(part) for part in installed.split(".")[:2])

    assert release >= (7, 2), (
        f"pypdf {installed} is affected by CVE-2026-150312; "
        "use pypdf>=7.2.0"
    )


def test_requirements_keep_pypdf_in_the_fixed_version_range():
    requirements = Path(__file__).resolve().parents[1] / "requirements.txt"
    pypdf_requirement = next(
        line.strip()
        for line in requirements.read_text(encoding="utf-8").splitlines()
        if line.strip().lower().startswith("pypdf")
    )

    assert pypdf_requirement == "pypdf>=7.2.0,<8.0"
