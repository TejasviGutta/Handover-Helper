from io import BytesIO
from zipfile import ZipFile

import pytest

from app.files.security import validate_file, FileRejected


# Create an Office archive for validation testing
def make_document(extra_file=None):
    buffer = BytesIO()

    with ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("_rels/.rels", "<Relationships/>")
        archive.writestr("word/document.xml", "<document/>")

        if extra_file:
            archive.writestr(extra_file, "Test content")

    return buffer.getvalue()


# Accept valid text
def test_valid_text():
    result = validate_file("test.txt", b"Hello world")
    assert result["extension"] == ".txt"


# Accept valid CSV
def test_valid_csv():
    result = validate_file("test.csv", b"name,role\nJohn,Employee")
    assert result["extension"] == ".csv"


# Preserve Windows-1252 support
def test_windows_text():
    result = validate_file("test.txt", "Café".encode("cp1252"))
    assert result["extension"] == ".txt"


# Reject malformed CSV
def test_invalid_csv():
    with pytest.raises(FileRejected):
        validate_file("test.csv", b'name,role\n"unfinished')


# Reject incomplete PDFs
def test_incomplete_pdf():
    with pytest.raises(FileRejected):
        validate_file("test.pdf", b"%PDF-1.7 incomplete")


# Accept PDF format markers
def test_pdf_markers():
    result = validate_file("test.pdf", b"%PDF-1.7\n%%EOF")
    assert result["extension"] == ".pdf"


# Reject hidden binary contents
def test_binary_text():
    with pytest.raises(FileRejected):
        validate_file("test.txt", b"A" * 70000 + b"\x00")


# Accept a basic Office archive
def test_valid_office_archive():
    result = validate_file("test.docx", make_document())
    assert result["extension"] == ".docx"


# Reject embedded VBA macros
def test_macro_rejection():
    with pytest.raises(FileRejected):
        validate_file(
            "test.docx",
            make_document("word/vbaProject.bin")
        )


# Reject unsafe archive paths
def test_unsafe_path():
    with pytest.raises(FileRejected):
        validate_file(
            "test.docx",
            make_document("..\\secret.txt")
        )

# Reject encrypted Office archives
def test_encrypted_document():
    content = bytearray(make_document())

    # Set the encryption flag in the ZIP headers
    local = content.index(b"PK\x03\x04")
    central = content.index(b"PK\x01\x02")

    content[local + 6] |= 1
    content[central + 8] |= 1

    with pytest.raises(FileRejected, match="Encrypted"):
        validate_file("test.docx", bytes(content))


# Reject corrupted Office archives
def test_corrupted_document():
    content = make_document("word/test.txt")

    # Modify stored contents without updating the ZIP checksum
    corrupted = content.replace(
        b"Test content",
        b"Best content",
        1
    )

    assert corrupted != content

    with pytest.raises(FileRejected, match="Corrupted"):
        validate_file("test.docx", corrupted)


# Accept CSV fields larger than Python's default limit
def test_large_csv_field():
    content = ("description\n" + "a" * 200000 + "\n").encode()
    result = validate_file("large.csv", content)
    assert result["extension"] == ".csv"


# Allow form feed characters in exported reports
@pytest.mark.parametrize("filename", ["report.txt", "report.csv"])
def test_form_feed_allowed(filename):
    content = b"First page\x0cSecond page"
    result = validate_file(filename, content)
    assert result["size"] == len(content)


# Confirm other invalid control characters remain blocked
def test_invalid_control_character():
    with pytest.raises(FileRejected, match="Invalid text"):
        validate_file("test.txt", b"Text\x01Content")


# Confirm ZIP limits are enforced before decompression
@pytest.mark.parametrize(
    "limit", ["MAX_ZIP_ENTRIES", "MAX_UNZIPPED_SIZE"]
)
def test_zip_limits_before_integrity_check(monkeypatch, limit):
    from app.files import security

    content = make_document("word/test.txt")

    # Lower the limit to test rejection without a huge archive
    monkeypatch.setattr(security, limit, 0)

    def unexpected_testzip(self):
        pytest.fail("Integrity check ran before ZIP limits")

    monkeypatch.setattr(
        security.zipfile.ZipFile,
        "testzip",
        unexpected_testzip
    )

    with pytest.raises(FileRejected, match="File type not supported"):
        validate_file("test.docx", content)
