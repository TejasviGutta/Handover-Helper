import asyncio
from io import BytesIO

import pytest
from fastapi import HTTPException, UploadFile

from app.file_security import check_uploaded_file

def validate_test_file(filename, contents):
    file = UploadFile(
        filename=filename,
        file=BytesIO(contents)
    )
    return asyncio.run(check_uploaded_file(file))

def test_valid_text_file():
    filename, contents = validate_test_file(
        "test.txt",
        b"This is a valid test file."
    )

    assert filename.endswith(".txt")
    assert contents == b"This is a valid test file."

def test_unsupported_file():
    with pytest.raises(HTTPException) as error:
        validate_test_file("image.png", b"fake image")

    assert error.value.status_code == 415

def test_empty_file():
    with pytest.raises(HTTPException) as error:
        validate_test_file("empty.txt", b"")

    assert error.value.status_code == 400

def test_file_too_large():
    large_content = b"A" * (21 * 1024 * 1024)

    with pytest.raises(HTTPException) as error:
        validate_test_file("large.txt", large_content)

    assert error.value.status_code == 413

def test_fake_pdf():
    with pytest.raises(HTTPException) as error:
        validate_test_file(
            "fake.pdf",
            b"This is not a real PDF."
        )

    assert error.value.status_code == 415
