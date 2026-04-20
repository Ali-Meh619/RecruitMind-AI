from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Lock
from typing import Any

import numpy as np

from app.config import Settings


@dataclass(slots=True)
class VectorRecord:
    record_id: str
    kind: str
    owner_id: str
    text: str
    metadata: dict[str, Any]
    embedding: list[float]


class VectorStore(ABC):
    @abstractmethod
    def upsert_records(self, records: list[VectorRecord]) -> None:
        raise NotImplementedError

    @abstractmethod
    def delete_records(self, *, kind: str, owner_id: str) -> None:
        raise NotImplementedError

    @abstractmethod
    def similarity_search(
        self,
        *,
        kind: str,
        owner_id: str | None,
        query_embedding: list[float],
        top_k: int = 5,
        metadata_filter: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        raise NotImplementedError


class MemoryVectorStore(VectorStore):
    """In-process cosine search with kind/owner indexes so scans skip unrelated vectors."""

    def __init__(self, storage_path: Path) -> None:
        self.storage_path = storage_path
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = Lock()
        self._records: list[VectorRecord] = self._load()
        self._by_kind: dict[str, list[VectorRecord]] = {}
        self._by_kind_owner: dict[tuple[str, str], list[VectorRecord]] = {}
        self._rebuild_indexes()

    def _rebuild_indexes(self) -> None:
        by_kind: dict[str, list[VectorRecord]] = {}
        by_owner: dict[tuple[str, str], list[VectorRecord]] = {}
        for record in self._records:
            by_kind.setdefault(record.kind, []).append(record)
            by_owner.setdefault((record.kind, record.owner_id), []).append(record)
        self._by_kind = by_kind
        self._by_kind_owner = by_owner

    def _load(self) -> list[VectorRecord]:
        if not self.storage_path.exists():
            return []
        data = json.loads(self.storage_path.read_text(encoding="utf-8"))
        return [VectorRecord(**record) for record in data]

    def _save(self) -> None:
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        serializable = [asdict(record) for record in self._records]
        self.storage_path.write_text(json.dumps(serializable, indent=2), encoding="utf-8")

    def upsert_records(self, records: list[VectorRecord]) -> None:
        with self._lock:
            lookup = {(record.kind, record.owner_id, record.record_id): record for record in self._records}
            for record in records:
                lookup[(record.kind, record.owner_id, record.record_id)] = record
            self._records = list(lookup.values())
            self._rebuild_indexes()
            self._save()

    def delete_records(self, *, kind: str, owner_id: str) -> None:
        with self._lock:
            self._records = [record for record in self._records if not (record.kind == kind and record.owner_id == owner_id)]
            self._rebuild_indexes()
            self._save()

    def _records_for_search(self, *, kind: str, owner_id: str | None) -> list[VectorRecord]:
        if owner_id:
            return self._by_kind_owner.get((kind, owner_id), [])
        return self._by_kind.get(kind, [])

    @staticmethod
    def _similarity_top_k(
        records: list[VectorRecord],
        query_embedding: list[float],
        *,
        top_k: int,
        metadata_filter: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        if not records:
            return []
        filtered: list[VectorRecord] = []
        for record in records:
            if metadata_filter and not all(record.metadata.get(key) == value for key, value in metadata_filter.items()):
                continue
            filtered.append(record)
        if not filtered:
            return []

        query = np.asarray(query_embedding, dtype=np.float64)
        qn = float(np.linalg.norm(query))
        if qn == 0.0:
            return []

        matrix = np.asarray([rec.embedding for rec in filtered], dtype=np.float64)
        # Cosine similarity: (M @ q) / (||M|| * ||q||)
        dots = matrix @ query
        norms = np.linalg.norm(matrix, axis=1)
        denom = norms * qn
        with np.errstate(divide="ignore", invalid="ignore"):
            scores = np.where(denom > 0, dots / denom, 0.0)

        order = np.argsort(-scores)[:top_k]
        out: list[dict[str, Any]] = []
        for idx in order:
            rec = filtered[int(idx)]
            out.append(
                {
                    "record_id": rec.record_id,
                    "owner_id": rec.owner_id,
                    "text": rec.text,
                    "metadata": rec.metadata,
                    "score": float(scores[int(idx)]),
                }
            )
        return out

    def similarity_search(
        self,
        *,
        kind: str,
        owner_id: str | None,
        query_embedding: list[float],
        top_k: int = 5,
        metadata_filter: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        with self._lock:
            candidates = self._records_for_search(kind=kind, owner_id=owner_id)
            # Copy list so callers never see a mutated mid-search snapshot
            candidates = list(candidates)
        return self._similarity_top_k(
            candidates,
            query_embedding,
            top_k=top_k,
            metadata_filter=metadata_filter,
        )


class ChromaVectorStore(VectorStore):
    def __init__(self, storage_dir: Path) -> None:
        import chromadb

        self.client = chromadb.PersistentClient(path=storage_dir.as_posix())
        self.resume_collection = self.client.get_or_create_collection("resume_chunks")
        self.job_collection = self.client.get_or_create_collection("job_chunks")

    def _collection_for_kind(self, kind: str):
        return self.resume_collection if kind == "resume" else self.job_collection

    def upsert_records(self, records: list[VectorRecord]) -> None:
        grouped: dict[str, list[VectorRecord]] = {"resume": [], "job": []}
        for record in records:
            grouped.setdefault(record.kind, []).append(record)

        for kind, batch in grouped.items():
            if not batch:
                continue
            collection = self._collection_for_kind(kind)
            ids = [record.record_id for record in batch]
            collection.upsert(
                ids=ids,
                embeddings=[record.embedding for record in batch],
                documents=[record.text for record in batch],
                metadatas=[{"owner_id": record.owner_id, **record.metadata} for record in batch],
            )

    def delete_records(self, *, kind: str, owner_id: str) -> None:
        collection = self._collection_for_kind(kind)
        collection.delete(where={"owner_id": owner_id})

    def similarity_search(
        self,
        *,
        kind: str,
        owner_id: str | None,
        query_embedding: list[float],
        top_k: int = 5,
        metadata_filter: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        collection = self._collection_for_kind(kind)
        where = dict(metadata_filter or {})
        if owner_id:
            where["owner_id"] = owner_id
        response = collection.query(query_embeddings=[query_embedding], n_results=top_k, where=where or None)

        results: list[dict[str, Any]] = []
        ids = response.get("ids", [[]])[0]
        docs = response.get("documents", [[]])[0]
        metas = response.get("metadatas", [[]])[0]
        distances = response.get("distances", [[]])[0]

        for record_id, text, metadata, distance in zip(ids, docs, metas, distances):
            score = 1 - float(distance) if distance is not None else 0.0
            results.append(
                {
                    "record_id": record_id,
                    "owner_id": metadata.get("owner_id"),
                    "text": text,
                    "metadata": metadata,
                    "score": score,
                }
            )
        return results


def build_vector_store(settings: Settings) -> VectorStore:
    if settings.vector_store == "chroma":
        try:
            return ChromaVectorStore(settings.vector_path)
        except Exception:
            pass
    return MemoryVectorStore(settings.vector_path / "index.json")
