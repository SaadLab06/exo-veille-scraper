"""Phase 9 acceptance tests: FR distributor detection with mocked LLM."""
from __future__ import annotations

import json
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from src.models import FrDistributorVerdict


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_llm_response(status: str, distributor_name: str | None, reasoning: str) -> str:
    return json.dumps({
        "status": status,
        "distributor_name": distributor_name,
        "reasoning": reasoning,
    })


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_detect_fr_distributor_oui():
    """Returns 'Oui' with distributor name when LLM finds a French distributor."""
    from src import enricher

    mock_response = _make_llm_response(
        "Oui",
        "Proteor France",
        "Le site de Proteor mentionne un partenariat exclusif avec Ekso Bionics en France.",
    )

    with patch("src.enricher._chat_complete", new=AsyncMock(return_value=mock_response)), \
         patch("src.enricher._check_budget"), \
         patch("src.enricher._search_google_html", new=AsyncMock(return_value="- Proteor France distributes Ekso Bionics")):
        # Mock settings to have no serpapi key
        mock_settings = MagicMock()
        mock_settings.serpapi_key = None
        with patch("src.enricher.settings", mock_settings):
            verdict = await enricher.detect_fr_distributor("Ekso Bionics")

    assert isinstance(verdict, FrDistributorVerdict)
    assert verdict.status == "Oui"
    assert verdict.distributor_name == "Proteor France"
    assert len(verdict.reasoning) > 0


@pytest.mark.asyncio
async def test_detect_fr_distributor_non():
    """Returns 'Non' when LLM finds no French distributor."""
    from src import enricher

    mock_response = _make_llm_response(
        "Non",
        None,
        "Aucun distributeur français trouvé pour cette marque.",
    )

    with patch("src.enricher._chat_complete", new=AsyncMock(return_value=mock_response)), \
         patch("src.enricher._check_budget"), \
         patch("src.enricher._search_google_html", new=AsyncMock(return_value="No French results found.")):
        mock_settings = MagicMock()
        mock_settings.serpapi_key = None
        with patch("src.enricher.settings", mock_settings):
            verdict = await enricher.detect_fr_distributor("UnknownBrand")

    assert verdict.status == "Non"
    assert verdict.distributor_name is None


@pytest.mark.asyncio
async def test_detect_fr_distributor_a_verifier():
    """Returns 'À vérifier' when LLM is uncertain."""
    from src import enricher

    mock_response = _make_llm_response(
        "À vérifier",
        None,
        "Les résultats sont ambigus, une vérification manuelle est recommandée.",
    )

    with patch("src.enricher._chat_complete", new=AsyncMock(return_value=mock_response)), \
         patch("src.enricher._check_budget"), \
         patch("src.enricher._search_google_html", new=AsyncMock(return_value="Ambiguous results.")):
        mock_settings = MagicMock()
        mock_settings.serpapi_key = None
        with patch("src.enricher.settings", mock_settings):
            verdict = await enricher.detect_fr_distributor("SarcosTech")

    assert verdict.status == "À vérifier"


@pytest.mark.asyncio
async def test_detect_fr_distributor_uses_serpapi_when_key_set():
    """Uses SerpAPI when SERPAPI_KEY is configured."""
    from src import enricher

    mock_response = _make_llm_response("Oui", "Diffusion Pro", "Résultats SerpAPI clairs.")

    with patch("src.enricher._chat_complete", new=AsyncMock(return_value=mock_response)), \
         patch("src.enricher._check_budget"), \
         patch("src.enricher._search_serpapi", new=AsyncMock(return_value="SerpAPI snippets")) as mock_serp, \
         patch("src.enricher._search_google_html", new=AsyncMock()) as mock_google:
        mock_settings = MagicMock()
        mock_settings.serpapi_key = "fake-key-abc123"
        with patch("src.enricher.settings", mock_settings):
            verdict = await enricher.detect_fr_distributor("ReWalk")

    mock_serp.assert_awaited_once()
    mock_google.assert_not_awaited()
    assert verdict.status == "Oui"


@pytest.mark.asyncio
async def test_detect_fr_distributor_handles_malformed_json():
    """Falls back to 'À vérifier' on malformed LLM response."""
    from src import enricher

    with patch("src.enricher._chat_complete", new=AsyncMock(return_value="not valid json at all")), \
         patch("src.enricher._check_budget"), \
         patch("src.enricher._search_google_html", new=AsyncMock(return_value="some results")):
        mock_settings = MagicMock()
        mock_settings.serpapi_key = None
        with patch("src.enricher.settings", mock_settings):
            verdict = await enricher.detect_fr_distributor("BrokenResponse")

    assert verdict.status == "À vérifier"
    assert "Parse error" in verdict.reasoning


@pytest.mark.asyncio
async def test_detect_fr_distributor_handles_markdown_fenced_json():
    """Strips markdown code fences from LLM response."""
    from src import enricher

    fenced = "```json\n" + _make_llm_response("Non", None, "Pas de distributeur.") + "\n```"

    with patch("src.enricher._chat_complete", new=AsyncMock(return_value=fenced)), \
         patch("src.enricher._check_budget"), \
         patch("src.enricher._search_google_html", new=AsyncMock(return_value="results")):
        mock_settings = MagicMock()
        mock_settings.serpapi_key = None
        with patch("src.enricher.settings", mock_settings):
            verdict = await enricher.detect_fr_distributor("GermanBionic")

    assert verdict.status == "Non"


@pytest.mark.asyncio
async def test_detect_fr_distributor_budget_guard_propagates():
    """BudgetExceededError from _check_budget propagates without LLM call."""
    from src import enricher
    from src.llm import BudgetExceededError

    with patch("src.enricher._check_budget", side_effect=BudgetExceededError("Budget exceeded")), \
         patch("src.enricher._chat_complete", new=AsyncMock()) as mock_llm:
        with pytest.raises(BudgetExceededError):
            await enricher.detect_fr_distributor("AnyBrand")

    mock_llm.assert_not_awaited()


@pytest.mark.asyncio
async def test_detect_fr_distributor_invalid_status_falls_back():
    """Invalid status value from LLM is normalized to 'À vérifier'."""
    from src import enricher

    bad_response = json.dumps({"status": "Maybe", "distributor_name": None, "reasoning": "unclear"})

    with patch("src.enricher._chat_complete", new=AsyncMock(return_value=bad_response)), \
         patch("src.enricher._check_budget"), \
         patch("src.enricher._search_google_html", new=AsyncMock(return_value="results")):
        mock_settings = MagicMock()
        mock_settings.serpapi_key = None
        with patch("src.enricher.settings", mock_settings):
            verdict = await enricher.detect_fr_distributor("AmbiguousBrand")

    assert verdict.status == "À vérifier"


@pytest.mark.asyncio
async def test_fr_distributor_verdict_is_pydantic():
    """FrDistributorVerdict is a proper Pydantic model that serializes correctly."""
    from src import enricher

    mock_response = _make_llm_response("Oui", "Saphir Medical", "Partenaire officiel.")

    with patch("src.enricher._chat_complete", new=AsyncMock(return_value=mock_response)), \
         patch("src.enricher._check_budget"), \
         patch("src.enricher._search_google_html", new=AsyncMock(return_value="snippets")):
        mock_settings = MagicMock()
        mock_settings.serpapi_key = None
        with patch("src.enricher.settings", mock_settings):
            verdict = await enricher.detect_fr_distributor("Wandercraft")

    assert isinstance(verdict, FrDistributorVerdict)
    d = verdict.model_dump()
    assert d["status"] == "Oui"
    assert d["distributor_name"] == "Saphir Medical"
