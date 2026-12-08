"""Write and read the two files of an embedding index, with their checks.

An index is a JSON sidecar and a numpy .npy matrix next to it (same name,
.npy suffix)::

    joins_shop.index.json
    {"format_version": 1, "model_name": "sentence-transformers/...",
     "candidates_sha256": "sha256:...", "graph_hash": "sha256:...",
     "dimension": 384, "vectors_sha256": "sha256:...",
     "candidate_ids": ["...", "..."]}
    joins_shop.index.npy      float32, one unit row per candidate id, in order

The .npy is written and read with allow_pickle=False, so loading it never
runs code. Each file is written to a temporary name and then renamed, and
the sidecar records the SHA-256 of the .npy bytes, so a crash between the
two writes, or a .npy from another build, is refused on load. Every read is
checked: exact sidecar keys and version, unique ids, the .npy hash, and a
float32 matrix of the stated shape whose rows are finite and non-zero.
"""

import hashlib
import io
import json
import os
from pathlib import Path
from typing import Any

import numpy as np

from brutal_sql.scoring.errors import EmbeddingError, EmbeddingIndexError
from brutal_sql.scoring.vectors import describe_array, normalize_rows

INDEX_FORMAT_VERSION = 1
SIDECAR_KEYS = frozenset(
    (
        "format_version",
        "model_name",
        "candidates_sha256",
        "graph_hash",
        "dimension",
        "vectors_sha256",
        "candidate_ids",
    )
)


def vectors_path(index_file: Path) -> Path:
    """Return the .npy path that belongs to a .json index file.

    Raises EmbeddingIndexError if index_file is not a path ending in .json.
    """
    if not isinstance(index_file, (str, Path)) or Path(index_file).suffix != ".json":
        raise EmbeddingIndexError(f"index file must end in .json: {index_file!r}")
    return Path(index_file).with_suffix(".npy")


def sha256_of(data: bytes) -> str:
    """Return "sha256:<hex>" of some bytes."""
    return "sha256:" + hashlib.sha256(data).hexdigest()


def write_index_files(
    index_file: Path, sidecar: dict[str, Any], vectors: np.ndarray
) -> None:
    """Write the vectors (.npy), then the sidecar (.json) with their SHA-256.

    sidecar gets a vectors_sha256 key. Each file is written to a temporary
    name and renamed into place. Raises EmbeddingIndexError if a file cannot
    be written.
    """
    buffer = io.BytesIO()
    np.save(buffer, vectors, allow_pickle=False)
    matrix_bytes = buffer.getvalue()
    text = json.dumps({**sidecar, "vectors_sha256": sha256_of(matrix_bytes)})
    _replace_file(vectors_path(index_file), matrix_bytes)
    _replace_file(Path(index_file), (text + "\n").encode("utf-8"))


def _replace_file(path: Path, data: bytes) -> None:
    """Write data to path.tmp, then rename it over path."""
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_bytes(data)
        os.replace(temporary, path)
    except OSError as error:
        raise EmbeddingIndexError(f"cannot write index file {path}") from error


def read_sidecar(index_file: Path) -> dict[str, Any]:
    """Read and check the JSON sidecar of an index.

    Raises EmbeddingIndexError if it cannot be read, is not a JSON object, or
    has the wrong keys, version, model name, hashes, dimension or ids.
    """
    vectors_path(index_file)
    try:
        sidecar = json.loads(Path(index_file).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise EmbeddingIndexError(f"cannot read index {index_file}") from error
    except json.JSONDecodeError as error:
        raise EmbeddingIndexError(f"index {index_file} is not valid JSON") from error
    if not isinstance(sidecar, dict):
        raise EmbeddingIndexError(f"index {index_file} must hold a JSON object")
    _check_sidecar(sidecar)
    return sidecar


def read_vectors(
    index_file: Path, row_count: int, dimension: int, expected_sha256: str
) -> np.ndarray:
    """Read the .npy matrix of an index as read-only float32 unit rows.

    Raises EmbeddingIndexError if it cannot be read (or holds pickled
    objects), its SHA-256 is not expected_sha256, it is not a float32 matrix
    of shape (row_count, dimension), or a row is NaN, infinite or all zeros.
    """
    matrix_file = vectors_path(index_file)
    matrix = _load_matrix(matrix_file, expected_sha256)
    _check_matrix(matrix, row_count, dimension)
    try:
        unit = normalize_rows(matrix)
    except EmbeddingError as error:
        raise EmbeddingIndexError(f"bad vectors in {matrix_file}: {error}") from error
    unit.setflags(write=False)
    return unit


def _load_matrix(matrix_file: Path, expected_sha256: str) -> object:
    """Read the .npy bytes, check their hash, then parse them without pickle."""
    try:
        data = matrix_file.read_bytes()
    except OSError as error:
        raise EmbeddingIndexError(f"cannot read vectors {matrix_file}") from error
    if sha256_of(data) != expected_sha256:
        raise EmbeddingIndexError(
            f"vectors {matrix_file} do not belong to this index; rebuild the index"
        )
    try:
        return np.load(io.BytesIO(data), allow_pickle=False)
    except (ValueError, EOFError, OSError) as error:
        raise EmbeddingIndexError(f"cannot read vectors {matrix_file}") from error


def _check_sidecar(sidecar: dict[str, Any]) -> None:
    """Raise EmbeddingIndexError unless every sidecar field is valid."""
    version = sidecar.get("format_version")
    if type(version) is not int or version != INDEX_FORMAT_VERSION:
        raise EmbeddingIndexError(
            f"unsupported index format {version!r}; expected {INDEX_FORMAT_VERSION}"
        )
    if set(sidecar) != SIDECAR_KEYS:
        raise EmbeddingIndexError(
            f"index must have exactly {sorted(SIDECAR_KEYS)}, got {sorted(sidecar)}"
        )
    _require_text(sidecar["model_name"], "model_name")
    for key in ("candidates_sha256", "graph_hash", "vectors_sha256"):
        if not isinstance(sidecar[key], str) or not sidecar[key].startswith("sha256:"):
            raise EmbeddingIndexError(f"{key} must be a sha256: string")
    dimension = sidecar["dimension"]
    if type(dimension) is not int or dimension < 1:
        raise EmbeddingIndexError(
            f"dimension must be a positive integer: {dimension!r}"
        )
    _check_ids(sidecar["candidate_ids"])


def _check_ids(candidate_ids: object) -> None:
    """Raise EmbeddingIndexError unless ids are a non-empty list of unique texts."""
    if not isinstance(candidate_ids, list) or not candidate_ids:
        raise EmbeddingIndexError("candidate_ids must be a non-empty list")
    for candidate_id in candidate_ids:
        _require_text(candidate_id, "candidate id")
    if len(set(candidate_ids)) != len(candidate_ids):
        raise EmbeddingIndexError("candidate_ids repeat an id")


def _require_text(value: object, label: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise EmbeddingIndexError(f"{label} must be a non-empty string: {value!r}")


def _check_matrix(matrix: object, row_count: int, dimension: int) -> None:
    """Raise EmbeddingIndexError unless matrix is float32 (row_count, dimension)."""
    if not isinstance(matrix, np.ndarray) or matrix.dtype != np.float32:
        raise EmbeddingIndexError(
            f"vectors must be a float32 matrix: {describe_array(matrix)}"
        )
    if matrix.shape != (row_count, dimension):
        raise EmbeddingIndexError(
            f"vectors have shape {matrix.shape}, expected {(row_count, dimension)} "
            "(one row per candidate id); rebuild the index"
        )
