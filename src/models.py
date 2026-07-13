from __future__ import annotations

import json
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, HttpUrl, field_validator


SegmentType = Literal["Grand public", "Passif lombaire", "Industriel B2B", "Médical"]
EcommercePlatform = Literal["Shopify", "WooCommerce", "site custom", "pas de boutique"]
FRDistributorStatus = Literal["Oui", "Non", "À vérifier"]


class SourceRef(BaseModel):
    url: str
    snippet: str = ""
    extracted_at: datetime = None

    def model_post_init(self, __context):
        if self.extracted_at is None:
            object.__setattr__(self, "extracted_at", datetime.utcnow())


class SocialUrls(BaseModel):
    linkedin: str | None = None
    instagram: str | None = None
    youtube: str | None = None
    twitter: str | None = None


class ActorMention(BaseModel):
    """Raw mention extracted from a page by the LLM."""
    name: str
    country_hint: str | None = None
    segment_hint: str | None = None
    context_snippet: str = ""
    confidence: Literal["high", "medium", "low"] = "medium"
    source_url: str = ""


class Actor(BaseModel):
    canonical_name: str
    aliases: list[str] = []
    country: str | None = None
    segments: list[SegmentType] = []
    official_site: str | None = None
    products_page: str | None = None
    social: SocialUrls = SocialUrls()
    ecommerce_platform: EcommercePlatform | None = None
    fr_distributor_status: FRDistributorStatus = "À vérifier"
    fr_distributor_name: str | None = None
    sources: list[SourceRef] = []
    products: list[str] = []
    confidence_score: float = 0.0
    notes: str = ""

    @field_validator("segments", mode="before")
    @classmethod
    def normalize_segments(cls, v):
        if not v:
            return []
        valid = {"Grand public", "Passif lombaire", "Industriel B2B", "Médical"}
        result = []
        for item in v:
            if item in valid:
                result.append(item)
            # "unknown" and any unrecognized values are dropped
        return result

    def to_airtable_dict(self) -> dict:
        return {
            "Nom": self.canonical_name,
            "Segment": self.segments,
            "Pays": self.country,
            "Site officiel": self.official_site,
            "Page produits/catalogue": self.products_page,
            "LinkedIn": self.social.linkedin,
            "Instagram": self.social.instagram,
            "YouTube": self.social.youtube,
            "X": self.social.twitter,
            "Plateforme e-commerce": self.ecommerce_platform,
            "Distributeur FR": self.fr_distributor_status,
            "Qui": self.fr_distributor_name,
            "Produits": "\n".join(self.products) if self.products else None,
            "Notes": self.notes or None,
        }


class RunSnapshot(BaseModel):
    run_id: str
    started_at: datetime
    finished_at: datetime | None = None
    total_actors_confirmed: int = 0
    total_actors_unconfirmed: int = 0
    iterations: int = 0
    total_cost_usd: float = 0.0
    airtable_upserted: int = 0
    errors: list[str] = []
    saturation_reached: bool = False


class FrDistributorVerdict(BaseModel):
    status: FRDistributorStatus
    distributor_name: str | None = None
    reasoning: str = ""


class SeedsFile(BaseModel):
    source_urls: list[str]
    known_actors: list[dict]
