"""
Migrate exported Chroma Cloud backup into a writable ChromaDB instance
(self-hosted CHROMA_SERVER_URL if configured, otherwise local CHROMA_PERSIST_DIRECTORY).

Usage:
    python scripts/restore_chroma_backup.py
"""
import json
import os
import sys
from urllib.parse import urlparse

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import chromadb
from app.core.settings import settings

DEFAULT_BACKUP_FILE = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "chroma_backup", "chroma_cloud_backup.json")
)


def _get_target_client():
    mode = (settings.chroma_mode or "local").strip().lower()
    if mode == "server" and settings.chroma_server_url:
        parsed = urlparse(settings.chroma_server_url)
        host = parsed.hostname or settings.chroma_server_url
        ssl = parsed.scheme == "https"
        port = parsed.port or (443 if ssl else 8000)
        headers = {}
        if settings.chroma_server_auth_token:
            headers["Authorization"] = f"Bearer {settings.chroma_server_auth_token}"
        print(f"Target: Self-hosted ChromaDB at {settings.chroma_server_url}")
        return chromadb.HttpClient(host=host, port=port, ssl=ssl, headers=headers or None)

    persist_dir = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", settings.chroma_persist_directory)
        if not os.path.isabs(settings.chroma_persist_directory)
        else settings.chroma_persist_directory
    )
    os.makedirs(persist_dir, exist_ok=True)
    print(f"Target: Local Persistent ChromaDB at {persist_dir}")
    return chromadb.PersistentClient(path=persist_dir)


def restore(backup_path: str = DEFAULT_BACKUP_FILE):
    if not os.path.exists(backup_path):
        raise FileNotFoundError(f"ChromaDB startup restore failed: backup file not found at {backup_path}")

    with open(backup_path, "r", encoding="utf-8") as f:
        backup = json.load(f)

    collections = backup.get("collections") or []
    if not collections:
        raise RuntimeError(f"ChromaDB startup restore failed: no collections found in {backup_path}")

    client = _get_target_client()

    for col_data in collections:
        name = col_data["name"]
        col_meta = col_data.get("metadata")
        ids = col_data["ids"]
        documents = col_data["documents"]
        metadatas = col_data["metadatas"]
        embeddings = col_data["embeddings"]

        kwargs = {"name": name}
        if col_meta:
            kwargs["metadata"] = col_meta
        collection = client.get_or_create_collection(**kwargs)

        if ids:
            collection.upsert(
                ids=ids,
                documents=documents,
                metadatas=metadatas,
                embeddings=embeddings,
            )

        # Post-migration verification
        actual_count = collection.count()
        verified = collection.get(ids=ids, include=["documents", "metadatas", "embeddings"])
        verified_embeddings = verified.get("embeddings")
        emb_count = len(verified_embeddings) if verified_embeddings is not None else 0
        emb_dim = len(verified_embeddings[0]) if emb_count > 0 else 0

        assert actual_count >= len(ids), f"Count mismatch for '{name}': {actual_count} < {len(ids)}"
        assert verified.get("ids") == ids, f"ID mismatch for '{name}'"
        assert verified.get("documents") == documents, f"Document content mismatch for '{name}'"
        assert verified.get("metadatas") == metadatas, f"Metadata mismatch for '{name}'"
        assert emb_count == len(ids), f"Embedding count mismatch for '{name}'"
        assert emb_dim == col_data["embedding_dimension"], (
            f"Embedding dimension mismatch: {emb_dim} != {col_data['embedding_dimension']}"
        )

        print(
            f"Verified '{name}': count={actual_count}, ids={len(ids)}, "
            f"embedding_dim={emb_dim}, metadata_ok=True"
        )


if __name__ == "__main__":
    restore()
