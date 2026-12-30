"""IPP attributes and job control for HP LaserJet Pro M148dw."""

import random
import struct

from .media import PAPERS
from .transport import print_channel

uri = "ipp://localhost/ipp/print"


def request(body, retry=True):
    status, _, data = print_channel.request(
        "POST", "/ipp/print", body, "application/ipp", retry=retry
    )
    if status != 200:
        raise IOError(status)
    return data


def attr(tag, name, val):
    if isinstance(val, int):
        val = struct.pack("!i", val)
    if isinstance(val, str):
        val = val.encode()
    return (
        struct.pack("!BH", tag, len(name))
        + name.encode()
        + struct.pack("!H", len(val))
        + val
    )


def command(op, extra=b"", document=b"", retry=None):
    # Print-Job (2) may already have reached the printer, so it is never replayed.
    if retry is None:
        retry = op != 2
    rid = random.randrange(1, 2**31)
    msg = (
        struct.pack("!HHIB", 0x0200, op, rid, 1)
        + attr(71, "attributes-charset", "utf-8")
        + attr(72, "attributes-natural-language", "en")
        + attr(69, "printer-uri", uri)
        + extra
        + b"\x03"
    )
    raw = request(msg + document, retry=retry)
    version, status, reply = struct.unpack_from("!HHI", raw)
    if reply != rid or status >= 256:
        raise IOError((status, reply, rid, raw[:200]))
    out = {}
    pos = 8
    depth = 0
    while pos < len(raw):
        tag = raw[pos]
        pos += 1
        if tag == 3:
            break
        if tag < 16:
            continue
        n = int.from_bytes(raw[pos : pos + 2], "big")
        pos += 2
        if n:
            key = raw[pos : pos + n].decode()
        pos += n
        n = int.from_bytes(raw[pos : pos + 2], "big")
        pos += 2
        val = raw[pos : pos + n]
        pos += n
        if tag == 52:
            depth += 1
        if tag == 55:
            depth -= 1
            continue
        if depth:
            continue
        if tag in (33, 34, 35):
            val = int.from_bytes(val, "big")
        elif tag == 50:
            val = struct.unpack("!iiB", val)
        elif tag == 51:
            val = struct.unpack("!ii", val)
        else:
            val = val.decode(errors="replace")
        out.setdefault(key, []).append(val)
    return out


def job_options(paper="A4", sides="one-sided", copies=1, dpi=600, quality=4):
    return (
        attr(66, "requesting-user-name", "Dongting")
        + attr(66, "job-name", "Dongting Print")
        + attr(73, "document-format", "application/pdf")
        + b"\x02"
        + attr(68, "media", PAPERS[paper][0])
        + attr(68, "sides", sides)
        + attr(33, "copies", copies)
        + attr(68, "print-color-mode", "monochrome")
        + attr(68, "print-scaling", "none")
        + attr(35, "print-quality", quality)
        + attr(50, "printer-resolution", struct.pack("!iiB", dpi, dpi, 3))
    )


def job_query(job, cancel=False):
    return command(
        8 if cancel else 9,
        attr(33, "job-id", job) + attr(66, "requesting-user-name", "Dongting"),
    )
