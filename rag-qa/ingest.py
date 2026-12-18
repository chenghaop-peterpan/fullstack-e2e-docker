import os
from pathlib import Path
from dotenv import load_dotenv
import chromadb
from chromadb.config import Settings as ChromaSettings
from llama_index.core import Document, VectorStoreIndex, StorageContext, Settings
from llama_index.core.node_parser import SentenceSplitter
from llama_index.vector_stores.chroma import ChromaVectorStore
from llama_index.embeddings.google_genai import GoogleGenAIEmbedding

# 自動定位路徑：rag-qa/ 的上一層即為 fullstack-e2e-docker 專案根目錄
RAG_DIR = Path(__file__).resolve().parent
REPO_ROOT = Path(os.getenv("REPO_ROOT_DIR", str(RAG_DIR.parent))).resolve()
CHROMA_PATH = Path(os.getenv("CHROMA_DIR", str(RAG_DIR / "chroma_db"))).resolve()
EMBED_MODEL = os.getenv("GEMINI_EMBED_MODEL", "gemini-embedding-001")

ALLOWED_EXTS = {".py", ".md", ".yml", ".yaml", ".html", ".conf"}
EXCLUDED_DIRS = {"reports", "chroma_db", ".git", "__pycache__", ".venv", "venv"}

# 載入根目錄的 .env（讀取 GEMINI_API_KEY）
load_dotenv(REPO_ROOT / ".env")

if not os.getenv("GEMINI_API_KEY"):
    raise ValueError("❌ 找不到 GEMINI_API_KEY，請確認專案根目錄的 .env 檔案已設定 GEMINI_API_KEY！")


def load_repo_documents(repo_root: Path) -> list[Document]:
    documents: list[Document] = []
    for path in sorted(repo_root.rglob("*")):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(repo_root).parts
        if any(part in EXCLUDED_DIRS or part.startswith(".env") for part in rel_parts):
            continue
        if path.suffix.lower() not in ALLOWED_EXTS:
            continue

        rel_path = str(path.relative_to(repo_root)).replace("\\", "/")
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


def build_index():
    print(f"📂 開始掃描 GitHub 專案目錄：{REPO_ROOT}")

    # 設定 Gemini Embedding 模型與通用文字/程式碼切分器
    Settings.embed_model = GoogleGenAIEmbedding(model_name=EMBED_MODEL)
    Settings.node_parser = SentenceSplitter(chunk_size=1024, chunk_overlap=100)

    documents = load_repo_documents(REPO_ROOT)

    print(f"📄 共載入 {len(documents)} 個專案檔案，正在建立 Chroma 本地向量資料庫（模型：{EMBED_MODEL}）...")

    # 初始化本地 ChromaDB（持久化儲存於 rag-qa/chroma_db）
    CHROMA_PATH.mkdir(parents=True, exist_ok=True)
    db = chromadb.PersistentClient(
        path=str(CHROMA_PATH),
        settings=ChromaSettings(anonymized_telemetry=False),
    )
    # 每次重新 ingest 時清空舊集合，確保索引與最新程式碼同步
    try:
        db.delete_collection("repo_docs")
    except Exception:
        pass
    chroma_collection = db.get_or_create_collection("repo_docs")

    vector_store = ChromaVectorStore(chroma_collection=chroma_collection)
    storage_context = StorageContext.from_defaults(vector_store=vector_store)

    VectorStoreIndex.from_documents(
        documents,
        storage_context=storage_context,
        show_progress=True,
    )

    print(f"✅ 知識庫建立完成！向量索引已儲存至：{CHROMA_PATH}")


if __name__ == "__main__":
    build_index()