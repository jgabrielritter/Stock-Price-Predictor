"""Data ingestion. No ingestion job is implemented in Phase 1.

IMPLEMENTED_INGESTION lists data-source codes with a working ingestion job. The data-sources
API reports "not_implemented" for any registered source not in this set, so the UI never
implies that data can be collected when it cannot. Phase 2 adds "sec_edgar".
"""

IMPLEMENTED_INGESTION: frozenset[str] = frozenset()
