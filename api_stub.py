"""Minimal FastAPI endpoint for the TACoS scaling model.

Drop this into the Polaris API server and adjust the router prefix to match
the existing convention (e.g. /api/v1/advertising/tacos).

Install:  pip install fastapi pydantic
Run:      uvicorn api_stub:app --reload
"""

from __future__ import annotations

from typing import Optional
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from core import (
    TacosInput,
    run_model,
    InvalidInputError,
    InfeasibleTargetError,
    ScenarioResult,
)

app = FastAPI(title="TACoS Scaling Model")


# --- Request / Response schemas (Pydantic, API layer only) ---

class TacosRequest(BaseModel):
    base_revenue: float = Field(..., gt=0, description="Total gross revenue at baseline TACoS")
    base_tacos: float = Field(..., gt=0, lt=1, description="Baseline TACoS (e.g. 0.30)")
    nb_roas: float = Field(..., ge=0, description="Non-branded ROAS at baseline spend")
    branded_roas: float = Field(..., ge=0, description="Branded ROAS at baseline spend")
    nb_share: float = Field(..., gt=0, le=1, description="Non-branded share of total ad spend")
    km_multiple: float = Field(2.0, gt=0, description="Diminishing-returns severity (slider)")
    halo_rate: float = Field(0.03, ge=0, description="Organic lift per 100% NB spend increase (slider)")
    target_tacos_levels: list[float] = Field(..., min_length=1, description="Target TACoS levels to project")


class ScenarioOut(BaseModel):
    target_tacos: float
    total_revenue: float
    total_spend: float
    nb_spend: float
    b_spend: float
    nb_ad_rev: float
    b_ad_rev: float
    organic: float
    nb_roas_actual: float
    incremental_spend: float
    incremental_rev: float
    incremental_roas: Optional[float]
    converged: bool


def _serialize(r: ScenarioResult) -> ScenarioOut:
    return ScenarioOut(**r.__dict__)


@app.post("/tacos/run", response_model=list[ScenarioOut])
def run_tacos(req: TacosRequest) -> list[ScenarioOut]:
    try:
        inp = TacosInput(
            base_revenue=req.base_revenue,
            base_tacos=req.base_tacos,
            nb_roas=req.nb_roas,
            branded_roas=req.branded_roas,
            nb_share=req.nb_share,
            km_multiple=req.km_multiple,
            halo_rate=req.halo_rate,
        )
    except InvalidInputError as e:
        raise HTTPException(status_code=422, detail=str(e))

    try:
        results = run_model(inp, req.target_tacos_levels)
    except InfeasibleTargetError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except InvalidInputError as e:
        raise HTTPException(status_code=422, detail=str(e))

    return [_serialize(r) for r in results]
