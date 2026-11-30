import os
from pathlib import Path
from dotenv import load_dotenv
import chromadb
from llama_index.core import VectorStoreIndex, SimpleDirectoryReader, StorageContext, Settings
from llama_index.core.node_parser import SentenceSplitter
from llama_index.vector_stores.chroma import ChromaVectorStore
from llama_index.embeddings.google_genai import GoogleGenAIEmbedding

# 自動定位路徑：rag-qa/ 的上一層即為 fullstack-e2e-docker 專案根目錄
RAG_DIR = Path(__file__).resolve().parent
REPO_ROOT = RAG_DIR.parent
CHROMA_PATH = RAG_DIR / "chroma_db"

# 載入根目錄的 .env（讀取 GEMINI_API_KEY）
load_dotenv(REPO_ROOT / ".env")

if not os.getenv("GEMINI_API_KEY"):
    raise ValueError("❌ 找不到 GEMINI_API_KEY，請確認專案根目錄的 .env 檔案已設定 GEMINI_API_KEY！")


def build_index():
    print(f"📂 開始掃描 GitHub 專案目錄：{REPO_ROOT}")

    # 設定 Gemini Embedding 模型與通用文字/程式碼切分器
    Settings.embed_model = GoogleGenAIEmbedding(model_name="text-embedding-004")
    Settings.node_parser = SentenceSplitter(chunk_size=1024, chunk_overlap=100)

    # 讀取專案內所有核心程式碼與設定檔，排除測試產物與快取目錄
    reader = SimpleDirectoryReader(
        input_dir=str(REPO_ROOT),
        recursive=True,
        required_exts=[".py", ".md", ".yml", ".yaml", ".html", ".conf"],
        exclude=[
            "**/reports/**",
            "**/chroma_db/**",
            "**/.git/**",
            "**/__pycache__/**",
            "**/.venv/**",
            "**/venv/**",
        ],
    )
    documents = reader.load_data()

    # 將絕對路徑轉換成相對於 GitHub Repo 根目錄的乾淨路徑（方便問答時顯示來源）
    for doc in documents:
        full_path = Path(doc.metadata.get("file_path", ""))
        try:
            doc.metadata["repo_path"] = str(full_path.relative_to(REPO_ROOT)).replace("\\", "/")
        except ValueError:
            doc.metadata["repo_path"] = full_path.name

    print(f"📄 共載入 {len(documents)} 個專案檔案，正在建立 Chroma 本地向量資料庫...")

    # 初始化本地 ChromaDB（持久化儲存於 rag-qa/chroma_db）
    db = chromadb.PersistentClient(path=str(CHROMA_PATH))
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