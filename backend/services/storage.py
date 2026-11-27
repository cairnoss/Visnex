"""Safe file upload, path traversal protection, and zip-slip-free archive extraction."""

from __future__ import annotations

import shutil
import stat
import zipfile
from pathlib import Path
from typing import Iterable

from fastapi import HTTPException, UploadFile


def sanitize_filename(name: str) -> str:
    clean = Path(name).name.strip().replace(" ", "_")
    if not clean or clean in {".", ".."} or "/" in clean or "\\" in clean:
        raise HTTPException(status_code=400, detail="Invalid filename.")
    return clean


def ensure_within_dir(base_dir: Path, target: Path) -> Path:
    base_res = base_dir.resolve()
    target_res = target.resolve()
    if target_res != base_res and base_res not in target_res.parents:
        raise HTTPException(status_code=400, detail="Path traversal detected.")
    return target_res


async def save_upload_file(
    upload: UploadFile,
    dest_dir: Path,
    *,
    allowed_extensions: Iterable[str],
    max_mb: int,
    override_filename: str | None = None,
) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    fname = sanitize_filename(override_filename or upload.filename or "upload.bin")
    ext = Path(fname).suffix.lower()
    allowed = {e.lower() for e in allowed_extensions}
    if allowed and ext not in allowed:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file extension '{ext}'. Allowed: {sorted(allowed)}",
        )

    target = ensure_within_dir(dest_dir, dest_dir / fname)
    max_bytes = max_mb * 1024 * 1024
    written = 0

    with target.open("wb") as out:
        while True:
            chunk = await upload.read(1024 * 1024)
            if not chunk:
                break
            written += len(chunk)
            if written > max_bytes:
                out.close()
                target.unlink(missing_ok=True)
                raise HTTPException(
                    status_code=413,
                    detail=f"File exceeds maximum allowed size of {max_mb} MB.",
                )
            out.write(chunk)
    return target


def safe_extract_zip(zip_path: Path, dest_dir: Path, *, max_uncompressed_mb: int = 100) -> list[Path]:
    """Extract a zip archive while blocking zip-slip ('..'), absolute paths, and symlinks."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_res = dest_dir.resolve()
    extracted: list[Path] = []
    total_size = 0
    max_bytes = max_uncompressed_mb * 1024 * 1024

    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            # Reject symlinks (POSIX mode in upper 16 bits)
            mode = (info.external_attr >> 16) & 0o170000
            if mode == stat.S_IFLNK:
                raise HTTPException(status_code=400, detail=f"Symlinks are prohibited in archive: {info.filename}")

            member_path = Path(info.filename)
            if member_path.is_absolute() or ".." in member_path.parts:
                raise HTTPException(status_code=400, detail=f"Unsafe archive path: {info.filename}")

            total_size += info.file_size
            if total_size > max_bytes:
                raise HTTPException(status_code=413, detail="Extracted archive exceeds size limit.")

            target = ensure_within_dir(dest_res, dest_res / member_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            extracted.append(target)

    return extracted
