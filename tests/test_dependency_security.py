"""Regression checks for security-sensitive dependency floors."""

from pathlib import Path


def test_pypdf_requirement_excludes_known_vulnerable_versions():
    requirements = Path(__file__).resolve().parents[1] / "requirements.txt"
    lines = requirements.read_text(encoding="utf-8").splitlines()
    pypdf_requirements = [
        line.strip()
        for line in lines
        if line.strip().lower().startswith("pypdf")
    ]

    assert pypdf_requirements == ["pypdf>=7.2.0,<8.0"]
