"""JD optimization engine: profile gap identification and optimization."""
from typing import Any, List, Optional


def identify_missing_in_profile(profile: dict, elicited_fields: set = None) -> List[str]:
    """
    Identify gaps in a capability profile to surface as clarifying questions.
    E-5: Explicitly asks for disqualifiers and nice-to-have capabilities.

    Args:
        profile: Capability profile dict
        elicited_fields: Set of field names that have been explicitly asked and answered.
                        Fields in this set that have empty/None values are NOT re-raised as gaps.

    Returns list of FIELD NAMES (stable keys) for missing fields, with questions embedded
    in the return format for display. Field names are:
    - "team_size", "work_location", "domain", "seniority", "experience_years",
    - "required_capabilities", "nice_to_have_capabilities", "disqualifiers"
    """
    gaps = []
    elicited_fields = elicited_fields or set()

    # Check for team structure
    if "team_size" not in profile and "team_structure" not in profile:
        if "team_size" not in elicited_fields:
            gaps.append("team_size")

    # Check for work location / remote policy
    if "work_location" not in profile and "remote_policy" not in profile:
        if "work_location" not in elicited_fields:
            gaps.append("work_location")

    # Check for domain / domain experience
    if "domain" not in profile and "required_domain_experience" not in profile:
        if "domain" not in elicited_fields:
            gaps.append("domain")

    # Check for seniority if title is too generic
    if "title" in profile and "seniority" not in profile:
        if any(word in profile["title"].lower() for word in ["engineer", "analyst", "manager"]):
            if "seniority" not in elicited_fields:
                gaps.append("seniority")

    # Check for experience years
    if "experience_years" not in profile and "required_domain_experience" not in profile:
        if "experience_years" not in elicited_fields:
            gaps.append("experience_years")

    # Check for required skills
    if not profile.get("required_skills") and not profile.get("required_capabilities"):
        gaps.append("required_capabilities")

    # E-5: Check for nice-to-have capabilities (explicitly ask if not mentioned)
    # Skip if already elicited (even if answer was empty list)
    if not profile.get("nice_to_have_capabilities") and not profile.get("preferred_capabilities"):
        if "nice_to_have_capabilities" not in elicited_fields:
            gaps.append("nice_to_have_capabilities")

    # E-5: Check for disqualifiers (explicitly ask if not mentioned)
    # Skip if already elicited (even if answer was empty list)
    if not profile.get("disqualifiers"):
        if "disqualifiers" not in elicited_fields:
            gaps.append("disqualifiers")

    return gaps


def gap_to_question(gap: str) -> str:
    """Convert gap field name to a human-readable clarifying question.

    Used by orchestrator to display questions to recruiters.
    """
    questions_map = {
        "team_size": "No team structure specified; is this a solo hire, team lead role, or part of a larger team?",
        "work_location": "No work location specified; is this role 100% on-site, hybrid, or fully remote?",
        "domain": "No domain or industry experience requirement specified; are you looking for domain specialists or open to adjacent backgrounds?",
        "seniority": "No seniority level specified; is this junior, mid-level, senior, or lead?",
        "experience_years": "No experience requirement specified; are you looking for entry-level, mid-career, or highly experienced candidates?",
        "required_capabilities": "No specific skills or capabilities listed; what are the core technical or functional requirements?",
        "nice_to_have_capabilities": "No nice-to-have capabilities listed; are there preferred but non-critical skills that would enhance a candidate?",
        "disqualifiers": "No disqualifiers mentioned; are there any conditions that would rule a candidate out (e.g., no enterprise experience, cannot work on-site, etc.)?",
    }
    return questions_map.get(gap, f"Could you clarify the {gap}?")


def optimize_capability_profile(
    profile: dict,
    constraints: Optional[dict] = None,
) -> dict[str, Any]:
    """
    Refine a capability profile based on market data and consistency checks.
    E-5: Carries all three categories (required, nice-to-have, disqualifiers).

    Args:
        profile: Capability profile from intake engine
        constraints: Optional {"max_difficulty_score": int, "min_candidate_pool": int}

    Returns dict with:
        - original_profile: input profile
        - optimized_profile: refined profile (carries all three categories forward)
        - optimizations: list of suggested changes
        - consistency_issues: list of potential conflicts
        - estimated_pool_size: estimate like "100-200 qualified candidates"
    """
    optimizations = []
    consistency_issues = []
    constraints = constraints or {}

    # Check consistency between seniority and experience_years
    seniority_map = {
        "junior": (0, 3),
        "mid": (2, 7),
        "senior": (5, 15),
        "lead": (8, 25),
    }

    seniority = profile.get("seniority", "").lower()
    exp_years_str = profile.get("experience_years", "")

    if seniority in seniority_map and exp_years_str:
        exp_min, exp_max = seniority_map[seniority]
        # Try to parse experience_years (e.g., "15+", "10-15", "7")
        if "+" in str(exp_years_str):
            try:
                exp_val = int(str(exp_years_str).replace("+", ""))
                if exp_val > exp_max:
                    consistency_issues.append(
                        f"Seniority level '{seniority}' typically aligns with {exp_min}-{exp_max} years, but profile requires {exp_years_str}. Consider clarifying if this is a growth role or mislabeled seniority."
                    )
            except (ValueError, TypeError):
                pass

    # Detect over-constrained skills (too many required = small pool)
    required_skills = profile.get("required_skills", [])
    if isinstance(required_skills, list) and len(required_skills) > 5:
        optimizations.append({
            "field": "required_skills",
            "original": f"{len(required_skills)} required skills: {', '.join(required_skills[:5])}...",
            "suggested": f"Consider marking {len(required_skills) - 4} as 'preferred' instead to widen candidate pool",
            "reasoning": "Candidates with ALL of 7+ specific tools are rare; moving some to 'nice-to-have' typically widens pool without sacrificing role fit.",
            "impact": "widens_pool",
        })

    # Check for competing requirements
    if profile.get("experience_years") and str(profile.get("experience_years", "")).startswith("15+"):
        if profile.get("seniority") in ["junior", "mid"]:
            consistency_issues.append(
                "Experience requirement (15+ years) conflicts with seniority level (junior/mid). These are usually incompatible."
            )

    # Estimate candidate pool based on constraints and profile specificity
    specificity_score = len(profile.get("required_skills", [])) + len(profile.get("required_capabilities", []))
    if constraints.get("min_candidate_pool"):
        if specificity_score > 5:
            optimizations.append({
                "field": "specificity",
                "original": f"{specificity_score} required elements",
                "suggested": f"Reduce to 3-4 core requirements to meet min_candidate_pool={constraints['min_candidate_pool']}",
                "reasoning": "High specificity exponentially reduces candidate availability. Market typically shows 50-70% per additional constraint.",
                "impact": "widens_pool",
            })

    # Estimate pool size (heuristic)
    if specificity_score > 7:
        pool_estimate = "10-50 qualified candidates"
    elif specificity_score > 4:
        pool_estimate = "50-200 qualified candidates"
    else:
        pool_estimate = "200+ qualified candidates"

    # E-5: Build optimized profile carrying forward all three categories
    optimized_profile = {**profile}

    # Ensure all three categories are present (empty lists if not provided)
    if "required_capabilities" not in optimized_profile:
        optimized_profile["required_capabilities"] = profile.get("required_skills", [])
    if "nice_to_have_capabilities" not in optimized_profile:
        optimized_profile["nice_to_have_capabilities"] = profile.get("preferred_capabilities", profile.get("preferred_skills", []))
    if "disqualifiers" not in optimized_profile:
        optimized_profile["disqualifiers"] = []

    return {
        "original_profile": profile,
        "optimized_profile": optimized_profile,
        "optimizations": optimizations,
        "consistency_issues": consistency_issues,
        "estimated_pool_size": pool_estimate,
    }


def profile_has_all_three_categories(profile: dict) -> bool:
    """
    E-5: Check if profile has all three categories filled (even if empty lists).
    Returns True if profile has required_capabilities, nice_to_have_capabilities, and disqualifiers.
    """
    has_required = "required_capabilities" in profile or "required_skills" in profile
    has_nice_to_have = "nice_to_have_capabilities" in profile or "preferred_capabilities" in profile or "preferred_skills" in profile
    has_disqualifiers = "disqualifiers" in profile

    return has_required and has_nice_to_have and has_disqualifiers
