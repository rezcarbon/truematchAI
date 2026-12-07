"""Legibility layer: knockout audit + title translation engine.

Deterministic, no LLM calls. Detects years-based knockouts, analyzes tenure,
and translates resume roles to employer vocabulary.
"""
import re
from typing import Optional

from app.engines.winner_extraction import _extract_work_experience


def detect_years_knockouts(profile: dict) -> list[dict]:
    """
    Scan disqualifiers + required_capabilities for years patterns.

    Returns list of knockouts with kind, years, subject, classification.
    Non-years disqualifiers (work rights, location, licences) are NOT returned.
    """
    knockouts = []

    # Combine disqualifiers and required_capabilities strings
    all_strings = []
    if profile.get("disqualifiers"):
        all_strings.extend(profile["disqualifiers"])
    if profile.get("required_capabilities"):
        all_strings.extend(profile["required_capabilities"])

    for text in all_strings:
        if not isinstance(text, str):
            continue

        text_lower = text.lower()

        # Skip non-years disqualifiers
        if any(w in text_lower for w in ["work rights", "visa", "location", "relocation",
                                           "license", "certification", "clearance", "passport"]):
            continue

        # Pattern A: "X years of experience in a <Title> role"
        # (the form the profile builder itself produces for disqualifiers,
        # e.g. "Less than 5 years of experience in a Sales Director role")
        match = re.search(r'(\d+)\+?\s+years\s+of\s+experience\s+in\s+an?\s+([^,\.;]+?)(?:\s+title/role|\s+title|\s+role)\b', text, re.IGNORECASE)
        if match:
            years_str, subject = match.groups()
            subject = subject.strip()
            if subject_keywords(subject):
                knockouts.append({
                    "raw": text,
                    "kind": "titled_years",
                    "years": float(years_str),
                    "subject": subject,
                    "classification": "proxy_knockout",
                })
                continue

        # Pattern B: "X years as a <Title>" / "X+ years as <Title>" (article optional)
        match = re.search(r'(\d+)\+?\s+years\s+as\s+(?:an?\s+)?([^,\.;]+?)(?:,|\.|\s*$)', text, re.IGNORECASE)
        if match:
            years_str, subject = match.groups()
            subject = subject.strip()
            if subject_keywords(subject):
                knockouts.append({
                    "raw": text,
                    "kind": "titled_years",
                    "years": float(years_str),
                    "subject": subject,
                    "classification": "proxy_knockout",
                })
                continue

        # Pattern C: "X years of <Sector> experience" or "X years <Sector> experience"
        # Subject must be a real phrase (never empty, never the word "of" left
        # over from "years of experience"), must carry keywords, and must not
        # look like a job title.
        match = re.search(r'(\d+)\+?\s+years\s+of\s+([a-zA-Z][a-zA-Z\s]*?)\s+experience', text, re.IGNORECASE) or \
            re.search(r'(\d+)\+?\s+years\s+([a-zA-Z][a-zA-Z\s]*?)\s+experience', text, re.IGNORECASE)
        if match:
            years_str, subject = match.groups()
            subject = subject.strip()
            if (subject and subject.lower() != "experience"
                    and subject_keywords(subject)
                    and not any(w in subject.lower() for w in ["manager", "director", "lead", "engineer"])):
                knockouts.append({
                    "raw": text,
                    "kind": "sector_years",
                    "years": float(years_str),
                    "subject": subject,
                    "classification": "proxy_knockout",
                })
                continue

        # Pattern: "minimum/at least X years experience" with no title/sector
        match = re.search(r'(?:minimum|at\s+least)\s+(\d+)\+?\s+years\s+experience', text, re.IGNORECASE)
        if match:
            years_str = match.group(1)
            knockouts.append({
                "raw": text,
                "kind": "general_years",
                "years": float(years_str),
                "subject": None,
                "classification": "review",
            })

    return knockouts


def subject_keywords(subject: str) -> list[str]:
    """
    Extract keywords from a subject string.

    Returns lowercase alpha words, length >= 4, minus stopwords.
    """
    stopwords = {"years", "year", "experience", "with", "from", "have", "must",
                 "minimum", "least", "plus", "work", "working"}

    words = re.findall(r'[a-z]+', subject.lower())
    keywords = [w for w in words if len(w) >= 4 and w not in stopwords]
    return keywords


def tenure_analysis(resume_text: str, subject: str) -> dict:
    """
    Analyze resume text for tenure in a subject.

    Returns {subject, keywords, titled_years, functional_years, evidence}.
    """
    keywords = subject_keywords(subject)
    if not keywords:
        # No usable subject vocabulary: tenure cannot be assessed.
        # Return zeros rather than matching every role (threshold would be 0).
        return {
            "subject": subject,
            "keywords": [],
            "titled_years": 0.0,
            "functional_years": 0.0,
            "evidence": [],
        }
    work_experience = _extract_work_experience(resume_text)

    titled_years = 0.0
    functional_years = 0.0
    evidence = []

    # Calculate required keyword threshold (rounded up)
    threshold = (len(keywords) + 1) // 2

    for role in work_experience:
        duration = role.get("end_year", 0) - role.get("start_year", 0)
        title_lower = role.get("title", "").lower()
        bullets_text = " ".join(role.get("bullets", [])).lower()

        # titled_years: sum durations where title contains >= threshold keywords
        title_keyword_matches = sum(1 for kw in keywords if kw in title_lower)
        if title_keyword_matches >= threshold:
            titled_years += duration

        # functional_years: title + bullets contain >= threshold keywords AND
        # at least one keyword in bullets (evidence of doing the work)
        all_text = (title_lower + " " + bullets_text).lower()
        keyword_matches = sum(1 for kw in keywords if kw in all_text)
        bullet_matches = sum(1 for kw in keywords if kw in bullets_text)

        if keyword_matches >= threshold and bullet_matches >= 1:
            functional_years += duration
            # Collect evidence bullets that mention subject keywords
            for bullet in role.get("bullets", []):
                if any(kw in bullet.lower() for kw in keywords):
                    evidence.append(bullet)

    return {
        "subject": subject,
        "keywords": keywords,
        "titled_years": titled_years,
        "functional_years": functional_years,
        "evidence": evidence,
    }


def build_translation_sheet(resume_text: str, claims: list, capability_profile: dict) -> list[dict]:
    """
    Build translation sheet mapping roles to employer vocabulary.

    One entry per work-experience role, chronological as parsed.
    Each entry: {original_title, company, start_year, end_year,
                 aligned_capabilities, evidence_claims}.
    """
    from app.engines.winner_extraction import extract_claims

    # Use provided claims or extract if not provided
    if not claims:
        claims = extract_claims(resume_text)

    work_experience = _extract_work_experience(resume_text)
    sheet = []

    required_capabilities = capability_profile.get("required_capabilities", [])

    for role in work_experience:
        title = role.get("title", "")
        company = role.get("company", "")
        start_year = role.get("start_year", 0)
        end_year = role.get("end_year", 0)
        bullets = role.get("bullets", [])

        # Find aligned capabilities: profile capabilities whose keywords appear in bullets/title
        aligned_capabilities = []
        for cap in required_capabilities:
            cap_keywords = subject_keywords(cap)
            # Check if any keyword appears in title or bullets
            title_bullets_text = (title + " " + " ".join(bullets)).lower()
            if any(kw in title_bullets_text for kw in cap_keywords):
                aligned_capabilities.append(cap)

        # Find evidence claims: claims whose text is a verbatim bullet
        evidence_claims = []
        for claim in claims:
            claim_text = claim.get("text", "") if isinstance(claim, dict) else claim.text
            # Check if claim text is a verbatim bullet
            if any(claim_text == bullet for bullet in bullets):
                evidence_claims.append({
                    "text": claim_text,
                    "category": claim.get("category", "") if isinstance(claim, dict) else getattr(claim, "category", ""),
                    "quantified": claim.get("quantified", False) if isinstance(claim, dict) else getattr(claim, "quantified", False),
                    "verification_tier": claim.get("verification_tier", "") if isinstance(claim, dict) else getattr(claim, "verification_tier", ""),
                })

        sheet.append({
            "original_title": title,
            "company": company,
            "start_year": start_year,
            "end_year": end_year,
            "aligned_capabilities": aligned_capabilities,
            "evidence_claims": evidence_claims,
        })

    return sheet


def summarise_knockout_audit(profile: dict, rankings: list[dict]) -> dict:
    """
    Aggregate knockout exposure across rankings.

    Returns {knockouts, has_proxy_knockouts}.
    """
    knockouts_detected = detect_years_knockouts(profile)
    if not knockouts_detected:
        return {"knockouts": [], "has_proxy_knockouts": False}

    # Aggregate per knockout
    aggregated = {}
    for knockout in knockouts_detected:
        raw = knockout["raw"]
        if raw not in aggregated:
            aggregated[raw] = {
                "raw": raw,
                "kind": knockout["kind"],
                "years": knockout["years"],
                "subject": knockout["subject"],
                "classification": knockout["classification"],
                "affected": [],
                "suggestion": _generate_knockout_suggestion(knockout),
            }

    # Build affected list: candidates where titled_years < years <= functional_years
    for ranking in rankings:
        knockout_exposure = ranking.get("knockout_exposure", [])
        for exposure in knockout_exposure:
            raw = exposure.get("raw")
            if raw in aggregated:
                would_eliminate = exposure.get("would_eliminate", False)
                if would_eliminate:
                    candidate_entry = {
                        "candidate_id": ranking.get("candidate_id"),
                        "titled_years": exposure.get("titled_years", 0),
                        "functional_years": exposure.get("functional_years", 0),
                        "winner_overall": ranking.get("winner_signals", {}).get("overall_score", 0) if ranking.get("winner_signals") else 0,
                    }
                    aggregated[raw]["affected"].append(candidate_entry)

    # Calculate counts
    result_knockouts = []
    for knockout in aggregated.values():
        affected_count = len(knockout["affected"])
        top_affected = [a for a in knockout["affected"] if a["winner_overall"] >= 0.75]
        result_knockouts.append({
            "raw": knockout["raw"],
            "kind": knockout["kind"],
            "years": knockout["years"],
            "subject": knockout["subject"],
            "classification": knockout["classification"],
            "suggestion": knockout["suggestion"],
            "affected_count": affected_count,
            "top_affected_count": len(top_affected),
            "affected": knockout["affected"],
        })

    has_proxy = any(k["classification"] == "proxy_knockout" for k in result_knockouts)

    return {
        "knockouts": result_knockouts,
        "has_proxy_knockouts": has_proxy,
    }


def _generate_knockout_suggestion(knockout: dict) -> str:
    """Generate deterministic suggestion for a knockout."""
    kind = knockout["kind"]
    raw = knockout["raw"]
    subject = knockout["subject"]
    years = knockout["years"]

    if kind == "titled_years":
        return (
            f"Replace '{raw}' with evidence of {subject} work in practice — "
            f"outcomes delivered in that capacity, regardless of job title held — "
            f"or confirm the exact title is truly required."
        )
    elif kind == "sector_years":
        return (
            f"Replace '{raw}' with evidence of {subject} work in practice — "
            f"outcomes delivered in the {subject} sector, regardless of job title held — "
            f"or confirm sector specificity is truly required."
        )
    else:  # general_years
        return (
            f"Confirm whether {years} years is a hard floor or a "
            f"proxy for seniority of outcomes."
        )
