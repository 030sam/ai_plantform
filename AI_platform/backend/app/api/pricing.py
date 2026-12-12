import datetime
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.model_pricing import ModelPricing

router = APIRouter(prefix="/api/pricing", tags=["Model Pricing"])


class PricingUpsertRequest(BaseModel):
    provider: str = Field(..., min_length=1, max_length=32)
    input_price_per_m: float = Field(..., ge=0)
    output_price_per_m: float = Field(..., ge=0)
    source_note: Optional[str] = Field(None, max_length=255)
    # D-034：長上下文階梯價（選填；三欄需同時填寫或同時留空）
    tier_threshold_tokens: Optional[int] = Field(None, gt=0)
    input_price_per_m_above: Optional[float] = Field(None, ge=0)
    output_price_per_m_above: Optional[float] = Field(None, ge=0)

    @model_validator(mode="after")
    def _tier_all_or_none(self):
        vals = (self.tier_threshold_tokens, self.input_price_per_m_above, self.output_price_per_m_above)
        filled = [v is not None for v in vals]
        if any(filled) and not all(filled):
            raise ValueError("階梯價需同時填寫門檻 Token 數、超過門檻後的輸入與輸出單價，或全部留空")
        return self


class PricingResponse(BaseModel):
    id: int
    provider: str
    model: str
    input_price_per_m: float
    output_price_per_m: float
    source_note: Optional[str]
    tier_threshold_tokens: Optional[int] = None
    input_price_per_m_above: Optional[float] = None
    output_price_per_m_above: Optional[float] = None
    updated_at: datetime.datetime


def _to_response(row: ModelPricing) -> PricingResponse:
    return PricingResponse(
        id=row.id,
        provider=row.provider,
        model=row.model,
        input_price_per_m=float(row.input_price_per_m),
        output_price_per_m=float(row.output_price_per_m),
        source_note=row.source_note,
        tier_threshold_tokens=int(row.tier_threshold_tokens) if row.tier_threshold_tokens is not None else None,
        input_price_per_m_above=float(row.input_price_per_m_above) if row.input_price_per_m_above is not None else None,
        output_price_per_m_above=float(row.output_price_per_m_above) if row.output_price_per_m_above is not None else None,
        updated_at=row.updated_at,
    )


@router.get("", response_model=List[PricingResponse])
async def list_pricing(db: AsyncSession = Depends(get_db)):
    stmt = select(ModelPricing).order_by(ModelPricing.updated_at.desc())
    res = await db.execute(stmt)
    return [_to_response(r) for r in res.scalars().all()]


@router.put("/{model:path}", response_model=PricingResponse)
async def upsert_pricing(
    model: str,
    req: PricingUpsertRequest,
    db: AsyncSession = Depends(get_db),
):
    clean_model = model.strip()
    # D-065：上限改為資料庫欄位長度 255（原本 64，自架模型較長的 ID 無法設定單價）
    if not clean_model or len(clean_model) > 255:
        raise HTTPException(status_code=400, detail="模型名稱長度須介於 1 到 255 字元")

    stmt = select(ModelPricing).where(ModelPricing.model == clean_model)
    res = await db.execute(stmt)
    existing = res.scalars().first()

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    if existing:
        existing.provider = req.provider.strip()
        existing.input_price_per_m = req.input_price_per_m
        existing.output_price_per_m = req.output_price_per_m
        existing.source_note = req.source_note
        existing.tier_threshold_tokens = req.tier_threshold_tokens
        existing.input_price_per_m_above = req.input_price_per_m_above
        existing.output_price_per_m_above = req.output_price_per_m_above
        existing.updated_at = now_utc
        await db.commit()
        await db.refresh(existing)
        return _to_response(existing)

    row = ModelPricing(
        provider=req.provider.strip(),
        model=clean_model,
        input_price_per_m=req.input_price_per_m,
        output_price_per_m=req.output_price_per_m,
        source_note=req.source_note,
        tier_threshold_tokens=req.tier_threshold_tokens,
        input_price_per_m_above=req.input_price_per_m_above,
        output_price_per_m_above=req.output_price_per_m_above,
        updated_at=now_utc,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _to_response(row)


@router.delete("/{pricing_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_pricing(
    pricing_id: int,
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(ModelPricing, pricing_id)
    if not row:
        raise HTTPException(status_code=404, detail="找不到該模型單價設定")
    await db.delete(row)
    await db.commit()
    return None
