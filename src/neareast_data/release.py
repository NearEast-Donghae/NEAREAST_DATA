import hashlib
import json
import math
from pathlib import Path

from neareast_api.db.metadata import metadata
from neareast_api.db.seed import readPayload


def validateSourceManifest(root: Path) -> int:
    manifest = json.loads((root / "sources/manifest.json").read_text(encoding="utf-8"))
    sourceRoot = (root / "sources").resolve()
    for record in manifest["files"]:
        sourcePath = (root / record["file"]).resolve()
        if not sourcePath.is_relative_to(sourceRoot):
            raise ValueError("Manifest path escapes sources directory")
        sourceBytes = sourcePath.read_bytes()
        if hashlib.sha256(sourceBytes).hexdigest() != record["sha256"]:
            raise ValueError(f"Source checksum mismatch: {record['file']}")
        if len(sourceBytes) != record["bytes"]:
            raise ValueError(f"Source size mismatch: {record['file']}")
    return len(manifest["files"])


def validateRelease(root: Path) -> dict:
    seedPath = root / "neareast.seed.gz"
    payload = readPayload(seedPath)
    release = payload["release"]
    tables = payload["tables"]
    for tableName, records in tables.items():
        table = metadata.tables[tableName]
        columnNames = {column.name for column in table.columns}
        identities = set()
        for record in records:
            if set(record) != columnNames:
                raise ValueError(f"Seed columns do not match {tableName}")
            identity = tuple(record[column.name] for column in table.primary_key.columns)
            if identity in identities:
                raise ValueError(f"Duplicate seed identity in {tableName}")
            identities.add(identity)

    dimensions = release["embeddingDimensions"]
    if dimensions != 1536:
        raise ValueError("Backend requires 1536-dimensional embeddings")
    documentIds = {record["id"] for record in tables["knowledge_documents"]}
    embeddedIds = set()
    chunkPositions = set()
    for chunk in tables["knowledge_chunks"]:
        if chunk["document_id"] not in documentIds:
            raise ValueError("Embedding refers to a missing document")
        chunkIdentity = (chunk["document_id"], chunk["position"])
        if chunkIdentity in chunkPositions:
            raise ValueError("Duplicate document chunk position")
        chunkPositions.add(chunkIdentity)
        if chunk["embedding_model"] != release["embeddingModel"]:
            raise ValueError("Embedding model differs from release metadata")
        vector = chunk["embedding"]
        if not isinstance(vector, list) or len(vector) != dimensions or any(
            not isinstance(value, (int, float)) or not math.isfinite(value) for value in vector
        ):
            raise ValueError("Invalid embedding vector")
        embeddedIds.add(chunk["document_id"])
    searchableIds = {
        record["id"] for record in tables["knowledge_documents"]
        if not (record["id"].startswith("seed-preserved:") and not record["source_url"])
    }
    if searchableIds - embeddedIds:
        raise ValueError("Searchable documents are missing embeddings")

    return {
        "seedSha256": hashlib.sha256(seedPath.read_bytes()).hexdigest(),
        "sourceFilesVerified": validateSourceManifest(root),
        "counts": {name: len(records) for name, records in tables.items()},
        "embeddingModel": release["embeddingModel"],
        "embeddingDimensions": dimensions,
        "requiredRevision": release["requiredRevision"],
        "databaseChecked": False,
    }
