"""Pinned CPU encoder and tokenizer-based location-preserving chunking."""
from dataclasses import dataclass
from functools import lru_cache
from math import isfinite

from app.knowledge_parse import Section

MODEL = "BAAI/bge-small-en-v1.5"
REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
MAX_CHUNKS = 5000


@dataclass(frozen=True)
class Chunk:
    text: str
    heading: str | None
    page: int | None


def chunk_sections(sections: list[Section], tokenizer, size: int, overlap: int) -> list[Chunk]:
    if not 0 <= overlap < size <= 510:
        raise ValueError("invalid_chunk_configuration")
    result = []
    for section in sections:
        offsets = tokenizer(section.text, add_special_tokens=False, return_offsets_mapping=True)["offset_mapping"]
        start = 0
        while start < len(offsets):
            end = min(start + size, len(offsets))
            text = section.text[offsets[start][0]:offsets[end - 1][1]]
            if text.strip():
                result.append(Chunk(text, section.heading, section.page))
            if len(result) > MAX_CHUNKS:
                raise ValueError("chunk_limit")
            if end == len(offsets):
                break
            start = end - overlap
    if not result:
        raise ValueError("empty_chunks")
    return result


@lru_cache(maxsize=1)
def encoder():
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(MODEL, revision=REVISION, device="cpu", trust_remote_code=False,
                                model_kwargs={"use_safetensors": True}, token=False)
    if model.get_sentence_embedding_dimension() != 384:
        raise ValueError("incompatible_embedding_dimension")
    return model


def embed(model, texts: list[str]) -> list[list[float]]:
    values = []
    for start in range(0, len(texts), 16):
        values.extend(model.encode(texts[start:start + 16], batch_size=16, normalize_embeddings=True,
                                   show_progress_bar=False).tolist())
    if len(values) != len(texts) or any(len(v) != 384 or not all(map(isfinite, v)) for v in values):
        raise ValueError("invalid_embeddings")
    return values
