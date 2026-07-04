from pathlib import Path


def test_pymupdf_requirement_is_new_enough_for_python_314():
    requirements_path = Path(__file__).resolve().parents[1] / "requirements.txt"
    requirements = requirements_path.read_text(encoding="utf-8")

    assert "PyMuPDF" in requirements
    assert "PyMuPDF==1.28.0" in requirements or "PyMuPDF>=1.28.0" in requirements


def test_python_314_compatible_wheels_are_pinned():
    requirements_path = Path(__file__).resolve().parents[1] / "requirements.txt"
    requirements = requirements_path.read_text(encoding="utf-8")

    assert "aiohttp==3.14.1" in requirements or "aiohttp>=3.14.0" in requirements
    assert "Pillow==12.3.0" in requirements or "Pillow>=12.0.0" in requirements
    assert "langdetect==1.0.9" in requirements or "langdetect>=1.0.9" in requirements
    assert "lxml==6.1.1" in requirements or "lxml>=6.1.0" in requirements
