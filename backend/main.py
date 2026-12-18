from contextlib import asynccontextmanager
import os
from pathlib import Path

from fastapi import FastAPI, Depends, HTTPException
from sqlalchemy.orm import Session

from src.ai_agent import AIConfigurationError, answer_question, get_ai_status, has_api_key
from src.database import get_db, initialize_database
from src.models import ExpenseItem
from src.rag_service import build_repo_index
from src.schemas import (
    AIChatRequest,
    AIChatResponse,
    AIIngestResponse,
    AIStatusResponse,
    ItemCreate,
    ItemUpdate,
)

REPO_DOCS_DIR = Path(os.getenv("REPO_DOCS_DIR", "/repo_docs"))
CHROMA_DIR = Path(os.getenv("CHROMA_DIR", "/app/chroma_db"))


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database()
    yield


app = FastAPI(
    title="Fullstack Expense Manager API",
    version="1.1.0",
    lifespan=lifespan,
)


@app.get("/health")
def health_check():
    return {"status": "healthy"}


# 1. GET：取得所有消費項目與總金額統計
@app.get("/items")
def get_items(db: Session = Depends(get_db)):
    items = db.query(ExpenseItem).order_by(ExpenseItem.id.asc()).all()
    total_amount = sum(i.amount for i in items)
    return {
        "count": len(items),
        "total_amount": total_amount,
        "items": items,
    }


# 2. POST：新增消費項目
@app.post("/items", status_code=201)
def create_item(payload: ItemCreate, db: Session = Depends(get_db)):
    new_item = ExpenseItem(**payload.model_dump())
    db.add(new_item)
    db.commit()
    db.refresh(new_item)
    return new_item


# 3. PUT：修改消費項目（名稱、金額或分類）
@app.put("/items/{item_id}")
def update_item(item_id: int, payload: ItemUpdate, db: Session = Depends(get_db)):
    item = db.query(ExpenseItem).filter(ExpenseItem.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="找不到指定的項目")

    update_data = payload.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(item, key, value)

    db.commit()
    db.refresh(item)
    return item


# 4. DELETE：刪除消費項目
@app.delete("/items/{item_id}")
def delete_item(item_id: int, db: Session = Depends(get_db)):
    item = db.query(ExpenseItem).filter(ExpenseItem.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="找不到指定的項目")

    db.delete(item)
    db.commit()
    return {"message": f"項目 #{item_id} 已刪除"}


# 5. AI 助手狀態檢查
@app.get("/ai/status", response_model=AIStatusResponse)
def ai_status():
    return get_ai_status(CHROMA_DIR)


# 6. 重建專案程式碼向量知識庫
@app.post("/ai/ingest", response_model=AIIngestResponse)
def ai_ingest():
    if not has_api_key():
        raise HTTPException(
            status_code=503,
            detail="尚未設定 GEMINI_API_KEY，無法呼叫 Gemini Embedding 建立向量索引。",
        )
    try:
        result = build_repo_index(repo_dir=REPO_DOCS_DIR, chroma_dir=CHROMA_DIR)
        return {"status": "ok", **result}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"建立向量索引失敗：{exc}") from exc


# 7. AI 專案知識庫 RAG ＋ 記帳資料 Tool Calling 問答
@app.post("/ai/chat", response_model=AIChatResponse)
def ai_chat(payload: AIChatRequest, db: Session = Depends(get_db)):
    try:
        return answer_question(
            question=payload.question.strip(),
            db=db,
            chroma_dir=CHROMA_DIR,
            repo_dir=REPO_DOCS_DIR,
        )
    except AIConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"AI 問答處理失敗：{exc}") from exc
