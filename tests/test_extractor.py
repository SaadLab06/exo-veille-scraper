"""Tests for extractor and budget enforcement."""
import pytest
from unittest.mock import AsyncMock, patch

import src.llm as llm_module
from src.extractor import extract_actors_from_text, _parse_extraction_response
from src.llm import BudgetExceededError, _check_budget, get_running_cost, _update_cost
from tests.conftest import (
    VALID_EXTRACTION_RESPONSE,
    MALFORMED_JSON_RESPONSE,
    MISSING_FIELDS_RESPONSE,
    EMPTY_ACTORS_RESPONSE,
)


# --- _parse_extraction_response unit tests ---

def test_parse_valid_response():
    mentions = _parse_extraction_response(VALID_EXTRACTION_RESPONSE, "https://example.com")
    assert len(mentions) == 2
    assert mentions[0].name == "Ekso Bionics"
    assert mentions[0].confidence == "high"
    assert mentions[1].name == "Sarcos"


def test_parse_malformed_json():
    mentions = _parse_extraction_response(MALFORMED_JSON_RESPONSE, "https://example.com")
    assert mentions == []


def test_parse_missing_name_field():
    # Item without "name" key should be skipped
    mentions = _parse_extraction_response(MISSING_FIELDS_RESPONSE, "https://example.com")
    # Only "Ottobock" has a name; second item has no name
    assert len(mentions) == 1
    assert mentions[0].name == "Ottobock"


def test_parse_empty_actors():
    mentions = _parse_extraction_response(EMPTY_ACTORS_RESPONSE, "https://example.com")
    assert mentions == []


def test_parse_empty_string():
    mentions = _parse_extraction_response("", "https://example.com")
    assert mentions == []


# --- Budget enforcement tests ---

def test_budget_not_exceeded_initially():
    # Reset running cost for test
    original = llm_module._running_cost_usd
    llm_module._running_cost_usd = 0.0
    _check_budget()  # should not raise
    llm_module._running_cost_usd = original


def test_budget_exceeded_raises():
    original = llm_module._running_cost_usd
    original_max = llm_module.settings.max_cost_usd
    llm_module._running_cost_usd = 999.0
    with pytest.raises(BudgetExceededError):
        _check_budget()
    llm_module._running_cost_usd = original


def test_update_cost_accumulates():
    original = llm_module._running_cost_usd
    llm_module._running_cost_usd = 0.0

    class FakeUsage:
        prompt_tokens = 1000
        completion_tokens = 1000

    _update_cost(FakeUsage())
    cost = get_running_cost()
    assert cost > 0
    llm_module._running_cost_usd = original


# --- extract_actors_from_text integration tests (mocked LLM) ---

PAGE_TEXT = "This page covers exoskeleton companies including industrial and medical manufacturers worldwide in the global market for powered exoskeletons."


@pytest.mark.asyncio
async def test_extract_valid_response():
    with patch("src.extractor._chat_complete", new_callable=AsyncMock) as mock_llm:
        mock_llm.return_value = VALID_EXTRACTION_RESPONSE
        mentions = await extract_actors_from_text(PAGE_TEXT, "https://test.com")
    assert len(mentions) == 2
    assert mentions[0].name == "Ekso Bionics"


@pytest.mark.asyncio
async def test_extract_malformed_json():
    with patch("src.extractor._chat_complete", new_callable=AsyncMock) as mock_llm:
        mock_llm.return_value = MALFORMED_JSON_RESPONSE
        mentions = await extract_actors_from_text(PAGE_TEXT, "https://test.com")
    assert mentions == []


@pytest.mark.asyncio
async def test_extract_empty_page():
    mentions = await extract_actors_from_text("", "https://test.com")
    assert mentions == []


@pytest.mark.asyncio
async def test_extract_budget_exceeded_propagates():
    with patch("src.extractor._chat_complete", new_callable=AsyncMock) as mock_llm:
        mock_llm.side_effect = BudgetExceededError("Budget exceeded")
        with pytest.raises(BudgetExceededError):
            await extract_actors_from_text(PAGE_TEXT, "https://test.com")


@pytest.mark.asyncio
async def test_extract_missing_fields_response():
    with patch("src.extractor._chat_complete", new_callable=AsyncMock) as mock_llm:
        mock_llm.return_value = MISSING_FIELDS_RESPONSE
        mentions = await extract_actors_from_text(PAGE_TEXT, "https://test.com")
    # Only Ottobock has a name field
    assert len(mentions) == 1
    assert mentions[0].name == "Ottobock"
