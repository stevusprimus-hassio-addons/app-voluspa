"""Explicit setup only. Inference never downloads models."""
import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen
from shutil import copyfileobj

ROOT = Path(__file__).parent / "models"
BASE = "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models"
MODELS = {
    "yunet": ("face_detection_yunet", "2023mar",
              "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"),
    "sface": ("face_recognition_sface", "2021dec",
              "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"),
}


def verify(path, expected):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError(f"Unexpected model checksum for {path}")


def model(name):
    path = ROOT / f"{name}.onnx"
    verify(path, MODELS[name][2])
    return str(path)


if __name__ == "__main__":
    ROOT.mkdir(exist_ok=True)
    for name, (folder, version, digest) in MODELS.items():
        dest = ROOT / f"{name}.onnx"
        if not dest.exists():
            url = f"{BASE}/{folder}/{folder}_{version}.onnx"
            with NamedTemporaryFile(dir=ROOT, delete=False) as tmp:
                path = Path(tmp.name)
            try:
                with urlopen(url, timeout=60) as source, path.open("wb") as out:
                    copyfileobj(source, out)
                verify(path, digest)
                path.replace(dest)
            finally:
                path.unlink(missing_ok=True)
        print("Verified", model(name))
