from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import ColorMatchMode


class MatchingCandidateOut(BaseModel):
    inventory_item_id: UUID
    source_id: UUID
    source_key: str | None = None
    source_name: str | None = None
    name: str
    variation_text_raw: str | None = None
    color_values_raw: list[str] = Field(default_factory=list)
    color_values_normalized: list[str] = Field(default_factory=list)
    identity_status: str
    duplicate_inventory_identity: bool = False
    owner_code: str | None = None
    owner_name: str | None = None
    purchase_rate: str | None = None
    available_stock: int = 0
    stock_sufficient: bool = False
    payable_eligible: bool = False
    prior_source_decisions: int = 0
    confidence: float
    confidence_breakdown: dict[str, Any] = Field(default_factory=dict)


class MatchingReviewOut(BaseModel):
    id: UUID
    order_item_id: UUID
    order_id: UUID
    platform_order_id: str
    channel_id: UUID
    title: str
    requested_quantity: int
    seller_sku: str | None = None
    variation_key: str | None = None
    color_family_raw: str | None = None
    color_family_normalized: str | None = None
    color_extraction_status: str
    match_status: str
    reason: str
    status: str
    candidates: list[MatchingCandidateOut] = Field(default_factory=list)
    resolution_mapping_id: UUID | None = None
    resolved_by: str | None = None
    resolution_notes: str | None = None
    created_at: datetime
    resolved_at: datetime | None = None


class MatchingReviewListOut(BaseModel):
    items: list[MatchingReviewOut]
    total: int


class ResolveMatchingReviewIn(BaseModel):
    inventory_item_id: UUID
    inventory_source_id: UUID
    color_match_mode: ColorMatchMode = ColorMatchMode.EXACT
    reason: str | None = None
    notes: str | None = None
    keywords: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    save_inventory_alias: bool = False


class DismissMatchingReviewIn(BaseModel):
    notes: str | None = None


class EvaluateMatchingOut(BaseModel):
    evaluated: int
    matched: int
    needs_review: int


class ProductMappingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    channel_id: UUID
    identity_key: str
    daraz_title: str
    title_normalized: str
    daraz_sku: str | None = None
    color_family_raw: str
    color_family_normalized: str
    variation_key: str
    variation_label: str | None = None
    inventory_item_id: UUID
    inventory_item_name: str | None = None
    inventory_source_id: UUID
    owner_id: UUID | None = None
    is_personal: bool
    inventory_color_raw: str | None = None
    inventory_color_normalized: str | None = None
    color_match_mode: str
    keywords: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    confidence: Decimal
    confidence_breakdown: dict[str, Any] = Field(default_factory=dict)
    source: str
    status: str
    version: int
    supersedes_id: UUID | None = None
    superseded_by_id: UUID | None = None
    created_by: str
    confirmed_by: str | None = None
    confirmed_at: datetime | None = None
    last_used_at: datetime | None = None
    use_count: int
    created_at: datetime
    updated_at: datetime


class ProductMappingListOut(BaseModel):
    items: list[ProductMappingOut]
    total: int


class CorrectMappingIn(BaseModel):
    inventory_item_id: UUID
    color_match_mode: ColorMatchMode = ColorMatchMode.EXACT
    reason: str
    keywords: list[str] | None = None
    aliases: list[str] | None = None


class UpdateKeywordsAliasesIn(BaseModel):
    keywords: list[str] | None = None
    aliases: list[str] | None = None
    reason: str | None = None


class DeactivateMappingIn(BaseModel):
    reason: str | None = None


class MappingAuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    mapping_id: UUID
    action: str
    actor_type: str
    actor_id: str
    before_state: dict[str, Any] | None = None
    after_state: dict[str, Any] | None = None
    reason: str | None = None
    created_at: datetime


class ResolveReviewOut(BaseModel):
    review: MatchingReviewOut
    mapping: ProductMappingOut | None = None
