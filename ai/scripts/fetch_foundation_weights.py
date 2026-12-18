"""Download the foundation models' weights at the revisions pinned in engines/forecast/foundation.py (MODELS).

Run at image build time only (Dockerfile, INSTALL_FOUNDATION=true): the weights land in HF_HOME inside the image,
and the container runs with HF_HUB_OFFLINE=1, so production never calls Hugging Face.

    python scripts/fetch_foundation_weights.py engines/forecast/foundation.py      # download (reads the pins only)
    HF_HUB_OFFLINE=1 python -m scripts.fetch_foundation_weights --check-offline   # load + forecast, no network

The download reads MODELS from the source file without importing the engine, so the Docker layer holding the
weights is rebuilt only when foundation.py changes, not on every source change.
"""

from __future__ import annotations

import ast
import os
import sys
from pathlib import Path


def pinned_models(source: Path) -> dict[str, dict[str, str]]:
    """MODELS as written in foundation.py (a literal dict)."""
    for node in ast.parse(source.read_text()).body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "MODELS":
            assert node.value is not None
            return ast.literal_eval(node.value)
    raise SystemExit(f"no MODELS in {source}")


def check_offline() -> None:
    if os.environ.get("HF_HUB_OFFLINE") != "1":  # read by huggingface_hub at import: set it before starting
        raise SystemExit("--check-offline needs HF_HUB_OFFLINE=1 in the environment")
    import numpy as np

    from engines.forecast import foundation

    context = [np.tile([10.0, 9.0, 10.0, 11.0, 14.0, 13.0, 9.0], 20)]  # a real forecast, not only a load
    for name, load in foundation.LOADERS.items():
        path = load()(context, 14)[0]
        if path.shape != (14,) or not np.isfinite(path).all():
            raise SystemExit(f"{name}: bad forecast {path}")
        print(f"{name}: loads and forecasts offline")


def main(argv: list[str]) -> None:
    if argv == ["--check-offline"]:
        check_offline()
        return
    if len(argv) != 1:
        raise SystemExit(__doc__)
    from huggingface_hub import snapshot_download

    for name, spec in pinned_models(Path(argv[0])).items():
        # TiRex-2 also ships its weights as model.ckpt (380 MB); it loads from model.safetensors (checked offline)
        path = snapshot_download(spec["repo"], revision=spec["revision"], ignore_patterns=["*.ckpt"])
        print(f"{name}: {spec['repo']}@{spec['revision'][:12]} -> {path}")


if __name__ == "__main__":
    main(sys.argv[1:])
