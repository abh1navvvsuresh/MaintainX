"""Rebuild the vector index from the passages stored in the database.

    python -m app.rag.reindex     # run with the API stopped (embedded Qdrant is single-process)
"""

from app.rag.index import get_index

if __name__ == "__main__":
    index = get_index()
    print(f"Re-embedded {index.rebuild()} passages")
    index.close()
