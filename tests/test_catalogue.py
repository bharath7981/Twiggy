"""Catalogue loading & consistency tests (Phase 3)."""

from __future__ import annotations

import commerce


def test_catalogue_counts_and_ids():
    assert len(commerce.R) == 120
    assert len(commerce.D) == 3000
    assert "R001" in commerce.R and "R120" in commerce.R
    assert "D0001" in commerce.D and "D3000" in commerce.D
    for r in commerce.R.values():
        assert "description" not in r
        assert "raw_description" not in r
