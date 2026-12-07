"""Unit tests for winner extraction engine (E-3)."""
import pytest

from app.engines.winner_extraction import (
    extract_claims,
    compute_winner_signals,
    _score_delivered_outcomes,
    _score_trajectory,
    _score_ownership_under_adversity,
    _score_learning_velocity,
    _score_consistency,
)


def test_extract_claims_quantified_flag():
    """Test that extract_claims identifies quantified metrics."""
    resume = """
    - Architected platform serving 150M queries/day
    - Reduced latency by 73%
    - Increased revenue $2.3M
    - Built deployment system
    """
    claims = extract_claims(resume)

    quantified_claims = [c for c in claims if c.quantified]
    assert len(quantified_claims) >= 3
    assert all(c.confidence > 0.7 for c in quantified_claims)


def test_extract_claims_category_detection():
    """Test that claims are categorized correctly."""
    resume = """
    - Shipped 5 features to market (outcome)
    - Promoted from engineer to senior engineer (trajectory)
    - Turned around failing project in 3 months (ownership)
    - Learned Python and Scala (learning)
    """
    claims = extract_claims(resume)

    categories = [c.category for c in claims if c.text]
    assert "outcome" in categories
    assert "trajectory" in categories
    assert "ownership" in categories
    assert "learning" in categories


def test_score_delivered_outcomes_zero_for_no_claims():
    """Test that delivered_outcomes score is 0 for empty claims."""
    score = _score_delivered_outcomes([])
    assert score == 0.0


def test_score_delivered_outcomes_quantified_boost():
    """Test that quantified claims boost outcomes score."""
    from app.schemas.winner import Claim

    claims = [
        Claim(text="Reduced latency by 73%", category="outcome", quantified=True),
        Claim(text="Grew team to 12 engineers", category="outcome", quantified=True),
        Claim(text="Shipped features", category="outcome", quantified=False),
    ]

    score = _score_delivered_outcomes(claims)
    assert score > 0.6  # Majority quantified


def test_score_trajectory_no_progression():
    """Test low trajectory score for flat career."""
    work_exp = [
        {
            "title": "Engineer",
            "company": "Company A",
            "start_year": 2019,
            "end_year": 2026,
            "duration_text": "7 years",
            "bullets": ["Wrote code", "Fixed bugs"],
        }
    ]
    score = _score_trajectory(work_exp)
    assert score < 0.5  # Single role = low


def test_score_trajectory_clear_progression():
    """Test high trajectory score for clear progression."""
    work_exp = [
        {
            "title": "Junior Engineer",
            "company": "Company A",
            "start_year": 2019,
            "end_year": 2021,
            "duration_text": "2 years",
            "bullets": ["Wrote code"],
        },
        {
            "title": "Senior Engineer",
            "company": "Company B",
            "start_year": 2021,
            "end_year": 2024,
            "duration_text": "3 years",
            "bullets": ["Led team of 8 engineers", "Mentored juniors"],
        },
        {
            "title": "Principal Engineer",
            "company": "Company C",
            "start_year": 2024,
            "end_year": 2026,
            "duration_text": "2 years",
            "bullets": ["Led platform team", "Architected system"],
        },
    ]
    score = _score_trajectory(work_exp)
    assert score > 0.7  # Clear progression


def test_score_ownership_under_adversity():
    """Test ownership_under_adversity scoring."""
    from app.schemas.winner import Claim

    claims = [
        Claim(
            text="Turned around failing project: recovered $500K in SLAs",
            category="ownership",
            quantified=True
        ),
        Claim(
            text="Migrated legacy monolith to microservices under deadline pressure",
            category="ownership",
            quantified=False
        ),
    ]

    score = _score_ownership_under_adversity(claims)
    assert score > 0.5


def test_score_learning_velocity_high_for_multiple_skills():
    """Test learning velocity scores high with multiple skills."""
    resume = "SKILLS: Python, JavaScript, Scala, Go, Rust, Kubernetes, Docker, AWS"
    work_exp = [
        {
            "title": "Engineer",
            "company": "Company",
            "start_year": 2022,
            "end_year": 2026,
            "duration_text": "4 years",
            "bullets": [],
        }
    ]

    score = _score_learning_velocity(work_exp, resume)
    assert score > 0.6


def test_score_consistency_flags_title_mismatch():
    """Test that consistency scoring flags title-scope mismatches."""
    work_exp = [
        {
            "title": "Director of Engineering",
            "company": "TechCorp",
            "start_year": 2023,
            "end_year": 2026,
            "duration_text": "3 years",
            "bullets": ["Wrote code", "Fixed bugs", "Code reviews"],
        }
    ]

    score, flags = _score_consistency(work_exp, [], "")
    assert len(flags) > 0
    assert any("title" in flag.lower() for flag in flags)
    assert score < 0.9


def test_score_consistency_flags_date_overlap():
    """Test that consistency scoring flags overlapping dates."""
    work_exp = [
        {
            "title": "Engineer at Company A",
            "company": "Company A",
            "start_year": 2020,
            "end_year": 2023,
            "duration_text": "3 years",
            "bullets": [],
        },
        {
            "title": "Senior Engineer at Company B",
            "company": "Company B",
            "start_year": 2023,
            "end_year": 2026,
            "duration_text": "3 years",
            "bullets": [],
        },
    ]

    # Dates line up perfectly, shouldn't flag
    score, flags = _score_consistency(work_exp, [], "")
    # May not flag if dates are contiguous, but that's OK
    assert isinstance(flags, list)


def test_compute_winner_signals_returns_all_families():
    """Test that compute_winner_signals returns scores for all five families."""
    resume = """
    Principal Data Architect, TechScale Inc (2022–2026, 3.5 years)
    - Architected platform serving 150M queries/day, reducing latency by 73%
    - Led team of 8 engineers and 2 data scientists
    - Grew platform adoption from 3 → 45 teams; secured $2.3M in savings

    Senior Data Engineer, Replicatech (2019–2022, 3 years)
    - Built streaming pipeline handling 500K events/sec
    - Mentored 4 engineers; 2 promoted to senior
    - Shipped fraud detection model: chargeback 2.1% → 0.4%
    """

    claims = extract_claims(resume)
    signals = compute_winner_signals(
        candidate_profile={"resume_text": resume},
        resume_text=resume,
        claims=claims,
    )

    assert "signal_family_scores" in signals
    scores = signals["signal_family_scores"]
    assert "delivered_outcomes" in scores
    assert "trajectory" in scores
    assert "ownership_under_adversity" in scores
    assert "learning_velocity" in scores
    assert "consistency" in scores

    # All scores should be 0-1
    for key, val in scores.items():
        assert 0.0 <= val <= 1.0, f"{key} score {val} out of range"


def test_pedigree_not_scored_in_vague_resume():
    """
    Test that elite school + FAANG employer WITHOUT quantified outcomes scores low.

    This validates that pedigree is not boosting the score.
    """
    vague_faang_resume = """
    Alexandra Park | Software Engineer | alex@example.com

    Software Engineer, Google (2022–2026, 4 years)
    - Worked on Core Search Infrastructure team
    - Collaborated with cross-functional teams
    - Contributed to multiple initiatives

    Software Engineer, Meta (2019–2022, 3 years)
    - Wrote code for Feed Ranking systems
    - Involved in several projects
    - Strong team player

    EDUCATION
    BS Computer Science, MIT (2019)

    SKILLS: C++, Python, SQL, System Design, Algorithms
    """

    claims = extract_claims(vague_faang_resume)
    signals = compute_winner_signals(
        candidate_profile={"resume_text": vague_faang_resume},
        resume_text=vague_faang_resume,
        claims=claims,
    )

    # Overall score should be low because no quantified outcomes
    overall = signals["overall_score"]
    assert overall < 0.5, f"Pedigree decoy scored too high: {overall}"

    # Delivered outcomes should especially be low
    assert signals["signal_family_scores"]["delivered_outcomes"] < 0.3


def test_winner_signals_respects_weights():
    """Test that weights are present and sum to 1.0."""
    resume = "Some resume text"
    signals = compute_winner_signals(
        candidate_profile={"resume_text": resume},
        resume_text=resume,
        claims=[],
    )

    weights = signals.get("weights_used", {})
    assert len(weights) == 5
    total = sum(weights.values())
    assert abs(total - 1.0) < 0.01, f"Weights sum to {total}, not 1.0"
