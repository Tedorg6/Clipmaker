"""The logo watermark settings (third brief, 5.4): where the brand kit's logo goes on exported clips, how big and
how see-through, and for which platforms. The logo itself lives in the brand kit (api/templates.py)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter

from backend import db
from backend.api.templates import BrandLogoOut
from backend.models import Out
from backend.pipeline import watermark
from backend.services import brand

router = APIRouter(prefix="/api", tags=["watermark"])

TIKTOK_RULE = ("TikTok's Content Sharing Guidelines don't allow logos, watermarks or other branding on top of a video "
               "posted there, so the logo stays off for TikTok unless you turn it on.")
TIKTOK_SOURCE = "https://developers.tiktok.com/docs/en/content-sharing-guidelines"


class WatermarkOut(Out):
    settings: watermark.Watermark
    logo: Optional[BrandLogoOut] = None  # the brand kit's logo; nothing goes on without one
    tiktok_rule: str = TIKTOK_RULE
    tiktok_source: str = TIKTOK_SOURCE


def _out() -> WatermarkOut:
    kit = brand.load()
    logo = None
    if kit.logo:
        logo = BrandLogoOut(url=f"/api/shared/{kit.logo.file}", width=kit.logo.width, height=kit.logo.height, name=kit.logo.name)
    return WatermarkOut(settings=watermark.settings(), logo=logo)


@router.get("/watermark", response_model=WatermarkOut)
def get_watermark() -> WatermarkOut:
    return _out()


@router.put("/watermark", response_model=WatermarkOut)
def put_watermark(body: watermark.Watermark) -> WatermarkOut:
    db.set_setting("watermark", body.model_dump())
    return _out()
