from app.services.matching.candidates import CandidateMatch, score_candidates
from app.services.matching.identity import (
    build_daraz_identity_key,
    normalize_title,
    normalize_variation_value,
)
from app.services.matching.service import (
    confirm_review,
    correct_mapping,
    deactivate_mapping,
    dismiss_review,
    evaluate_order_item,
    evaluate_unmatched_items,
    update_mapping_keywords_aliases,
)

__all__ = [
    "CandidateMatch",
    "build_daraz_identity_key",
    "confirm_review",
    "correct_mapping",
    "deactivate_mapping",
    "dismiss_review",
    "evaluate_order_item",
    "evaluate_unmatched_items",
    "normalize_title",
    "normalize_variation_value",
    "score_candidates",
    "update_mapping_keywords_aliases",
]
