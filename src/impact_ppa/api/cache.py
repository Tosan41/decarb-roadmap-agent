"""
File-based JSON cache for API responses.

Cache files live in data/cache/ and are keyed by a SHA-256 hash of the
(namespace, identifier) pair so the directory stays flat and portable.
Each file stores the payload alongside a Unix timestamp used for TTL checks.

TTL defaults:
    Geocoder results  — 30 days  (FIPS codes don't change)
    EJScreen results  — 7 days   (dataset updated annually; weekly is safe)
    ACS results       — 7 days
    EIA results       — 1 day    (prices fluctuate more)
"""

import hashlib
import json
import os
import time

CACHE_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "..", "data", "impact_ppa", "cache")

# Canonical TTLs in seconds — importable by each connector module
TTL_GEOCODER = 30 * 24 * 60 * 60   # 30 days
TTL_EJSCREEN  =  7 * 24 * 60 * 60   # 7 days
TTL_ACS       =  7 * 24 * 60 * 60   # 7 days
TTL_EIA       =  1 * 24 * 60 * 60   # 1 day


def _cache_path(namespace: str, identifier: str) -> str:
    """Return absolute path for a cache entry."""
    digest = hashlib.sha256(f"{namespace}:{identifier}".encode()).hexdigest()[:20]
    return os.path.abspath(os.path.join(CACHE_DIR, f"{namespace}_{digest}.json"))


def get(namespace: str, identifier: str, ttl: int):
    """
    Return cached payload if it exists and is younger than *ttl* seconds.
    Returns None on any miss, expiry, or read error — callers treat None as
    'go fetch from the network'.
    """
    path = _cache_path(namespace, identifier)
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            record = json.load(fh)
        if time.time() - record["ts"] > ttl:
            return None          # expired
        return record["data"]
    except Exception:
        return None             # corrupt file — treat as miss


def put(namespace: str, identifier: str, data) -> None:
    """
    Write *data* to the cache.  Creates the cache directory if needed.
    Write errors are silently swallowed so a read-only filesystem never
    crashes the pipeline.
    """
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = _cache_path(namespace, identifier)
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"ts": time.time(), "data": data}, fh)
    except Exception:
        pass


def invalidate(namespace: str, identifier: str) -> None:
    """Remove a single cache entry (no-op if it doesn't exist)."""
    path = _cache_path(namespace, identifier)
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def clear_namespace(namespace: str) -> int:
    """Delete all cache files for *namespace*. Returns count removed."""
    removed = 0
    try:
        for name in os.listdir(CACHE_DIR):
            if name.startswith(f"{namespace}_"):
                os.remove(os.path.join(CACHE_DIR, name))
                removed += 1
    except FileNotFoundError:
        pass
    return removed
