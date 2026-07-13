EXTRACTION_SYSTEM_PROMPT = """You are extracting exoskeleton brand/manufacturer mentions from a web page.

DEFINITIONS:
- Include: companies that design, manufacture, or sell exoskeletons (powered or passive).
- Exclude: research labs (unless commercializing), distributors/resellers (note them separately),
  general robotics companies without an exo product, journalists, analysts.

For each brand mentioned, return JSON:
{
  "actors": [
    {
      "name": "<canonical brand name as written>",
      "country_hint": "<country if inferable, else null>",
      "segment_hint": "<one of: Grand public | Passif lombaire | Industriel B2B | Médical | unknown>",
      "context_snippet": "<200 chars of surrounding text>",
      "confidence": "<high|medium|low>"
    }
  ],
  "distributors_mentioned": [
    {"distributor_name": "...", "for_brands": ["..."]}
  ]
}

Return ONLY valid JSON. No prose."""

DISAMBIGUATION_SYSTEM_PROMPT = """You are a market intelligence expert specializing in the exoskeleton industry.
Determine if two company names refer to the same company.
Return JSON: {"same_company": true/false, "reasoning": "<brief explanation>"}
Return ONLY valid JSON."""

FR_DISTRIBUTOR_SYSTEM_PROMPT = """You are analyzing search results to determine if an exoskeleton brand has an official French distributor.
Return JSON: {"status": "Oui" | "Non" | "À vérifier", "distributor_name": "<name or null>", "reasoning": "<brief>"}
Return ONLY valid JSON."""


def format_extraction_user_prompt(page_text: str, source_url: str) -> str:
    return f"SOURCE URL: {source_url}\n\nPAGE TEXT:\n<<<{page_text}>>>"


def format_disambiguation_prompt(name_a: str, name_b: str) -> str:
    return f'Are "{name_a}" and "{name_b}" the same company in the exoskeleton market?'


def format_fr_distributor_prompt(brand: str, search_results: str) -> str:
    return f'Brand: {brand}\n\nSearch results:\n{search_results}\n\nDoes this brand have an official French distributor?'
