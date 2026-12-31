"""File pickers are hints. The gateway checks the supported extensions separately."""

DOCUMENTS = {
    "pdf": "application/pdf",
    "doc": "application/msword",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xls": "application/vnd.ms-excel",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "ppt": "application/vnd.ms-powerpoint",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "odt": "application/vnd.oasis.opendocument.text",
    "ods": "application/vnd.oasis.opendocument.spreadsheet",
    "odp": "application/vnd.oasis.opendocument.presentation",
    "rtf": "application/rtf",
    "txt": "text/plain",
}
IMAGES = {
    "jpeg": "image/jpeg",
    "jpg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "heic": "image/heic",
    "heif": "image/heif",
    "bmp": "image/bmp",
    "tif": "image/tiff",
    "tiff": "image/tiff",
}
SUPPORTED = DOCUMENTS | IMAGES

MAX_IMAGES = 10
MAX_DOCS = 5
MAX_PAGES = 500
MAX_UPLOAD_MIB = 200
MAX_UPLOAD_BYTES = MAX_UPLOAD_MIB * 1024**2
# Allow multipart boundaries and headers in addition to the file bytes.
MAX_REQUEST_BYTES = MAX_UPLOAD_BYTES + 64 * 1024
MAX_PRINT_BYTES = 75_000_000
# The gateway keeps all pending documents in memory; layout receives the selected PDFs.
MAX_STAGED_BYTES = 1024**3
MAX_LAYOUT_BYTES = MAX_STAGED_BYTES + 64 * 1024**2
