"""Opportunity sources. Official APIs and feeds only; see each module for its terms."""

from __future__ import annotations

from jobintel.profile.models import Preferences
from jobintel.sources.base import Connector, Posting
from jobintel.sources.himalayas import HimalayasConnector
from jobintel.sources.hn import HNWhoIsHiringConnector
from jobintel.sources.remoteok import RemoteOKConnector
from jobintel.sources.remotive import RemotiveConnector

ALL_SOURCES = ("himalayas", "remotive", "remoteok", "hn")


def build_connectors(prefs: Preferences, only: list[str] | None = None) -> list[Connector]:
    wanted = only or list(prefs.sources.enabled)
    unknown = sorted(set(wanted) - set(ALL_SOURCES))
    if unknown:
        raise ValueError(f"unknown sources: {unknown}; choose from {ALL_SOURCES}")
    factories = {
        "himalayas": lambda: HimalayasConnector(prefs.sources.search_terms, country=prefs.sources.country),
        "remotive": RemotiveConnector,
        "remoteok": RemoteOKConnector,
        "hn": HNWhoIsHiringConnector,
    }
    return [factories[name]() for name in wanted]


__all__ = ["ALL_SOURCES", "Connector", "Posting", "build_connectors"]
