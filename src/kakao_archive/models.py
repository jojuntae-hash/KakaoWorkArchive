from dataclasses import dataclass
from enum import StrEnum


class EvidenceStatus(StrEnum):
    FACT = "fact"
    INFERENCE = "inference"
    NEEDS_REVIEW = "needs_review"


@dataclass(frozen=True)
class ArchiveItem:
    source: str
    title: str
    content: str
    evidence_status: EvidenceStatus
    original_path: str | None = None

