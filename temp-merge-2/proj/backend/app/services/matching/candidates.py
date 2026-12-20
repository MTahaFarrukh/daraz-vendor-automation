from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any
from uuid import UUID

from app.models.daraz import DarazOrderItem
from app.models.enums import ColorExtractionStatus, IdentityStatus
from app.models.inventory import InventoryItem
from app.services.matching.identity import normalize_title, normalize_variation_value

MAX_CANDIDATES = 8
MIN_PRODUCT_IDENTITY_CONFIDENCE = 0.20
SOURCE_PRIORITY_RANK = {"evo_mtf": 0, "sarlz": 1}


@dataclass(frozen=True)
class CandidateMatch:
    inventory_item_id: UUID
    source_id: UUID
    source_key: str
    source_name: str
    name: str
    variation_text_raw: str | None
    color_values_raw: list[str]
    color_values_normalized: list[str]
    identity_status: str
    duplicate_inventory_identity: bool
    owner_code: str | None
    owner_name: str | None
    purchase_rate: str | None
    available_stock: int
    stock_sufficient: bool
    payable_eligible: bool
    prior_source_decisions: int
    confidence: float
    confidence_breakdown: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {
            "inventory_item_id": str(self.inventory_item_id),
            "source_id": str(self.source_id),
            "source_key": self.source_key,
            "source_name": self.source_name,
            "name": self.name,
            "variation_text_raw": self.variation_text_raw,
            "color_values_raw": self.color_values_raw,
            "color_values_normalized": self.color_values_normalized,
            "identity_status": self.identity_status,
            "duplicate_inventory_identity": self.duplicate_inventory_identity,
            "owner_code": self.owner_code,
            "owner_name": self.owner_name,
            "purchase_rate": self.purchase_rate,
            "available_stock": self.available_stock,
            "stock_sufficient": self.stock_sufficient,
            "payable_eligible": self.payable_eligible,
            "prior_source_decisions": self.prior_source_decisions,
            "confidence": self.confidence,
            "confidence_breakdown": self.confidence_breakdown,
        }


def _token_similarity(left: str, right: str) -> float:
    left_tokens = set(left.split())
    right_tokens = set(right.split())
    if not left_tokens or not right_tokens:
        return 0.0
    return len(left_tokens & right_tokens) / len(left_tokens | right_tokens)


def has_variation_conflicts(variation: dict[str, Any] | None) -> bool:
    if not isinstance(variation, dict):
        return False
    if variation.get("variation_conflicts"):
        return True

    attrs = variation.get("attributes")
    if not isinstance(attrs, list):
        return False

    values_by_name: dict[str, set[str]] = {}
    for entry in attrs:
        if not isinstance(entry, dict):
            continue
        name = normalize_variation_value(str(entry.get("name") or ""))
        value = normalize_variation_value(str(entry.get("value") or ""))
        if (
            name
            and value
            and name
            not in {
                "color",
                "colour",
                "color family",
                "colour family",
            }
        ):
            values_by_name.setdefault(name, set()).add(value)
    return any(len(values) > 1 for values in values_by_name.values())


def variation_compatible(
    order_item: DarazOrderItem,
    inv_item: InventoryItem,
) -> bool:
    raw_var = order_item.variation or {}
    attrs = raw_var.get("attributes") if isinstance(raw_var, dict) else None
    if has_variation_conflicts(raw_var):
        return False

    daraz_non_color_values: dict[str, set[str]] = {}
    if isinstance(attrs, list):
        for entry in attrs:
            if not isinstance(entry, dict):
                continue
            name = normalize_variation_value(str(entry.get("name") or ""))
            value = normalize_variation_value(str(entry.get("value") or ""))
            if (
                name
                and value
                and name
                not in {
                    "color",
                    "colour",
                    "color family",
                    "colour family",
                }
            ):
                daraz_non_color_values.setdefault(name, set()).add(value)
    if any(len(values) > 1 for values in daraz_non_color_values.values()):
        return False

    if not isinstance(attrs, list) or not inv_item.parsed_variations:
        return True

    if not daraz_non_color_values:
        return True

    inv_attrs: dict[str, set[str]] = {}
    for entry in inv_item.parsed_variations:
        if not isinstance(entry, dict):
            continue
        name = normalize_variation_value(
            str(entry.get("name_normalized") or entry.get("name") or "")
        )
        val = normalize_variation_value(str(entry.get("value") or ""))
        if name and val and name not in {"color", "colour", "color family", "colour family"}:
            inv_attrs.setdefault(name, set()).add(val)

    if any(len(values) > 1 for values in inv_attrs.values()):
        return False
    for key, daraz_values in daraz_non_color_values.items():
        if key in inv_attrs and not daraz_values.issubset(inv_attrs[key]):
            return False
    return True


def _alias_coverage(daraz_title_norm: str, inv_item: InventoryItem) -> float:
    active_aliases = [
        normalize_variation_value(alias.normalized_alias)
        for alias in inv_item.aliases
        if alias.active and alias.normalized_alias
    ]
    if not active_aliases:
        return 0.0
    hits = [alias for alias in active_aliases if alias in daraz_title_norm]
    if not hits:
        return 0.0
    return min(1.0, max(len(hit) for hit in hits) / max(len(daraz_title_norm), 1))


def score_candidates(
    order_item: DarazOrderItem,
    inventory_items: list[InventoryItem],
    *,
    prior_source_decisions: dict[UUID, int] | None = None,
    reserved_qty: dict[UUID, int] | None = None,
    limit: int = MAX_CANDIDATES,
) -> list[CandidateMatch]:
    """Generate ranked, explainable review candidates (never auto-confirms)."""
    daraz_title_norm = normalize_title(order_item.title)
    daraz_color_norm = (
        normalize_variation_value(order_item.color_family_normalized)
        if order_item.color_family_normalized
        and order_item.color_extraction_status is ColorExtractionStatus.PRESENT
        else None
    )

    scored: list[CandidateMatch] = []
    for inv in inventory_items:
        if not inv.active:
            continue
        inv_name_norm = normalize_title(inv.normalized_name or inv.name)
        token_sim = _token_similarity(daraz_title_norm, inv_name_norm)
        fuzzy = SequenceMatcher(None, daraz_title_norm, inv_name_norm).ratio()
        alias_cov = _alias_coverage(daraz_title_norm, inv)

        inv_colors_norm = [normalize_variation_value(c) for c in inv.color_values_normalized if c]
        inv_color_supported = len(inv_colors_norm) > 0
        color_exact = bool(
            daraz_color_norm is not None
            and inv_color_supported
            and daraz_color_norm in inv_colors_norm
        )
        var_compat = variation_compatible(order_item, inv)
        is_duplicate = inv.identity_status is not IdentityStatus.NORMAL
        # Net of allocations made since the last sync (sheets cannot know about them yet).
        available_stock = max(
            sum(level.qty for level in inv.stock_levels) - (reserved_qty or {}).get(inv.id, 0), 0
        )
        stock_sufficient = available_stock >= order_item.qty
        payable_eligible = inv.payable_eligible
        source_priority = SOURCE_PRIORITY_RANK.get(inv.source.key, 2)

        product_identity_confidence = 0.50 * token_sim + 0.35 * fuzzy + 0.15 * alias_cov
        if product_identity_confidence < MIN_PRODUCT_IDENTITY_CONFIDENCE:
            continue

        base_score = product_identity_confidence
        if color_exact:
            base_score = min(1.0, base_score + 0.15)
        elif inv_color_supported and daraz_color_norm is not None:
            # Penalize incompatible listed color so exact-color items rank above mismatches.
            base_score *= 0.45
        if not var_compat:
            base_score *= 0.70

        final_score = round(min(1.0, max(0.0, base_score)), 3)
        breakdown: dict[str, Any] = {
            "color_exact_match": color_exact,
            "inventory_color_supported": inv_color_supported,
            "variation_compatible": var_compat,
            "product_identity_confidence": round(product_identity_confidence, 3),
            "alias_coverage": round(alias_cov, 3),
            "token_similarity": round(token_sim, 3),
            "fuzzy_ratio": round(fuzzy, 3),
            "duplicate_inventory_identity": is_duplicate,
            "available_stock": available_stock,
            "stock_sufficient": stock_sufficient,
            "payable_eligible": payable_eligible,
            "source_priority": source_priority,
            "prior_source_decisions": (prior_source_decisions or {}).get(inv.source_id, 0),
            "final": final_score,
        }
        scored.append(
            CandidateMatch(
                inventory_item_id=inv.id,
                source_id=inv.source_id,
                source_key=inv.source.key,
                source_name=inv.source.name,
                name=inv.name,
                variation_text_raw=inv.variation_text_raw,
                color_values_raw=list(inv.color_values_raw),
                color_values_normalized=list(inv.color_values_normalized),
                identity_status=inv.identity_status.value,
                duplicate_inventory_identity=is_duplicate,
                owner_code=inv.owner.code if inv.owner else None,
                owner_name=inv.owner.name if inv.owner else None,
                purchase_rate=(str(inv.purchase_rate) if inv.purchase_rate is not None else None),
                available_stock=available_stock,
                stock_sufficient=stock_sufficient,
                payable_eligible=payable_eligible,
                prior_source_decisions=(prior_source_decisions or {}).get(inv.source_id, 0),
                confidence=final_score,
                confidence_breakdown=breakdown,
            )
        )

    scored.sort(
        key=lambda c: (
            c.payable_eligible and c.stock_sufficient and not c.duplicate_inventory_identity,
            c.confidence_breakdown["color_exact_match"],
            not c.duplicate_inventory_identity,
            -c.confidence_breakdown["source_priority"],
            c.confidence,
        ),
        reverse=True,
    )
    return scored[:limit]
