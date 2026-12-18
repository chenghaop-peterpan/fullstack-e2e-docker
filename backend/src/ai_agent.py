import os
from pathlib import Path
from typing import Any, Optional

from google import genai
from google.genai import types
from sqlalchemy.orm import Session

from src.expense_tools import get_expense_summary, list_expenses
from src.rag_service import get_index_status, load_repo_documents, search_project_docs

DEFAULT_LLM_MODEL = "gemini-3.5-flash-lite"

SYSTEM_INSTRUCTION = """你是一個結合「全端消費記帳系統」與「專案程式碼知識庫」的 AI 助手，請使用繁體中文回答問題。

可用工具使用原則：
1. 詢問消費明細、金額加總、分類統計、篩選紀錄時，必須呼叫 `get_expense_summary` 或 `list_expenses`，絕對不要自行猜測數字。
2. 詢問本專案程式碼、Nginx 反向代理、Docker Compose、FastAPI、PostgreSQL 模型、Playwright E2E 測試或 GitHub Actions CI 時，必須呼叫 `search_project_docs` 取得實際程式碼與設定再回答。
3. 若問題同時涵蓋消費資料與專案技術架構，請同時呼叫相關工具後整合回答，並忠實引用檢索到的內容。"""


class AIConfigurationError(RuntimeError):
    """Raised when Gemini API is required but GEMINI_API_KEY is missing."""


def is_mock_mode() -> bool:
    return os.getenv("AI_MOCK_MODE", "false").strip().lower() in {"1", "true", "yes"}


def has_api_key() -> bool:
    return bool(os.getenv("GEMINI_API_KEY", "").strip())


def get_ai_status(chroma_dir: Path) -> dict:
    """Return current AI availability and ChromaDB index status."""
    index_status = get_index_status(chroma_dir)
    return {
        "configured": has_api_key(),
        "mock_mode": is_mock_mode(),
        **index_status,
    }


def _run_mock_agent(question: str, db: Session, chroma_dir: Path, repo_dir: Path) -> dict:
    """Deterministic local fallback for CI / testing without calling external Gemini API."""
    q_lower = question.lower()
    expense_keywords = (
        "消費", "花費", "記帳", "金額", "多少", "分類", "統計", "明細",
        "支出", "筆數", "總額", "expense", "spend", "amount", "category", "total",
    )
    project_keywords = (
        "專案", "架構", "nginx", "docker", "e2e", "playwright", "fastapi",
        "ci", "資料庫", "資料表", "model", "程式碼", "repo", "rag", "api",
    )

    wants_expense = any(k in q_lower for k in expense_keywords)
    wants_project = any(k in q_lower for k in project_keywords)
    if not wants_expense and not wants_project:
        wants_expense = True

    parts: list[str] = ["[Mock AI 模式] 根據本地系統即時資料整理如下："]
    tools_used: list[str] = []
    sources: list[str] = []

    if wants_expense:
        summary = get_expense_summary(db)
        recent = list_expenses(db, limit=5)
        tools_used.extend(["get_expense_summary", "list_expenses"])

        cat_summary = "、".join(
            f"{cat}: ${info['total_amount']:g} ({info['count']} 筆)"
            for cat, info in summary["by_category"].items()
        ) or "目前無消費紀錄"
        parts.append(
            f"• 記帳統計：共 {summary['count']} 筆，總支出 ${summary['total_amount']:g}（{cat_summary}）。"
        )
        if recent["items"]:
            latest = recent["items"][0]
            parts.append(
                f"• 最新一筆紀錄：{latest['name']}（{latest['category']}，${latest['amount']:g}）。"
            )

    if wants_project:
        tools_used.append("search_project_docs")
        index_status = get_index_status(chroma_dir)
        docs = load_repo_documents(repo_dir)
        matched_paths = [
            doc.metadata["repo_path"]
            for doc in docs
            if any(token in doc.metadata["repo_path"].lower() or token in doc.text.lower() for token in q_lower.split() if len(token) >= 2)
        ]
        sources = sorted((matched_paths or [d.metadata["repo_path"] for d in docs])[:4])
        parts.append(
            f"• 專案知識庫狀態：索引就緒={index_status['index_ready']}（{index_status['indexed_chunks']} 個向量區塊），相關檔案：{', '.join(sources) or '無'}。"
        )

    return {
        "answer": "\n".join(parts),
        "sources": sources,
        "tools_used": tools_used,
        "mode": "mock",
    }


def answer_question(
    question: str,
    db: Session,
    chroma_dir: Path,
    repo_dir: Optional[Path] = None,
    llm_model: Optional[str] = None,
    embed_model_name: Optional[str] = None,
    genai_client: Optional[Any] = None,
    embed_model: Optional[Any] = None,
) -> dict:
    """Answer user question using Gemini Tool Calling (PostgreSQL + ChromaDB RAG)."""
    resolved_repo_dir = repo_dir or Path(os.getenv("REPO_DOCS_DIR", "/repo_docs"))
    if is_mock_mode() and genai_client is None:
        return _run_mock_agent(question, db, chroma_dir, resolved_repo_dir)

    if genai_client is None:
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if not api_key:
            raise AIConfigurationError(
                "尚未設定 GEMINI_API_KEY，無法呼叫 Gemini API；請先於 .env 設定金鑰或啟用 AI_MOCK_MODE=true。"
            )
        genai_client = genai.Client(api_key=api_key)

    sources_set: set[str] = set()
    tools_used: list[str] = []

    def tool_get_expense_summary(category: Optional[str] = None) -> dict:
        """查詢目前 PostgreSQL 消費記帳總筆數、總金額與各分類小計，可選擇指定單一分類（如：3C周邊、飲食、交通、生活）。"""
        return get_expense_summary(db, category=category)

    def tool_list_expenses(
        category: Optional[str] = None,
        keyword: Optional[str] = None,
        min_amount: Optional[float] = None,
        max_amount: Optional[float] = None,
        limit: int = 20,
    ) -> dict:
        """查詢 PostgreSQL 消費記帳明細列表，可依分類、項目名稱關鍵字、最小/最大金額篩選。"""
        return list_expenses(
            db,
            category=category,
            keyword=keyword,
            min_amount=min_amount,
            max_amount=max_amount,
            limit=limit,
        )

    def tool_search_project_docs(query: str, top_k: int = 4) -> dict:
        """從 ChromaDB 向量知識庫檢索本專案的程式碼、Docker、Nginx、Playwright E2E 與 CI 設定檔。"""
        result = search_project_docs(
            query=query,
            chroma_dir=chroma_dir,
            embed_model_name=embed_model_name,
            top_k=top_k,
            embed_model=embed_model,
        )
        for src in result.get("sources", []):
            sources_set.add(src)
        return result

    tool_registry = {
        "tool_get_expense_summary": tool_get_expense_summary,
        "tool_list_expenses": tool_list_expenses,
        "tool_search_project_docs": tool_search_project_docs,
    }

    model_name = llm_model or os.getenv("GEMINI_LLM_MODEL", DEFAULT_LLM_MODEL)
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_INSTRUCTION,
        tools=list(tool_registry.values()),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        temperature=0.2,
    )

    contents: list[Any] = [question]
    final_text = ""

    for _ in range(6):
        response = genai_client.models.generate_content(
            model=model_name,
            contents=contents,
            config=config,
        )
        function_calls = getattr(response, "function_calls", None) or []
        if not function_calls:
            final_text = (getattr(response, "text", None) or "").strip()
            break

        candidate_content = response.candidates[0].content
        contents.append(candidate_content)

        response_parts = []
        for call in function_calls:
            fn = tool_registry.get(call.name)
            args = dict(call.args or {})
            if fn is None:
                tool_output = {"error": f"未知工具：{call.name}"}
            else:
                if call.name not in tools_used:
                    tools_used.append(call.name)
                tool_output = fn(**args)
            response_parts.append(
                types.Part.from_function_response(
                    name=call.name,
                    response={"result": tool_output},
                )
            )
        contents.append(types.Content(role="user", parts=response_parts))

    if not final_text:
        final_text = "已完成資料查詢，但模型未產生文字回覆，請嘗試換個方式提問。"

    return {
        "answer": final_text,
        "sources": sorted(sources_set),
        "tools_used": tools_used,
        "mode": "gemini",
    }
