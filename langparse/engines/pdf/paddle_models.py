"""Fetch pinned Paddle inference packages into the selected model directory."""

import hashlib
import logging
import shutil
import tarfile
from collections.abc import Iterable
from http.client import HTTPException
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from threading import Lock
from urllib.request import urlopen

_BASE = "https://paddle-model-ecology.bj.bcebos.com/paddlex/official_inference_model/paddle3.0.0"
FILES = ("inference.json", "inference.pdiparams", "inference.yml")
_LOCK = Lock()
_LOG = logging.getLogger(__name__)

# SHA-256 of <name>_infer.tar and extracted byte counts in FILES order.
_PACKAGES = {
    "PP-DocBlockLayout": (
        "b31a30c65d289e4a550e46d69edf2d8bbb13263c5331289ab21f9af487205e1f",
        (1081363, 128841073, 1619),
    ),
    "PP-DocLayout_plus-L": (
        "80fff9c2fb598ca27380a48e733ac47ba022aaf06706ea9c39273ae63d7940dc",
        (1081621, 129307978, 1838),
    ),
    "PP-LCNet_x1_0_doc_ori": (
        "282337df5c41f7cdf8dacd5acf71fddfdc10218399f4b318463c17f4eae96c97",
        (104441, 6754166, 766),
    ),
    "PP-LCNet_x1_0_table_cls": (
        "d00942b82838dd00b8a04f4db4f5cc0c146d27f4a56eb2fd3986de86e3e844bf",
        (104441, 6743918, 762),
    ),
    "PP-LCNet_x1_0_textline_ori": (
        "6171f69605215a85624d650e9079fa45f7c3eaf944296181bcc5395bf3ddc7f6",
        (104399, 6743918, 735),
    ),
    "PP-OCRv6_small_det": (
        "bfb7c1e59f0faa6b540ebdca93aea3f4b1f2477805b389fbee117820d68fe9f5",
        (229307, 9817888, 885),
    ),
    "PP-OCRv6_small_rec": (
        "da460f968ce9f88325ac3a34fa302077d6e9b0dcefb16ba3137cd7796f879d06",
        (208004, 21074618, 150579),
    ),
    "RT-DETR-L_wired_table_cell_det": (
        "da4a5ec40f1d86fd00aa6dc739e8e9d18a575b9960c0798be3ec93c47025074d",
        (1081363, 128841073, 1630),
    ),
    "RT-DETR-L_wireless_table_cell_det": (
        "6f0a78b0444fb0e50f7762a78c15ca38df6402b814558ef00dbcb1f5fc2a5a3d",
        (1081363, 128841073, 1633),
    ),
    "SLANeXt_wired": (
        "9803e7fb73f895846184ce18208503ca041b57f7d2cac6145bb302c76476f609",
        (959302, 364771513, 2066),
    ),
    "SLANet_plus": (
        "68526c5c6573a8a17cdc14805e026f11c2545e42d89a1317bb58d3e1e4b58318",
        (315660, 7666515, 2035),
    ),
}


def _complete(directory: Path, sizes: tuple[int, ...]) -> bool:
    return all(
        (directory / filename).is_file() and (directory / filename).stat().st_size == size
        for filename, size in zip(FILES, sizes, strict=True)
    )


def _download(url: str, archive: Path, expected: str, limit: int):
    digest = hashlib.sha256()
    with urlopen(url, timeout=90) as response, archive.open("wb") as stream:
        while chunk := response.read(1024 * 1024):
            if stream.tell() + len(chunk) > limit:
                raise ValueError("oversized model archive")
            stream.write(chunk)
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise ValueError("model archive SHA-256 mismatch")


def _present(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0


def _install(root: Path, name: str, *, custom: bool):
    digest, sizes = _PACKAGES[name]
    target = root / name
    # Explicit directories may hold custom weights of different sizes.
    if custom and all(_present(target / filename) for filename in FILES):
        return
    if not custom and _complete(target, sizes):
        return

    url = f"{_BASE}/{name}_infer.tar"
    _LOG.info("Downloading %s to %s", url, target)
    with TemporaryDirectory(dir=root) as tmp:
        staging = Path(tmp)
        archive = staging / "model.tar"
        for attempt in range(3):
            try:
                _download(url, archive, digest, sum(sizes) + 16 * 1024 * 1024)
                break
            except (OSError, HTTPException, ValueError) as exc:
                if attempt == 2:
                    raise RuntimeError(
                        f"Cannot download {url} to {target}: {exc}. Retry or set "
                        "LANGPARSE_PADDLE_MODEL_DIR to a local model directory."
                    ) from exc

        # Never extract archive paths or links. Only publish verified files.
        with tarfile.open(archive, "r:") as package:
            for member in package:
                path = PurePosixPath(member.name)
                if not member.isfile() or path.parts != (f"{name}_infer", path.name):
                    continue
                if path.name in FILES:
                    with (
                        package.extractfile(member) as src,
                        (staging / path.name).open("wb") as dst,
                    ):
                        shutil.copyfileobj(src, dst)
        if not _complete(staging, sizes):
            raise ValueError(f"Incomplete Paddle model package: {name}")
        target.mkdir(exist_ok=True)
        for filename in FILES:
            if not custom or not _present(target / filename):
                (staging / filename).replace(target / filename)


def model_root(model_dir: str | Path | None) -> Path:
    if model_dir:
        return Path(model_dir).expanduser().resolve()
    return Path.home() / ".cache" / "langparse" / "paddle"


def ensure_models(names: Iterable[str], model_dir: str | Path | None = None) -> Path:
    root = model_root(model_dir)
    with _LOCK:
        root.mkdir(parents=True, exist_ok=True)
        for name in names:
            _install(root, name, custom=bool(model_dir))
    return root
