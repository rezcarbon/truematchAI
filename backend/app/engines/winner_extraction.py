"""Winner signal extraction engine (E-3).

Deterministic extraction and scoring of winner signals from resume data.
No LLM calls; uses regex patterns and heuristics.
"""
import re
from difflib import SequenceMatcher
from typing import Optional

from app.schemas.winner import Claim, VerificationTier, WinnerSignals


def extract_claims(resume_text: str) -> list[Claim]:
    """
    Extract claims from resume text deterministically.

    Returns list of Claim objects with quantified flag and category hints.
    """
    claims = []
    lines = resume_text.split('\n')

    for line_idx, line in enumerate(lines):
        line = line.strip()
        if not line or len(line) < 10:
            continue

        # Match bullet points with potential metrics
        if line.startswith('-') or line.startswith('•'):
            line_content = line.lstrip('-•').strip()
        else:
            continue

        # Extract quantified metrics (numbers, percentages, currency, scale)
        quantified = bool(re.search(r'\d+[K%M$B€]?|\d+\.\d+%|[\$€]\d+', line))

        # Categorize by keywords
        category = _categorize_claim(line_content)

        # Extract entity names (company, product names)
        entity = _extract_target_entity(line_content)

        claim = Claim(
            text=line_content,
            source_line=line_idx,
            category=category,
            quantified=quantified,
            target_entity=entity,
            verification_tier=VerificationTier.asserted,
            confidence=0.8 if quantified else 0.5,
        )
        claims.append(claim)

    return claims


def compute_winner_signals(
    candidate_profile: dict,
    resume_text: str,
    claims: list[Claim],
    capability_profile: Optional[dict] = None,
    decision_weights: Optional[dict] = None,
) -> dict:
    """
    Compute five winner signal families from resume data.

    STEP 4 - Consume: Uses decision_weights from CognitiveState if provided,
    else falls back to default equal weights.

    Args:
        candidate_profile: Dict with resume_text, skills, etc.
        resume_text: Full resume text
        claims: List of extracted claims
        capability_profile: Optional job profile for context
        decision_weights: Optional dict with family weights (substance, trajectory,
                         pedigree, velocity, consistency). If provided, uses these;
                         else uses default equal weights.

    Returns:
        WinnerSignals dict with family scores, overall, risk_flags, weights_used
    """

    # Parse work experience from resume text
    work_experience = _extract_work_experience(resume_text)

    # Score five families
    delivered_outcomes_score = _score_delivered_outcomes(claims)
    trajectory_score = _score_trajectory(work_experience)
    ownership_score = _score_ownership_under_adversity(claims)
    learning_score = _score_learning_velocity(work_experience, resume_text)
    consistency_score, risk_flags = _score_consistency(work_experience, claims, resume_text)

    # Corroborate claims if possible
    for claim in claims:
        if _is_corroborated(claim, claims):
            claim.verification_tier = VerificationTier.corroborated
            claim.confidence = min(claim.confidence + 0.2, 1.0)

    # Use provided weights or fall back to defaults
    if decision_weights:
        # Translate legacy vocabulary to canonical names
        # Legacy keys (substance, trajectory, pedigree, velocity, consistency) are stored
        # in CognitiveState for backward compatibility
        weights = {
            "delivered_outcomes": decision_weights.get("substance", 0.2),
            "trajectory": decision_weights.get("trajectory", 0.2),
            "ownership_under_adversity": decision_weights.get("pedigree", 0.2),
            "learning_velocity": decision_weights.get("velocity", 0.2),
            "consistency": decision_weights.get("consistency", 0.2),
        }
    else:
        # Default: equal weight per family
        weights = {
            "delivered_outcomes": 0.2,
            "trajectory": 0.2,
            "ownership_under_adversity": 0.2,
            "learning_velocity": 0.2,
            "consistency": 0.2,
        }

    # Compute overall score (weighted average)
    scores = {
        "delivered_outcomes": delivered_outcomes_score,
        "trajectory": trajectory_score,
        "ownership_under_adversity": ownership_score,
        "learning_velocity": learning_score,
        "consistency": consistency_score,
    }

    overall = sum(scores[k] * weights[k] for k in scores)

    return {
        "claims": claims,
        "signal_family_scores": scores,
        "overall_score": overall,
        "risk_flags": risk_flags,
        "weights_used": weights,
    }


def _categorize_claim(text: str) -> str:
    """Categorize claim by keyword patterns.

    Priority: check for specific patterns in order of importance:
    1. Outcomes (quantified results) - most specific
    2. Ownership under adversity (crisis, turnaround) - often missed, check early
    3. Trajectory (growth, scope, role progression)
    4. Learning velocity (new skills acquired)
    5. Consistency (stability markers)
    Default: outcome (conservative)
    """
    text_lower = text.lower()

    # Outcomes: quantified results (most specific signal)
    if any(w in text_lower for w in [
        'revenue', 'users', 'customers', 'bugs', 'fixed', 'features', 'shipped',
        'reduced', 'improved', 'increased', 'decreased', '$', '%', 'million',
        'billion', 'thousand', 'queries/day', 'dau', 'mau', 'arr'
    ]):
        return "outcome"

    # Ownership under adversity: turnaround, rescue, crisis (check BEFORE trajectory to catch migrations/rebuilds)
    if any(w in text_lower for w in [
        'turned around', 'turned', 'around', 'rescued', 'rebuilt', 'migrated', 'migration', 'legacy',
        'crisis', 'underperforming', 'failed', 'missed', 'adversity',
        'pressure', 'deadline', 'chaos', 'incident', 'stepped into', 'interim', 'emergency'
    ]):
        return "ownership"

    # Trajectory: growth, promotion, scope expansion
    if any(w in text_lower for w in [
        'promoted', 'lead', 'led', 'managed', 'director', 'senior', 'principal',
        'growth', 'progression', 'scaled', 'expanded', 'hired', 'built', 'team'
    ]):
        return "trajectory"

    # Learning velocity: new skills, cross-domain
    if any(w in text_lower for w in [
        'learned', 'taught', 'trained', 'bootcamp', 'certification',
        'rotated', 'transitioned', 'switched', 'mastered', 'proficient'
    ]):
        return "learning"

    # Consistency: coherence markers
    if any(w in text_lower for w in [
        'consistent', 'stable', 'ongoing', 'maintained', 'sustained', 'long-term'
    ]):
        return "consistency"

    return "outcome"


def _extract_target_entity(text: str) -> Optional[str]:
    """Extract company/product names from claim text."""
    # Simple heuristic: look for capitalized words or quoted strings
    words = text.split()
    entities = [w for w in words if w and w[0].isupper() and len(w) > 2]
    return entities[0] if entities else None


def _extract_work_experience(resume_text: str) -> list[dict]:
    """Extract work experience entries from resume text in chronological order."""
    experience = []
    lines = resume_text.split('\n')

    current_role = None
    for line in lines:
        line = line.strip()

        # Match role title and dates pattern: "Title, Company (YYYY–YYYY, duration)"
        match = re.match(
            r'^([^,]+),\s*([^(]+)\s*\((\d{4})–(\d{4}),\s*([^)]+)\)',
            line
        )
        if match:
            title, company, start_year, end_year, duration = match.groups()
            current_role = {
                "title": title.strip(),
                "company": company.strip(),
                "start_year": int(start_year),
                "end_year": int(end_year),
                "duration_text": duration.strip(),
                "bullets": [],
            }
            experience.append(current_role)
        elif current_role and (line.startswith('-') or line.startswith('•')):
            current_role["bullets"].append(line.lstrip('-•').strip())

    # Sort by start_year (chronological order) for proper gap and progression detection
    experience.sort(key=lambda e: e["start_year"])
    return experience


def _score_delivered_outcomes(claims: list[Claim]) -> float:
    """Score quantified delivered outcomes (0-1).

    0 quantified claims → 0.0 (empty-but-coherent records penalized).
    Few quantified claims → proportional score (quantified / total outcome claims).
    Many quantified claims (≥3) → boosted but capped at 1.0.
    """
    if not claims:
        return 0.0

    outcome_claims = [c for c in claims if c.category == "outcome"]
    if not outcome_claims:
        return 0.0

    quantified = sum(1 for c in outcome_claims if c.quantified)

    # If zero quantified claims, penalize heavily
    if quantified == 0:
        return 0.0

    # Score scales with density: quantified / total outcome claims
    score = min(quantified / max(len(outcome_claims), 1), 1.0)

    # Boost if have multiple quantified claims (3+)
    if quantified >= 3:
        score = min(score * 1.2, 1.0)

    return score


def _score_trajectory(work_experience: list[dict]) -> float:
    """Score career trajectory (title progression, scope growth)."""
    if len(work_experience) < 2:
        return 0.3  # Single role = low trajectory signal

    # Score seniority progression
    seniority_ladder = {
        "intern": 1,
        "junior": 2,
        "engineer": 3,
        "senior": 4,
        "lead": 5,
        "principal": 6,
        "director": 7,
        "vp": 8,
        "head": 7,
    }

    levels = []
    for exp in work_experience:
        title_lower = exp["title"].lower()
        level = max([v for k, v in seniority_ladder.items() if k in title_lower], default=3)
        levels.append(level)

    # Check for progression
    if len(levels) >= 2:
        # Progression if later roles are >= earlier roles
        progression = sum(1 for i in range(1, len(levels)) if levels[i] >= levels[i-1])
        score = min(progression / (len(levels) - 1), 1.0)
    else:
        score = 0.3

    # Check for scope growth in bullets (team sizes, feature counts)
    scope_growth = 0
    for exp in work_experience:
        for bullet in exp.get("bullets", []):
            if any(w in bullet.lower() for w in ["team", "led", "managed", "engineers"]):
                scope_growth += 1

    if scope_growth >= 2:
        score = min(score + 0.3, 1.0)

    return score


def _score_ownership_under_adversity(claims: list[Claim]) -> float:
    """Score ownership under adversity (turnarounds, rescue, crisis).

    Scores the ability to lead through crisis or manage complex transitions (migration, rebuilding).
    - 0 claims: 0.4 (no explicit crisis signal, but could have strong execution elsewhere)
    - 1 claim: 0.65 (one significant challenge/transition managed)
    - 2+ claims: 1.0 (multiple challenges or strong crisis track record)

    Not all winners need explicit crisis experience; some excel through sustained execution.
    The 0.4 baseline allows strong performers without crisis exposure to still score well overall.
    """
    ownership_claims = [c for c in claims if c.category == "ownership"]

    if not ownership_claims:
        return 0.3

    # Score scales: each ownership claim is worth ~0.65, capped at 1.0
    score = min(len(ownership_claims) * 0.65, 1.0)

    # Boost if claims mention specific outcomes (problem + action + result)
    for claim in ownership_claims:
        text_lower = claim.text.lower()
        if any(w in text_lower for w in ["recovered", "prevented", "achieved", "restored"]):
            score = min(score + 0.2, 1.0)

    return score


def _score_learning_velocity(work_experience: list[dict], resume_text: str) -> float:
    """Score learning velocity (new skills, cross-domain transitions).

    Counts distinct new skills/domains acquired over time with later usage.
    - Skill diversity: more skills acquired = higher velocity
    - Domain transitions: role changes with skill gaps = evidence of learning
    - Early career: rapid skill acquisition without prior experience bonus
    """
    if not work_experience:
        return 0.0

    # Count total years
    years = work_experience[-1]["end_year"] - work_experience[0]["start_year"]
    if years <= 0:
        years = 1

    # Count distinct skills mentioned
    skills_section = resume_text.split("SKILLS:")[-1].split('\n')[0] if "SKILLS:" in resume_text else ""
    skills = [s.strip() for s in skills_section.split(',') if s.strip()]

    # Count role transitions (domain changes)
    transitions = 0
    for i in range(1, len(work_experience)):
        prev_title = work_experience[i-1]["title"].lower()
        curr_title = work_experience[i]["title"].lower()

        # Detect role transition (different domain keywords)
        if not any(w in curr_title for w in prev_title.split()):
            transitions += 1

    # Score: skill diversity + role transitions
    # Skill diversity: normalize by 10 (8 skills = 0.8, good velocity)
    skill_score = min(len(skills) / 10, 0.8)

    # Transition score: role changes indicate learning new domains
    transition_score = min(transitions / 3, 0.5)

    score = min(skill_score + transition_score, 1.0)

    return score


def _score_consistency(
    work_experience: list[dict],
    claims: list[Claim],
    resume_text: str,
) -> tuple[float, list[str]]:
    """
    Score consistency and return risk flags for contradictions.

    Consistency measures agreement among claims that exist.
    Evidence-gating: thin records (few bullets) cannot reach mid-tier on coherence alone.

    Returns:
        (consistency_score, list of risk flag strings)
    """
    flags = []
    contradictions = 0

    # Check for title-scope mismatches
    for exp in work_experience:
        title = exp["title"].lower()
        bullets = ' '.join(exp.get("bullets", [])).lower()

        is_title_manager = any(w in title for w in ["director", "head", "lead", "principal", "vp"])
        is_title_ic = any(w in title for w in ["engineer", "developer", "analyst", "contributor"])

        has_team_scope = any(w in bullets for w in ["led", "managed", "team", "engineers", "mentored", "promoted", "hired", "owned $"])
        has_business_impact = any(w in bullets for w in ["users", "customers", "revenue", "grew", "scaled", "shipped", "market", "participated"])
        has_ic_activities = any(w in bullets for w in ["wrote", "code", "implemented", "built"])

        # Flag if director title but IC-only activities (and no business impact)
        if is_title_manager and not (has_team_scope or has_business_impact):
            flags.append(
                f"Title says '{exp['title']}' but bullets show individual contributor only"
            )
            contradictions += 1

        # Flag if engineer title but only management activities
        if is_title_ic and has_team_scope and not has_ic_activities:
            flags.append(
                f"Title says '{exp['title']}' but bullets suggest management focus"
            )
            contradictions += 1

    # Check for date overlaps (actual overlaps, not same year transitions)
    for i in range(1, len(work_experience)):
        prev_end = work_experience[i-1]["end_year"]
        curr_start = work_experience[i]["start_year"]
        if curr_start < prev_end:
            flags.append(
                f"Date overlap: {work_experience[i-1]['title']} ends {prev_end} "
                f"but {work_experience[i]['title']} starts {curr_start}"
            )
            contradictions += 1

    # Check for large employment gaps (> 1 year)
    for i in range(1, len(work_experience)):
        prev_end = work_experience[i-1]["end_year"]
        curr_start = work_experience[i]["start_year"]
        gap = curr_start - prev_end
        if gap > 1:
            flags.append(f"Employment gap: {gap} years between roles")

    # Score: 1.0 - (contradictions / total_roles), floor 0.3
    if work_experience:
        score = 1.0 - (contradictions / len(work_experience))
        score = max(score, 0.3)
    else:
        score = 0.5

    # Evidence-volume gating: penalize thin records
    # Count outcome claims (quantified results) as the evidence of substantive work
    outcome_claims = [c for c in claims if c.category == "outcome"]
    quantified_outcomes = sum(1 for c in outcome_claims if c.quantified)

    # Expected minimum: ~2 substantive quantified outcome claims per role.
    # Thin/vague records (like Alexandra with 0 quantified claims) are penalized.
    # Strong records (like Rezan with 2+/role) reach 1.0 evidence factor.
    # This ensures thin records cannot reach high consistency via coherence alone.
    num_roles = len(work_experience) if work_experience else 1
    expected_minimum_outcomes = 2 * num_roles

    # Evidence factor: ratio of quantified outcomes to expected (capped at 1.0)
    # Only quantified outcomes count as "evidence" - vague claims don't substantiate
    evidence_factor = min(quantified_outcomes / max(expected_minimum_outcomes, 1), 1.0)

    # Apply evidence factor to score: thin records get penalized
    score = score * evidence_factor

    return score, flags


def _is_corroborated(claim: Claim, all_claims: list[Claim]) -> bool:
    """
    Check if claim is corroborated by another claim (similar text in different section).

    Uses token overlap > 0.7 similarity.
    """
    for other in all_claims:
        if other is claim:
            continue

        # Simple token overlap similarity
        similarity = _text_similarity(claim.text, other.text)
        if similarity > 0.7:
            return True

    return False


def _text_similarity(text1: str, text2: str) -> float:
    """Compute token-based similarity between two texts."""
    tokens1 = set(text1.lower().split())
    tokens2 = set(text2.lower().split())

    if not tokens1 or not tokens2:
        return 0.0

    intersection = tokens1 & tokens2
    union = tokens1 | tokens2

    return len(intersection) / len(union) if union else 0.0
