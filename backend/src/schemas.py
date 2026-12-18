from typing import Optional

from pydantic import BaseModel, Field


class ItemCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    amount: float = Field(ge=0)
    category: Optional[str] = "飲食"


class ItemUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    amount: Optional[float] = Field(default=None, ge=0)
    category: Optional[str] = None


class AIChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class AIChatResponse(BaseModel):
    answer: str
    sources: list[str]
    tools_used: list[str]
    mode: str


class AIStatusResponse(BaseModel):
    configured: bool
    mock_mode: bool
    index_ready: bool
    indexed_chunks: int


class AIIngestResponse(BaseModel):
    status: str
    indexed_files: int
    indexed_chunks: int
