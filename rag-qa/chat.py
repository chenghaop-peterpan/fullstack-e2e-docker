import os
from pathlib import Path
from dotenv import load_dotenv
import chromadb
from chromadb.config import Settings as ChromaSettings
from llama_index.core import VectorStoreIndex, Settings
from llama_index.vector_stores.chroma import ChromaVectorStore
from llama_index.llms.google_genai import GoogleGenAI
from llama_index.embeddings.google_genai import GoogleGenAIEmbedding

RAG_DIR = Path(__file__).resolve().parent
REPO_ROOT = Path(os.getenv("REPO_ROOT_DIR", str(RAG_DIR.parent))).resolve()
CHROMA_PATH = Path(os.getenv("CHROMA_DIR", str(RAG_DIR / "chroma_db"))).resolve()
LLM_MODEL = os.getenv("GEMINI_LLM_MODEL", "gemini-3.5-flash-lite")
EMBED_MODEL = os.getenv("GEMINI_EMBED_MODEL", "gemini-embedding-001")

load_dotenv(REPO_ROOT / ".env")

if not os.getenv("GEMINI_API_KEY"):
    raise ValueError("❌ 找不到 GEMINI_API_KEY，請確認專案根目錄的 .env 檔案已設定 GEMINI_API_KEY！")


def start_chat():
    if not CHROMA_PATH.exists():
        print("⚠️ 尚未建立向量索引，請先執行：python rag-qa/ingest.py")
        return

    # 設定 Gemini LLM 與 Embedding 模型
    Settings.llm = GoogleGenAI(model=LLM_MODEL)
    Settings.embed_model = GoogleGenAIEmbedding(model_name=EMBED_MODEL)

    # 載入本地 Chroma 向量庫
    db = chromadb.PersistentClient(
        path=str(CHROMA_PATH),
        settings=ChromaSettings(anonymized_telemetry=False),
    )
    chroma_collection = db.get_or_create_collection("repo_docs")
    vector_store = ChromaVectorStore(chroma_collection=chroma_collection)

    index = VectorStoreIndex.from_vector_store(vector_store=vector_store)
    query_engine = index.as_query_engine(similarity_top_k=4)

    print("=" * 60)
    print("🤖 Fullstack E2E Docker 專案 AI 程式碼助手已啟動！")
    print("💡 你可以問：")
    print("   - 這個專案的 Nginx 是怎麼反向代理轉發 API 請求的？")
    print("   - Playwright E2E 測試腳本驗證了哪四個 CRUD 步驟？")
    print("   - GitHub Actions CI 是如何啟動這四個容器的？")
    print("輸入 'exit' 或 'quit' 離開對話。")
    print("=" * 60)

    while True:
        try:
            question = input("\n🙋 請輸入問題 > ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\n👋 已結束對話。")
            break

        if not question:
            continue
        if question.lower() in {"exit", "quit", "q"}:
            print("👋 已結束對話。")
            break

        print("🔍 正在檢索專案程式碼並生成回答...")
        prompt = (
            "請使用繁體中文回答，並根據檢索到的專案程式碼與設定檔精準說明：\n"
            f"{question}"
        )
        response = query_engine.query(prompt)

        print(f"\n🤖 回答：\n{response.response}")

        # 印出引用的專案檔案來源（去重複）
        sources = sorted({
            node.metadata.get("repo_path", "未知檔案")
            for node in response.source_nodes
        })
        if sources:
            print("\n📌 參考專案檔案：")
            for src in sources:
                print(f"   - {src}")


if __name__ == "__main__":
    start_chat()