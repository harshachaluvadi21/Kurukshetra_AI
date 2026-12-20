import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.rag.vectorstore.chroma import ChromaVectorStore


def clear_chroma():
    print("Connecting to ChromaDB...")
    store = ChromaVectorStore()
    if store.is_cloud_readonly:
        raise RuntimeError(
            "Cannot delete collection in legacy Chroma Cloud read-only mode. "
            "Set CHROMA_MODE=local (or server) to manage collections."
        )

    collection_name = "kurukshetra_knowledge"
    try:
        store.client.delete_collection(name=collection_name)
        print(f"Collection '{collection_name}' deleted successfully.")
    except Exception as e:
        print(f"Error deleting collection: {e}")


if __name__ == "__main__":
    clear_chroma()
