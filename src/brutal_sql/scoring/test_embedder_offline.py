"""Unit tests never load the real model: the fake encoder needs no torch (ANT-72)."""

import os
import subprocess
import sys

SCRIPT = """
import sys
from brutal_sql.scoring import EmbeddingCache, embed_sentences
from brutal_sql.scoring.test_embedder import FakeEncoder
matrix = embed_sentences(["orders", "products"], FakeEncoder(), EmbeddingCache())
assert matrix.shape == (2, 8), matrix.shape
heavy = sorted(m for m in ("torch", "sentence_transformers", "transformers")
               if m in sys.modules)
print(",".join(heavy) or "none")
"""


def child_environment(**extra: str) -> dict[str, str]:
    """This process's environment, with its import path, plus extra values."""
    return {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path), **extra}


def test_fake_encoder_embeds_without_importing_the_model_libraries() -> None:
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        capture_output=True,
        text=True,
        check=False,
        env=child_environment(HF_HUB_OFFLINE="1"),
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "none"


def test_importing_the_minilm_encoder_does_not_import_torch() -> None:
    script = (
        "import sys\nfrom brutal_sql.scoring import MiniLMEncoder\n"
        "MiniLMEncoder()\nprint('torch' in sys.modules)"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        check=False,
        env=child_environment(),
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False"


def test_fake_encoder_never_imports_the_model_downloader() -> None:
    script = SCRIPT.replace(
        '("torch", "sentence_transformers", "transformers")', '("huggingface_hub",)'
    )
    assert "huggingface_hub" in script
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        check=False,
        env=child_environment(HF_HUB_OFFLINE="1"),
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "none"
