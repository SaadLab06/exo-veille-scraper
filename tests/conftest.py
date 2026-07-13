"""Shared test fixtures."""
import pytest

VALID_EXTRACTION_RESPONSE = """{
  "actors": [
    {
      "name": "Ekso Bionics",
      "country_hint": "US",
      "segment_hint": "Médical",
      "context_snippet": "Ekso Bionics makes medical exoskeletons",
      "confidence": "high"
    },
    {
      "name": "Sarcos",
      "country_hint": "US",
      "segment_hint": "Industriel B2B",
      "context_snippet": "Sarcos builds industrial exosuits",
      "confidence": "high"
    }
  ],
  "distributors_mentioned": []
}"""

MALFORMED_JSON_RESPONSE = "Here are the actors: {broken json"

MISSING_FIELDS_RESPONSE = """{
  "actors": [
    {"name": "Ottobock"},
    {"country_hint": "DE"}
  ]
}"""

EMPTY_ACTORS_RESPONSE = '{"actors": [], "distributors_mentioned": []}'
