import os
from pathlib import Path
from typing import Any, Optional

import chromadb
from chromadb.config import Settings as ChromaSettings
from llama_index.core import Document, StorageContext, VectorStoreIndex
from llama_index.core.node_parser import SentenceSplitter
from llama_index.embeddings.google_genai import GoogleGenAIEmbedding
from llama_index.vector_stores.chroma import ChromaVectorStore

COLLECTION_NAME = "repo_docs"
ALLOWED_EXTS = {".py", ".md", ".yml", ".yaml", ".html", ".conf"}
EXCLUDED_DIRS = {
    "reports",
    "chroma_db",
    ".git",
    "__pycache__",
    ".venv",
    "venv",
    "node_modules",
}


def get_default_embed_model_name() -> str:
    return os.getenv("GEMINI_EMBED_MODEL", "gemini-embedding-001")


def load_repo_documents(repo_dir: Path) -> list[Document]:
    """Load whitelisted source and config files while excluding secrets and artifacts."""
    if not repo_dir.exists():
        return []

    documents: list[Document] = []
    for path in sorted(repo_dir.rglob("*")):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(repo_dir).parts
        if any(part in EXCLUDED_DIRS or part.startswith(".env") for part in rel_parts):
            continue
        if path.suffix.lower() not in ALLOWED_EXTS:
            continue

        rel_path = str(path.relative_to(repo_dir)).replace("\\", "/")
        text = path.read_text(encoding="utf-8", errors="ignore").strip()
        if not text:
            continue
        documents.append(
            Document(
                text=text,
                metadata={"file_path": str(path), "repo_path": rel_path},
            )
        )
    return documents


def _get_chroma_client(chroma_dir: Path) -> chromadb.ClientAPI:
    return chromadb.PersistentClient(
        path=str(chroma_dir),
        settings=ChromaSettings(anonymized_telemetry=False),
    )


def get_index_status(chroma_dir: Path) -> dict:
    """Inspect ChromaDB persistence directory without requiring an API key."""
    if not chroma_dir.exists():
        return {"index_ready": False, "indexed_chunks": 0}

    try:
        client = _get_chroma_client(chroma_dir)
        collection = client.get_collection(COLLECTION_NAME)
        count = collection.count()
        return {"index_ready": count > 0, "indexed_chunks": int(count)}
    except Exception:
        return {"index_ready": False, "indexed_chunks": 0}


def _resolve_embed_model(embed_model_name: Optional[str], embed_model: Optional[Any]) -> Any:
    if embed_model is not None:
        return embed_model
    model_name = embed_model_name or get_default_embed_model_name()
    return GoogleGenAIEmbedding(model_name=model_name)


def build_repo_index(
    repo_dir: Path,
    chroma_dir: Path,
    embed_model_name: Optional[str] = None,
    embed_model: Optional[Any] = None,
) -> dict:
    """Rebuild the ChromaDB vector index from whitelisted repository documents."""
    documents = load_repo_documents(repo_dir)
    if not documents:
        raise ValueError(f"在目錄 {repo_dir} 中找不到任何可索引的專案檔案")

    resolved_embed = _resolve_embed_model(embed_model_name, embed_model)
    splitter = SentenceSplitter(chunk_size=1024, chunk_overlap=100)

    chroma_dir.mkdir(parents=True, exist_ok=True)
    client = _get_chroma_client(chroma_dir)
    try:
        client.delete_collection(COLLECTION_NAME)
    except Exception:
        pass
    collection = client.get_or_create_collection(COLLECTION_NAME)

    vector_store = ChromaVectorStore(chroma_collection=collection)
    storage_context = StorageContext.from_defaults(vector_store=vector_store)

    VectorStoreIndex.from_documents(
        documents,
        storage_context=storage_context,
        embed_model=resolved_embed,
        transformations=[splitter],
    )

    return {
        "indexed_files": len(documents),
        "indexed_chunks": int(collection.count()),
    }


def search_project_docs(
    query: str,
    chroma_dir: Path,
    embed_model_name: Optional[str] = None,
    top_k: int = 4,
    embed_model: Optional[Any] = None,
) -> dict:
    """Retrieve the most relevant repository code/config chunks from ChromaDB."""
    status = get_index_status(chroma_dir)
    if not status["index_ready"]:
        return {
            "index_ready": False,
            "snippets": [],
            "sources": [],
            "message": "專案知識庫尚未建立索引，請先執行索引建立。",
        }

    resolved_embed = _resolve_embed_model(embed_model_name, embed_model)
    client = _get_chroma_client(chroma_dir)
    collection = client.get_collection(COLLECTION_NAME)
    vector_store = ChromaVectorStore(chroma_collection=collection)
    index = VectorStoreIndex.from_vector_store(
        vector_store=vector_store,
        embed_model=resolved_embed,
    )

    retriever = index.as_retriever(similarity_top_k=max(1, min(int(top_k), 10)))
    nodes = retriever.retrieve(query)

    snippets = []
    sources_set: set[str] = set()
    for node in nodes:
        repo_path = node.metadata.get("repo_path", "未知檔案")
        sources_set.add(repo_path)
        snippets.append(
            {
                "repo_path": repo_path,
                "score": round(float(node.score), 4) if node.score is not None else None,
                "content": node.get_content(),
            }
        )

    return {
        "index_ready": True,
        "snippets": snippets,
        "sources": sorted(sources_set),
    }
