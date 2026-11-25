import datetime
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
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


class PricingResponse(BaseModel):
    id: int
    provider: str
    model: str
    input_price_per_m: float
    output_price_per_m: float
    source_note: Optional[str]
    updated_at: datetime.datetime


def _to_response(row: ModelPricing) -> PricingResponse:
    return PricingResponse(
        id=row.id,
        provider=row.provider,
        model=row.model,
        input_price_per_m=float(row.input_price_per_m),
        output_price_per_m=float(row.output_price_per_m),
        source_note=row.source_note,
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
    if not clean_model or len(clean_model) > 64:
        raise HTTPException(status_code=400, detail="模型名稱長度須介於 1 到 64 字元")

    stmt = select(ModelPricing).where(ModelPricing.model == clean_model)
    res = await db.execute(stmt)
    existing = res.scalars().first()

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    if existing:
        existing.provider = req.provider.strip()
        existing.input_price_per_m = req.input_price_per_m
        existing.output_price_per_m = req.output_price_per_m
        existing.source_note = req.source_note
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
