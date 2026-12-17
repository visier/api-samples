from dataclasses import dataclass
from typing import Optional


@dataclass
class PlanSegmentMemberWithLevelId:
    id: str
    display_name: str
    segment_id: str
    is_custom: bool
    parent_id: Optional[str] = None
