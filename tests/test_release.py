import hashlib
import json
from pathlib import Path

import pytest

from neareast_data.release import validateRelease, validateSourceManifest


def testCommittedReleaseContainsCompletePublicVectorsAndUnchangedSources():
    report = validateRelease(Path(__file__).resolve().parents[1])
    assert report["sourceFilesVerified"] > 0
    assert report["counts"]["knowledge_documents"] > 0
    assert report["embeddingModel"] == "text-embedding-3-large"
    assert report["embeddingDimensions"] == 1536
    assert not report["databaseChecked"]


def testSourceChangesAndPathEscapeAreRejected(tmp_path):
    sourceRoot = tmp_path / "sources"
    sourceRoot.mkdir()
    sourcePath = sourceRoot / "example.txt"
    sourcePath.write_bytes(b"original")
    record = {"file": "sources/example.txt", "bytes": 8,
              "sha256": hashlib.sha256(b"original").hexdigest()}
    manifestPath = sourceRoot / "manifest.json"
    manifestPath.write_text(json.dumps({"files": [record]}), encoding="utf-8")
    assert validateSourceManifest(tmp_path) == 1
    sourcePath.write_bytes(b"modified")
    with pytest.raises(ValueError, match="checksum"):
        validateSourceManifest(tmp_path)
    record["file"] = "../outside.txt"
    manifestPath.write_text(json.dumps({"files": [record]}), encoding="utf-8")
    with pytest.raises(ValueError, match="escapes"):
        validateSourceManifest(tmp_path)
