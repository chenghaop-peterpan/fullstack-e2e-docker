# 🚀 Fullstack Expense Manager, AI RAG & Playwright E2E Docker Architecture

這是一個結合 **全端 CRUD 應用（Nginx + FastAPI + PostgreSQL）**、**AI 助手（ChromaDB 專案程式碼 RAG ＋ SQLAlchemy 唯讀 Tool Calling）** 與 **端對端自動化驗證（Playwright E2E）** 的多容器微服務架構專案。透過單一 `docker-compose.yml` 編排核心容器，實現「一鍵啟動環境 ➔ 反向代理無跨域通訊 ➔ 資料庫持久化 ➔ RAG 與資料庫問答 ➔ 自動化瀏覽器驗證並匯出截圖報告」的完整工程閉環。

---

## 🏗️ 系統架構與容器分工

| 容器服務 | 技術選型 | 核心職責 | 網路與 Port 配置 |
| :--- | :--- | :--- | :--- |
| **`db`** | `postgres:16-alpine` | 儲存消費紀錄資料，搭配 Named Volume 持久化 | 僅內部網路 `5432`（不對外暴露） |
| **`api`** | `Python FastAPI` + `ChromaDB` + `Gemini` | 提供 CRUD REST API、專案知識庫 RAG (`/ai/ingest`) 與唯讀 Tool Calling (`/ai/chat`) | 內部 `8000` / 本機映射 `8030` |
| **`web`** | `Nginx` + HTML/JS | 託管前端 SPA 介面（含 AI 助手面板），將 `/api/` 反向代理轉發至後端 | 對外映射本機 **`8080:80`** |
| **`e2e-tester`** | `Playwright` | **測試專職容器**（`test` profile），自動執行 CRUD + AI 助手 E2E 驗證與截圖 | 執行完畢自動銷毀並匯出至 `./reports` |

---

## 📁 專案結構

```text
fullstack-e2e-docker/
├── .github/workflows/
│   └── test-ci.yml          # GitHub Actions CI（後端 pytest + Playwright E2E）
├── backend/                 # FastAPI 後端服務
│   ├── Dockerfile
│   ├── main.py              # CRUD (/items) 與 AI (/ai/status, /ai/ingest, /ai/chat)
│   ├── requirements.txt
│   ├── src/
│   │   ├── ai_agent.py      # Gemini Function Calling 協調與 AI_MOCK_MODE 降級邏輯
│   │   ├── database.py      # SQLAlchemy 連線與資料庫初始化
│   │   ├── expense_tools.py # 預定義唯讀 SQLAlchemy 查詢工具
│   │   ├── models.py        # ExpenseItem ORM 資料表模型
│   │   ├── rag_service.py   # ChromaDB 專案知識庫建庫與檢索（排除 .env）
│   │   └── schemas.py       # Pydantic 請求與回應驗證
│   └── tests/
│       └── test_ai_and_tools.py  # 離線單元測試（pytest + Mock Gemini）
├── frontend/                # Nginx 反向代理與前端網頁
│   ├── Dockerfile
│   ├── nginx.conf           # 靜態頁面託管 + /api/ 反向代理轉發設定
│   └── index.html           # 單頁式記帳管理介面 + AI 專案與記帳助手面板
├── rag-qa/                  # 獨立專案程式碼 RAG CLI 工具（Phase 1）
│   ├── Dockerfile
│   ├── README.md
│   ├── chat.py
│   ├── ingest.py
│   └── requirements.txt
├── test/                    # Playwright 自動化驗證容器
│   ├── Dockerfile           # Playwright + Noto CJK 繁體中文字型支援
│   ├── requirements.txt
│   └── test_e2e.py          # 端對端 CRUD + AI 助手測試與截圖腳本
├── reports/                 # 自動匯出的 E2E 測試截圖（.png）與報告（.json）
├── .env.example             # 環境變數範本（複製為 .env 後填入 GEMINI_API_KEY）
├── .gitignore               # 排除 .env、向量庫與測試產物
├── docker-compose.yml       # 核心服務編排檔
└── README.md                # 專案說明與維運指南
```

---

## 🚀 快速啟動與執行測試

### 0. 設定環境變數（要啟用真實 Gemini AI 問答時）

```bash
cp .env.example .env
# 編輯 .env 填入有效的 GEMINI_API_KEY（未設定時仍可使用記帳 CRUD 或設定 AI_MOCK_MODE=true）
```

### 1. 啟動全端應用服務（DB + API + Web）

```bash
docker compose up -d --build
```

* **前端消費記帳與 AI 助手介面**：`http://localhost:8080`
* **後端 Swagger API 文件**：`http://localhost:8030/docs`
* 若尚未建立專案向量索引，可直接在網頁點擊 **「重建專案知識庫」**（或呼叫 `POST http://localhost:8080/api/ai/ingest`）。

---

### 2. 執行後端單元測試與 Playwright E2E 測試

```bash
# 1. 執行後端單元測試（不需外部 GEMINI_API_KEY）
docker compose run --rm --no-deps api pytest -v

# 2. 執行 Playwright 端對端自動化測試（5 步驟 CRUD + AI 助手）
docker compose --profile test run --rm --build e2e-tester
```

**自動化驗證涵蓋步驟：**
1. **GET 載入驗證**：透過內部 DNS 連入 `http://web` 驗證頁面標題與結構。
2. **POST 新增驗證**：自動填寫項目名稱、金額（`$3500`）與分類並送出。
3. **PUT 與持久化驗證**：透過 `data-item-id` 切換行內編輯將金額改為 `$3200`，並執行 `page.reload()` 驗證寫入 PostgreSQL。
4. **DELETE 清理驗證**：點擊刪除並確認該列資料從 DOM 中移除。
5. **AI 助手互動驗證**：在前端 AI 面板提問並驗證回傳渲染結果。

---

## 🛠️ Docker Compose 常用維運指令

### 1. 狀態檢查與日誌監控
* **查看所有運行中容器與健康檢查狀態：**
  ```bash
  docker compose ps
  ```
* **即時監看後端 API 與資料庫日誌：**
  ```bash
  docker compose logs -f api db
  ```

### 2. 進入容器與資料庫除錯
* **進入 PostgreSQL 資料庫檢查實際儲存資料：**
  ```bash
  docker compose exec db psql -U admin -d expense_db -c "SELECT * FROM expense_items;"
  ```
* **進入前端 Nginx 容器檢查反向代理設定：**
  ```bash
  docker compose exec web sh
  ```

### 3. 停止與環境清理
* **停止並移除容器與內部網路（保留資料庫 Volume）：**
  ```bash
  docker compose down
  ```
* **徹底停止並移除容器、網路與所有資料庫 Volume：**
  ```bash
  docker compose down -v
  ```
