"""
Layer 3 validation: scanning the actual bytes for malicious content.

Neither this app nor S3 does this by default (see README). This module is
the seam where a real scanner plugs in later — e.g. an S3 event that
triggers Amazon GuardDuty Malware Protection or a Lambda running ClamAV,
which then calls back to `mark_scan_result` (not implemented here) to flip
a file from "uploaded" to "clean"/"quarantined".

The no-op default means the app runs correctly today and gets stricter
later without an interface change: swap NoOpScanner for a real
implementation and every call site is unaffected.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class ScanResult:
    clean: bool
    detail: str


class ContentScanner(ABC):
    @abstractmethod
    def scan(self, storage_key: str) -> ScanResult:
        ...


class NoOpScanner(ContentScanner):
    """Default: assumes clean. Replace with a real scanner before storing
    files from untrusted users in production."""

    def scan(self, storage_key: str) -> ScanResult:
        return ScanResult(clean=True, detail="scanning not configured (NoOpScanner)")


def get_scanner() -> ContentScanner:
    return NoOpScanner()
