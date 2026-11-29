"""Stable fingerprints for UTF-8 text artifacts across Windows and Unix."""
from hashlib import sha256
from pathlib import Path


def sha256_utf8_lf(path: str | Path) -> str:
    """Hash UTF-8 text after canonicalizing CRLF/CR to LF; preserve all other bytes."""
    content = Path(path).read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    content.decode("utf-8")
    return sha256(content).hexdigest()
