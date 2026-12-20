import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.core.settings import settings
from app.rag.vectorstore.chroma import ChromaVectorStore


def test_chroma():
    print("==========================================================")
    print(" CHROMADB VALIDATION ")
    print("==========================================================")

    start_time = time.time()
    try:
        store = ChromaVectorStore()
        if store.is_cloud_readonly:
            mode = "Legacy Chroma Cloud (Read-Only)"
        elif settings.chroma_server_url:
            mode = f"Self-Hosted ChromaDB ({settings.chroma_server_url})"
        else:
            mode = f"Local Persistent ChromaDB ({store.persist_directory})"

        heartbeat = store.client.heartbeat()
        latency = time.time() - start_time

        print(f"Mode: {mode}")
        print("PASS")
        print(f"Latency: {latency:.2f}s")
        print(f"Heartbeat: {heartbeat}")

    except Exception as e:
        print("FAIL")
        print(f"Error Details: {str(e)}")
        sys.exit(1)


if __name__ == "__main__":
    test_chroma()
