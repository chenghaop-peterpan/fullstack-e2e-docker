from typing import Optional

from sqlalchemy.orm import Session

from src.models import ExpenseItem


def _serialize_item(item: ExpenseItem) -> dict:
    return {
        "id": item.id,
        "name": item.name,
        "amount": float(item.amount),
        "category": item.category,
        "created_at": item.created_at.isoformat() if item.created_at else None,
    }


def list_expenses(
    db: Session,
    category: Optional[str] = None,
    keyword: Optional[str] = None,
    min_amount: Optional[float] = None,
    max_amount: Optional[float] = None,
    limit: int = 20,
) -> dict:
    """Query expense items with optional category, keyword, and amount filters (read-only)."""
    safe_limit = max(1, min(int(limit), 100))
    query = db.query(ExpenseItem)

    if category:
        query = query.filter(ExpenseItem.category == category.strip())
    if keyword:
        query = query.filter(ExpenseItem.name.ilike(f"%{keyword.strip()}%"))
    if min_amount is not None:
        query = query.filter(ExpenseItem.amount >= float(min_amount))
    if max_amount is not None:
        query = query.filter(ExpenseItem.amount <= float(max_amount))

    items = query.order_by(ExpenseItem.id.desc()).limit(safe_limit).all()
    total_amount = round(sum(float(i.amount) for i in items), 2)

    return {
        "count": len(items),
        "total_amount": total_amount,
        "items": [_serialize_item(item) for item in items],
    }


def get_expense_summary(
    db: Session,
    category: Optional[str] = None,
) -> dict:
    """Compute aggregate expense count, total amount, and category breakdown (read-only)."""
    query = db.query(ExpenseItem)
    if category:
        query = query.filter(ExpenseItem.category == category.strip())

    items = query.order_by(ExpenseItem.id.asc()).all()
    by_category: dict[str, dict[str, float | int]] = {}
    grand_total = 0.0

    for item in items:
        cat = item.category or "未分類"
        amount = float(item.amount)
        grand_total += amount
        bucket = by_category.setdefault(cat, {"count": 0, "total_amount": 0.0})
        bucket["count"] = int(bucket["count"]) + 1
        bucket["total_amount"] = round(float(bucket["total_amount"]) + amount, 2)

    return {
        "count": len(items),
        "total_amount": round(grand_total, 2),
        "by_category": by_category,
    }
