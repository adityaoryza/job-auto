"""Platform adapter registry."""
from __future__ import annotations

from .ats import AtsAdapter
from .base import BaseAdapter, JobListing, PrefillReport
from .glints import GlintsAdapter, KalibrrAdapter
from .indeed import IndeedAdapter
from .jobstreet import JobStreetAdapter
from .linkedin import LinkedInAdapter

ADAPTERS: dict[str, BaseAdapter] = {
    "linkedin": LinkedInAdapter(),
    "jobstreet": JobStreetAdapter(),
    "glints": GlintsAdapter(),
    "kalibrr": KalibrrAdapter(),
    "indeed": IndeedAdapter(),
    "ats": AtsAdapter(),
}


def get_adapter(name: str) -> BaseAdapter:
    key = name.lower().strip()
    if key not in ADAPTERS:
        supported = ", ".join(sorted(ADAPTERS))
        raise ValueError(f"Unsupported platform '{name}'. Supported: {supported}")
    return ADAPTERS[key]


__all__ = ["ADAPTERS", "BaseAdapter", "JobListing", "PrefillReport", "get_adapter"]
