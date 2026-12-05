"""One local embedding space for both documents and queries. Never uses a BYOK credential."""

import hashlib
import math
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Protocol

from app.config import get_settings

MODEL = "BAAI/bge-small-zh-v1.5"
DIMENSIONS = 512


class EmbeddingError(Exception):
    def __init__(self) -> None:
        super().__init__("本地语义模型尚未就绪，请联系管理员准备模型；普通搜索仍可使用")


class Embedder(Protocol):
    @property
    def model_key(self) -> str: ...
    def encode(self, texts: list[str], *, query: bool = False) -> list[list[float]]: ...


def normalized(value: list[float]) -> list[float]:
    if len(value) != DIMENSIONS or not all(math.isfinite(n) for n in value):
        raise EmbeddingError()
    norm = math.sqrt(sum(n * n for n in value))
    if norm < 1e-12:
        raise EmbeddingError()
    return [n / norm for n in value]


class LocalEmbedder:
    def __init__(self, directory: str, threads: int):
        self.directory, self.threads = Path(directory), threads
        self.lock = Lock()
        self._model: object | None = None
        self._key = ""

    @property
    def model_key(self) -> str:
        self.load()
        return self._key

    def load(self) -> None:
        with self.lock:
            if self._model is not None:
                return
            try:
                from fastembed import TextEmbedding

                # Runtime cannot download models or execute remote model code.
                files = sorted(
                    p
                    for p in self.directory.rglob("*")
                    if p.is_file() and p.suffix in {".onnx", ".json", ".txt"}
                )
                if not any(p.suffix == ".onnx" for p in files):
                    raise EmbeddingError()
                digest = hashlib.sha256()
                for path in files:
                    digest.update(path.relative_to(self.directory).as_posix().encode())
                    with path.open("rb") as handle:
                        while block := handle.read(1024 * 1024):
                            digest.update(block)
                model = TextEmbedding(
                    model_name=MODEL,
                    specific_model_path=str(self.directory),
                    local_files_only=True,
                    threads=self.threads,
                )
                self._key = f"bge-small-zh-512/fastembed090-window360-v1/{digest.hexdigest()}"
                self._model = model
            except Exception:
                raise EmbeddingError() from None

    def encode(self, texts: list[str], *, query: bool = False) -> list[list[float]]:
        self.load()
        try:
            from fastembed import TextEmbedding

            assert isinstance(self._model, TextEmbedding)
            # Cover the whole source chunk, rather than silently truncate at 512 tokens.
            windows, sizes = [], []
            for text in texts:
                if not text.strip() or len(text) > 5000:
                    raise EmbeddingError()
                parts = [text[start : start + 360] for start in range(0, len(text), 300)]
                sizes.append(len(parts))
                windows.extend(parts)
            with self.lock:
                method = self._model.query_embed if query else self._model.passage_embed
                vectors = [v.tolist() for v in method(windows, batch_size=16)]
            result, offset = [], 0
            for size in sizes:
                group = vectors[offset : offset + size]
                if len(group) != size:
                    raise EmbeddingError()
                result.append(
                    normalized([sum(v[i] for v in group) / size for i in range(DIMENSIONS)])
                )
                offset += size
            return result
        except Exception:
            raise EmbeddingError() from None


@lru_cache
def get_embedder() -> Embedder:
    config = get_settings()
    return LocalEmbedder(config.embedding_model_dir, config.embedding_threads)
