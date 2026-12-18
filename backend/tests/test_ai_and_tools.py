from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from llama_index.core.base.embeddings.base import BaseEmbedding
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main as app_main
from src.ai_agent import answer_question
from src.database import Base, get_db
from src.expense_tools import get_expense_summary, list_expenses
from src.models import ExpenseItem
from src.rag_service import build_repo_index, load_repo_documents, search_project_docs


class DummyEmbedding(BaseEmbedding):
    """Deterministic offline embedding model for unit tests."""

    def _embed(self, text: str) -> list[float]:
        return [float((sum(ord(c) for c in text) % 97) + 1), float(len(text) % 53 + 1), 1.0, 0.5]

    def _get_query_embedding(self, query: str) -> list[float]:
        return self._embed(query)

    async def _aget_query_embedding(self, query: str) -> list[float]:
        return self._embed(query)

    def _get_text_embedding(self, text: str) -> list[float]:
        return self._embed(text)

    async def _aget_text_embedding(self, text: str) -> list[float]:
        return self._embed(text)


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    try:
        session.add_all(
            [
                ExpenseItem(name="機械鍵盤", amount=3500, category="3C周邊"),
                ExpenseItem(name="電腦螢幕", amount=9700, category="3C周邊"),
                ExpenseItem(name="午餐便當", amount=120, category="飲食"),
            ]
        )
        session.commit()
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(db_session, tmp_path, monkeypatch):
    def override_get_db():
        yield db_session

    monkeypatch.setattr(app_main, "initialize_database", lambda: None)
    monkeypatch.setattr(app_main, "CHROMA_DIR", tmp_path / "chroma_db")
    monkeypatch.setattr(app_main, "REPO_DOCS_DIR", tmp_path / "repo")
    app_main.app.dependency_overrides[get_db] = override_get_db
    with TestClient(app_main.app) as test_client:
        yield test_client
    app_main.app.dependency_overrides.clear()


def test_expense_tools_summary_and_filters(db_session):
    summary = get_expense_summary(db_session)
    assert summary["count"] == 3
    assert summary["total_amount"] == 13320.0
    assert summary["by_category"]["3C周邊"] == {"count": 2, "total_amount": 13200.0}
    assert summary["by_category"]["飲食"] == {"count": 1, "total_amount": 120.0}

    filtered = list_expenses(db_session, category="3C周邊", min_amount=4000)
    assert filtered["count"] == 1
    assert filtered["items"][0]["name"] == "電腦螢幕"

    keyword_match = list_expenses(db_session, keyword="鍵盤")
    assert keyword_match["count"] == 1
    assert keyword_match["items"][0]["amount"] == 3500.0


def test_rag_service_excludes_secrets_and_retrieves_chunks(tmp_path):
    repo_dir = tmp_path / "repo"
    (repo_dir / "frontend").mkdir(parents=True)
    (repo_dir / "reports").mkdir(parents=True)
    (repo_dir / ".env").write_text("GEMINI_API_KEY=super-secret-value", encoding="utf-8")
    (repo_dir / "reports" / "ignore.md").write_text("ignored report", encoding="utf-8")
    (repo_dir / "frontend" / "nginx.conf").write_text(
        "location /api/ { proxy_pass http://api:8000/; }", encoding="utf-8"
    )

    docs = load_repo_documents(repo_dir)
    repo_paths = [d.metadata["repo_path"] for d in docs]
    assert repo_paths == ["frontend/nginx.conf"]

    chroma_dir = tmp_path / "chroma_db"
    embed_model = DummyEmbedding()
    stats = build_repo_index(repo_dir=repo_dir, chroma_dir=chroma_dir, embed_model=embed_model)
    assert stats["indexed_files"] == 1
    assert stats["indexed_chunks"] >= 1

    search_res = search_project_docs(
        query="Nginx proxy_pass",
        chroma_dir=chroma_dir,
        embed_model=embed_model,
    )
    assert search_res["index_ready"] is True
    assert "frontend/nginx.conf" in search_res["sources"]


def test_ai_chat_graceful_degradation_and_mock_mode(client, tmp_path, monkeypatch):
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir(parents=True)
    (repo_dir / "README.md").write_text("# Demo Repo", encoding="utf-8")

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("AI_MOCK_MODE", "false")

    status_res = client.get("/ai/status")
    assert status_res.status_code == 200
    assert status_res.json()["configured"] is False
    assert status_res.json()["mock_mode"] is False

    chat_res = client.post("/ai/chat", json={"question": "目前花多少錢？"})
    assert chat_res.status_code == 503

    monkeypatch.setenv("AI_MOCK_MODE", "true")
    mock_res = client.post("/ai/chat", json={"question": "統計目前消費與專案架構"})
    assert mock_res.status_code == 200
    body = mock_res.json()
    assert body["mode"] == "mock"
    assert "13320" in body["answer"]
    assert "get_expense_summary" in body["tools_used"]
    assert "README.md" in body["sources"]


def test_answer_question_gemini_tool_calling_loop(db_session, tmp_path):
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir(parents=True)
    (repo_dir / "backend_note.md").write_text("ExpenseItem table stores name and amount.", encoding="utf-8")
    chroma_dir = tmp_path / "chroma_db"
    embed_model = DummyEmbedding()
    build_repo_index(repo_dir=repo_dir, chroma_dir=chroma_dir, embed_model=embed_model)

    first_turn = SimpleNamespace(
        function_calls=[
            SimpleNamespace(name="tool_get_expense_summary", args={"category": "3C周邊"}),
            SimpleNamespace(name="tool_search_project_docs", args={"query": "ExpenseItem"}),
        ],
        candidates=[SimpleNamespace(content={"role": "model", "parts": []})],
        text=None,
    )
    second_turn = SimpleNamespace(
        function_calls=[],
        candidates=[SimpleNamespace(content={"role": "model", "parts": []})],
        text="3C周邊共 2 筆，總計 $13200，資料表模型說明見 backend_note.md。",
    )

    class FakeModels:
        def __init__(self):
            self.calls = 0

        def generate_content(self, **_kwargs):
            self.calls += 1
            return first_turn if self.calls == 1 else second_turn

    fake_client = SimpleNamespace(models=FakeModels())

    result = answer_question(
        question="3C周邊花了多少？資料存在哪裡？",
        db=db_session,
        chroma_dir=chroma_dir,
        repo_dir=repo_dir,
        genai_client=fake_client,
        embed_model=embed_model,
    )
    assert result["mode"] == "gemini"
    assert "13200" in result["answer"]
    assert result["tools_used"] == ["tool_get_expense_summary", "tool_search_project_docs"]
    assert result["sources"] == ["backend_note.md"]
