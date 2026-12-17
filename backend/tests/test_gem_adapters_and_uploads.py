import hashlib
import zipfile

import pytest

from app.automation.upload_manager import validate_upload_file


def test_upload_validation_accepts_supported_format_and_rejects_wrong_signature(tmp_path):
    pdf = tmp_path / "approved.pdf"
    pdf.write_bytes(b"%PDF-1.7\nmock")
    result = validate_upload_file(
        pdf,
        approved_root=tmp_path,
        accepted_formats={"pdf"},
        max_bytes=1024,
    )
    assert result["mime_type"] == "application/pdf"
    assert result["sha256"] == hashlib.sha256(pdf.read_bytes()).hexdigest()

    disguised = tmp_path / "disguised.pdf"
    disguised.write_text("not a pdf")
    with pytest.raises(ValueError, match="signature"):
        validate_upload_file(disguised, approved_root=tmp_path, accepted_formats={"pdf"})


def test_upload_validation_rejects_oversized_files_and_slot_formats(tmp_path):
    png = tmp_path / "approved.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\nmock")
    with pytest.raises(ValueError, match="size"):
        validate_upload_file(png, approved_root=tmp_path, max_bytes=10)
    with pytest.raises(ValueError, match="not accepted"):
        validate_upload_file(png, approved_root=tmp_path, accepted_formats={"pdf"})


def test_upload_validation_rejects_traversal_and_corrupt_zip(tmp_path):
    archive_path = tmp_path / "package.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("../outside.txt", "unsafe")
    with pytest.raises(ValueError, match="unsafe archive member"):
        validate_upload_file(archive_path, approved_root=tmp_path, accepted_formats={"zip"})

    corrupt = tmp_path / "corrupt.zip"
    corrupt.write_bytes(b"PKnot-a-real-zip")
    with pytest.raises(ValueError, match="malformed"):
        validate_upload_file(corrupt, approved_root=tmp_path, accepted_formats={"zip"})
