"""Security regression checks for PDF parser dependencies."""
from importlib.metadata import version


def test_pypdf_includes_cmap_resource_exhaustion_fix():
    installed = version("pypdf")
    release = tuple(int(part) for part in installed.split(".")[:2])

    assert release >= (7, 2), (
        f"pypdf {installed} is affected by CVE-2026-150312; "
        "use pypdf>=7.2.0"
    )
