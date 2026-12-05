"""Tests for E-5: JD optimization with three categories (required, nice-to-have, disqualifiers)."""
import pytest
from app.engines.jd_optimization import (
    identify_missing_in_profile,
    optimize_capability_profile,
    profile_has_all_three_categories,
)


class TestE5InterrogationDepth:
    """Test E-5: Interrogation must elicit three explicit categories."""

    def test_identify_missing_disqualifiers_question(self):
        """E-5: Should ask about disqualifiers if not mentioned."""
        profile = {
            "title": "Senior Engineer",
            "required_capabilities": ["Python", "Go"],
            "nice_to_have_capabilities": ["Rust", "C++"],
            # No disqualifiers - should be flagged as missing
        }

        gaps = identify_missing_in_profile(profile)

        # Should include disqualifier question
        disqualifier_q = [g for g in gaps if "disqualifier" in g.lower()]
        assert len(disqualifier_q) > 0
        assert any("rule" in g.lower() or "condition" in g.lower() for g in disqualifier_q)

    def test_identify_missing_nice_to_have_question(self):
        """E-5: Should ask about nice-to-have capabilities if not mentioned."""
        profile = {
            "title": "Engineer",
            "required_capabilities": ["Python"],
            "disqualifiers": ["no startup experience"],
            # No nice_to_have - should be flagged as missing
        }

        gaps = identify_missing_in_profile(profile)

        # Should include nice-to-have question
        nice_to_have_q = [g for g in gaps if "nice" in g.lower() or "prefer" in g.lower()]
        assert len(nice_to_have_q) > 0

    def test_all_three_categories_present(self):
        """E-5: Profile has required, nice-to-have, and disqualifiers."""
        profile = {
            "title": "Backend Engineer",
            "required_capabilities": ["Python", "PostgreSQL"],
            "nice_to_have_capabilities": ["Kubernetes", "gRPC"],
            "disqualifiers": ["no enterprise experience", "must work on-site"],
        }

        gaps = identify_missing_in_profile(profile)

        # Should NOT ask for any of the three categories
        disqualifier_q = [g for g in gaps if "disqualifier" in g.lower()]
        nice_to_have_q = [g for g in gaps if "nice" in g.lower() or "prefer" in g.lower()]

        assert len(disqualifier_q) == 0, "Should not ask for disqualifiers when present"
        assert len(nice_to_have_q) == 0, "Should not ask for nice-to-have when present"

    def test_profile_has_all_three_categories(self):
        """E-5: Verify profile_has_all_three_categories() correctly checks structure."""
        # Complete profile with all three
        complete = {
            "title": "Engineer",
            "required_capabilities": ["Python"],
            "nice_to_have_capabilities": ["Go"],
            "disqualifiers": ["no experience"],
        }
        assert profile_has_all_three_categories(complete)

        # Missing nice-to-have
        no_nice = {
            "title": "Engineer",
            "required_capabilities": ["Python"],
            "disqualifiers": ["no experience"],
        }
        assert not profile_has_all_three_categories(no_nice)

        # Missing disqualifiers
        no_disq = {
            "title": "Engineer",
            "required_capabilities": ["Python"],
            "nice_to_have_capabilities": ["Go"],
        }
        assert not profile_has_all_three_categories(no_disq)

        # Missing required
        no_req = {
            "title": "Engineer",
            "nice_to_have_capabilities": ["Go"],
            "disqualifiers": ["no experience"],
        }
        assert not profile_has_all_three_categories(no_req)

    def test_optimize_carries_all_three_forward(self):
        """E-5: optimize_capability_profile must carry all three categories forward."""
        profile = {
            "title": "Senior Engineer",
            "required_skills": ["Python", "Go"],
            "preferred_skills": ["Rust"],
        }

        optimized_result = optimize_capability_profile(profile)
        optimized = optimized_result["optimized_profile"]

        # All three categories should be in optimized profile
        assert "required_capabilities" in optimized or "required_skills" in optimized
        assert "nice_to_have_capabilities" in optimized or "preferred_capabilities" in optimized
        assert "disqualifiers" in optimized

        # Disqualifiers should default to empty list
        assert isinstance(optimized.get("disqualifiers", []), list)

    def test_optimize_preserves_existing_categories(self):
        """E-5: Preserves existing nice-to-have and disqualifiers in optimized profile."""
        profile = {
            "title": "Engineer",
            "required_capabilities": ["Python"],
            "nice_to_have_capabilities": ["Go", "Rust"],
            "disqualifiers": ["no startup", "must be local"],
        }

        optimized_result = optimize_capability_profile(profile)
        optimized = optimized_result["optimized_profile"]

        assert optimized.get("nice_to_have_capabilities") == ["Go", "Rust"]
        assert optimized.get("disqualifiers") == ["no startup", "must be local"]

    def test_optimize_converts_legacy_fields(self):
        """E-5: Converts legacy preferred_skills to nice_to_have_capabilities."""
        profile = {
            "title": "Engineer",
            "required_skills": ["Python", "SQL"],
            "preferred_skills": ["Rust", "gRPC"],
        }

        optimized_result = optimize_capability_profile(profile)
        optimized = optimized_result["optimized_profile"]

        # Should have mapped preferred_skills to nice_to_have_capabilities
        nice_to_have = optimized.get("nice_to_have_capabilities", [])
        assert len(nice_to_have) > 0

    def test_conversation_produces_all_three_categories(self):
        """E-5: Integration - profile from conversation has all three."""
        # Simulate a profile built from conversation answers
        conversation_profile = {
            "title": "Data Scientist",
            "seniority": "senior",
            "domain": "ML/AI",
            # Must-have
            "required_capabilities": ["Python", "PyTorch", "SQL"],
            # Nice-to-have (recruiter was asked and answered)
            "nice_to_have_capabilities": ["Scala", "Big Data experience"],
            # Disqualifiers (recruiter was asked and answered)
            "disqualifiers": ["no academic CV", "cannot work in academia"],
        }

        # Verify all three are present
        assert profile_has_all_three_categories(conversation_profile)

        # Verify identify_missing won't ask for them again
        gaps = identify_missing_in_profile(conversation_profile)
        disq_gaps = [g for g in gaps if "disqualifier" in g.lower()]
        nice_gaps = [g for g in gaps if "nice" in g.lower()]

        assert len(disq_gaps) == 0
        assert len(nice_gaps) == 0
