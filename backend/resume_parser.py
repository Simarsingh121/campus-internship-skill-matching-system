"""
resume_parser.py
================
Everything that deals with the resume FILE itself. There is no database code here.

Two jobs:
  1. validate_upload()  - check size, extension and the REAL file format
  2. parse_resume()     - extract plain text from a PDF or a DOCX

The status values returned by parse_resume() match resumes.parse_status in MySQL:
    PROCESSED  - text was extracted
    NEEDS_OCR  - a PDF with no readable text (probably a scanned image)
    FAILED     - the file could not be read at all
(PENDING is never produced here.)

Packages needed:  pip install pypdf python-docx
"""

import io
import re
import zipfile
from dataclasses import dataclass
from typing import Optional

from werkzeug.utils import secure_filename

# ---------------------------------------------------------------------------
# Limits and constants
# ---------------------------------------------------------------------------

MAX_FILE_BYTES = 5 * 1024 * 1024          # same as chk_resume_file_size: 5,242,880 bytes
MAX_TEXT_CHARS = 1_000_000                # keeps extracted_text far below the MEDIUMTEXT limit
MIN_PDF_TEXT_CHARS = 20                   # fewer readable characters than this = treat as scanned
MAX_PDF_PAGES = 30                        # a resume is a few pages; stops huge PDFs from being slow
MAX_DOCX_UNCOMPRESSED = 100 * 1024 * 1024 # protection against "zip bombs"
PARSER_VERSION = "pypdf+python-docx v1"   # stored in resumes.parser_version (VARCHAR(40))

# These two strings are the ONLY values allowed by the chk_resume_mime constraint.
MIME_TYPES = {
    "PDF": "application/pdf",
    "DOCX": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
EXTENSIONS = {".pdf": "PDF", ".docx": "DOCX"}


class ResumeFormatError(Exception):
    """The upload is not acceptable. The message is safe to show to the student."""


@dataclass
class UploadInfo:
    data: bytes          # the raw file content
    filename: str        # secure filename, safe to store
    file_type: str       # "PDF" or "DOCX" (decided from the content, not from the browser)
    mime_type: str       # one of MIME_TYPES values


@dataclass
class ParseResult:
    status: str                  # PROCESSED, FAILED or NEEDS_OCR
    text: Optional[str]          # extracted text, or None
    message: str = ""            # short explanation that can be shown to the student


# ---------------------------------------------------------------------------
# 1. Upload validation
# ---------------------------------------------------------------------------

def _looks_like_pdf(data):
    # A real PDF starts with "%PDF-".
    return data.startswith(b"%PDF-")


def _looks_like_docx(data):
    # A DOCX file is a ZIP archive that contains these two parts.
    if not zipfile.is_zipfile(io.BytesIO(data)):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = set(archive.namelist())
            if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                return False
            total_size = sum(info.file_size for info in archive.infolist())
            return total_size <= MAX_DOCX_UNCOMPRESSED
    except zipfile.BadZipFile:
        return False


def validate_upload(file_storage):
    """
    Check an uploaded file (a Werkzeug FileStorage) and return an UploadInfo.
    Raises ResumeFormatError with a student-friendly message if it is not acceptable.

    The MIME type sent by the browser is never trusted. The type is decided from the
    file's real content.
    """
    if file_storage is None or not file_storage.filename:
        raise ResumeFormatError("Please choose a PDF or DOCX file to upload.")

    # secure_filename removes slashes, "..", spaces and other dangerous characters.
    safe_name = secure_filename(file_storage.filename)
    extension = ("." + safe_name.rsplit(".", 1)[-1].lower()) if "." in safe_name else ""
    if extension not in EXTENSIONS:
        raise ResumeFormatError("Only PDF (.pdf) and Word (.docx) resumes are accepted.")

    # Read one byte more than the limit so an oversized file is noticed
    # without loading all of it into memory.
    data = file_storage.stream.read(MAX_FILE_BYTES + 1)
    if len(data) == 0:
        raise ResumeFormatError("The uploaded file is empty.")
    if len(data) > MAX_FILE_BYTES:
        raise ResumeFormatError("The file is larger than 5 MB. Please upload a smaller resume.")

    if _looks_like_pdf(data):
        real_type = "PDF"
    elif _looks_like_docx(data):
        real_type = "DOCX"
    else:
        raise ResumeFormatError("This file is not a valid PDF or DOCX document.")

    if EXTENSIONS[extension] != real_type:
        raise ResumeFormatError(
            f"The file name ends in {extension} but the content is a {real_type}. "
            "Please upload the original file without renaming it."
        )

    # secure_filename can leave only the extension (e.g. "pdf") for names like "..pdf".
    if "." not in safe_name or safe_name.startswith("."):
        safe_name = "resume" + extension
    if len(safe_name) > 200:                       # column is VARCHAR(255); keep the extension
        safe_name = safe_name[:200 - len(extension)] + extension

    return UploadInfo(data=data, filename=safe_name, file_type=real_type,
                      mime_type=MIME_TYPES[real_type])


# ---------------------------------------------------------------------------
# 2. Text extraction
# ---------------------------------------------------------------------------

# MySQL columns using utf8mb3 cannot store 4-byte characters (emoji etc.),
# so they are removed. This keeps the INSERT safe on any connection charset.
_FOUR_BYTE_CHARS = re.compile("[\U00010000-\U0010FFFF]")


def _clean_text(text):
    text = text.replace("\x00", " ")
    text = text.encode("utf-8", "ignore").decode("utf-8")   # drops broken surrogate characters
    text = _FOUR_BYTE_CHARS.sub("", text)
    lines = [" ".join(line.split()) for line in text.splitlines()]
    cleaned = "\n".join(line for line in lines if line)
    return cleaned[:MAX_TEXT_CHARS]


def _parse_pdf(data):
    from pypdf import PdfReader   # imported here so a missing package gives a clear error

    reader = PdfReader(io.BytesIO(data))

    if reader.is_encrypted:
        # Many PDFs are "encrypted" with an empty password; try that first.
        try:
            opened = reader.decrypt("")
        except Exception:
            opened = 0
        if not opened:
            return ParseResult("FAILED", None, "This PDF is password protected.")

    pages_text = []
    for page in reader.pages[:MAX_PDF_PAGES]:
        pages_text.append(page.extract_text() or "")
    text = _clean_text("\n".join(pages_text))

    if len(text) < MIN_PDF_TEXT_CHARS:
        # Probably a scanned image. OCR is NOT performed in this phase.
        return ParseResult(
            "NEEDS_OCR", None,
            "No readable text was found in this PDF (it may be a scanned image). "
            "OCR is not available yet. Please upload a text-based PDF or a DOCX file."
        )
    return ParseResult("PROCESSED", text)


def _parse_docx(data):
    from docx import Document     # this is the python-docx package

    document = Document(io.BytesIO(data))
    parts = [paragraph.text for paragraph in document.paragraphs]

    # Many resume templates keep skills inside tables, so read the tables too.
    def read_table(table):
        for row in table.rows:
            seen_cells = set()
            for cell in row.cells:
                if id(cell._tc) in seen_cells:      # merged cells repeat the same cell
                    continue
                seen_cells.add(id(cell._tc))
                parts.append(cell.text)
                for nested in cell.tables:           # tables inside tables
                    read_table(nested)

    for table in document.tables:
        read_table(table)

    text = _clean_text("\n".join(parts))
    if not text:
        return ParseResult("FAILED", None, "No text could be found in this DOCX file.")
    return ParseResult("PROCESSED", text)


def parse_resume(data, file_type):
    """
    Extract text from the resume bytes. This function never raises:
    any problem with the file becomes a FAILED result.
    """
    try:
        if file_type == "PDF":
            return _parse_pdf(data)
        if file_type == "DOCX":
            return _parse_docx(data)
        return ParseResult("FAILED", None, "Unsupported file type.")
    except Exception as exc:       # corrupt file, unexpected parser problem, ...
        return ParseResult("FAILED", None,
                           f"The file could not be read ({type(exc).__name__}). "
                           "Please try saving it again or upload a different file.")
