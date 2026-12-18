# RAG 專案程式碼問答助手 CLI (`rag-qa`)

本目錄提供本地與容器化兩種方式，利用 **LlamaIndex + ChromaDB + Google Gemini (`gemini-3.5-flash-lite` / `gemini-embedding-001`)** 對專案程式碼與設定檔建立向量索引並進行互動式問答。

## 前置準備

1. 確認專案根目錄已有 `.env` 並設定有效的 `GEMINI_API_KEY`（可參考根目錄 `.env.example`）。
2. 本機建議使用 **Python 3.12**（因 `llama-index-core==0.12.15` 相依套件對 Python 3.14 Windows 支援尚不完整；若本機沒有 Python 3.12，建議直接使用下方 Docker 方式）。

## 方式 A：使用 Docker 執行（推薦，免本機環境問題）

在 `fullstack-e2e-docker/` 根目錄執行：

```bash
# 1. 建置 rag-qa 映像檔
docker build -t fullstack-rag-qa ./rag-qa

# 2. 掃描專案並建立 Chroma 向量索引（輸出至 ./rag-qa/chroma_db）
docker run --rm --env-file .env -e REPO_ROOT_DIR=/repo -e CHROMA_DIR=/repo/rag-qa/chroma_db -v "${PWD}:/repo" fullstack-rag-qa python /repo/rag-qa/ingest.py

# 3. 啟動互動式問答 CLI
docker run --rm -it --env-file .env -e REPO_ROOT_DIR=/repo -e CHROMA_DIR=/repo/rag-qa/chroma_db -v "${PWD}:/repo" fullstack-rag-qa python /repo/rag-qa/chat.py
```

## 方式 B：在本機 Python 3.12 環境執行

```bash
cd rag-qa
python -m venv .venv
# Windows: .venv\Scripts\activate | macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

python ingest.py
python chat.py
```

## 可調環境變數

| 變數 | 預設值 | 說明 |
| :--- | :--- | :--- |
| `GEMINI_API_KEY` | 必填 | Google Gemini API 金鑰 |
| `GEMINI_LLM_MODEL` | `gemini-3.5-flash-lite` | 問答推論模型 |
| `GEMINI_EMBED_MODEL` | `gemini-embedding-001` | 向量嵌入模型 |
| `REPO_ROOT_DIR` | 上層目錄 | 掃描建立索引的專案路徑 |
| `CHROMA_DIR` | `rag-qa/chroma_db` | ChromaDB 持久化目錄 |
