"""Tests for front door schemas."""
import pytest
from app.schemas.front_door import RoleBrief, CapabilityProfile, IntakeProgress


class TestRoleBrief:
    """Test RoleBrief schema."""
    
    def test_role_brief_minimal(self):
        """Should accept minimal role brief."""
        brief = RoleBrief(title="Senior Engineer")
        assert brief.title == "Senior Engineer"
        assert brief.seniority is None
    
    def test_role_brief_full(self):
        """Should accept fully populated role brief."""
        brief = RoleBrief(
            title="Backend Engineer",
            seniority="senior",
            domain="infrastructure",
            team_size="5-10",
            budget_signal="flexible",
            urgency="high",
        )
        assert brief.title == "Backend Engineer"
        assert brief.seniority == "senior"
        assert brief.domain == "infrastructure"
    
    def test_role_brief_dict_conversion(self):
        """Should convert to/from dict."""
        data = {
            "title": "Data Scientist",
            "seniority": "mid",
        }
        brief = RoleBrief(**data)
        assert brief.model_dump(exclude_none=True) == data


class TestCapabilityProfile:
    """Test CapabilityProfile schema."""

    def test_capability_profile_minimal(self):
        """Should accept minimal profile."""
        profile = CapabilityProfile(
            title="Engineer",
            required_capabilities=["Python", "SQL"],
        )
        assert profile.title == "Engineer"
        assert profile.required_capabilities == ["Python", "SQL"]

    def test_capability_profile_full(self):
        """Should accept full profile."""
        profile = CapabilityProfile(
            title="Senior Backend Engineer",
            seniority="senior",
            domain="cloud",
            required_capabilities=["Go", "Kubernetes", "PostgreSQL"],
            preferred_capabilities=["Rust", "gRPC"],
            experience_years=7,
            team_size="3-5",
            work_location="hybrid",
        )
        assert profile.title == "Senior Backend Engineer"
        assert len(profile.required_capabilities) == 3
        assert len(profile.preferred_capabilities) == 2

    def test_capability_profile_as_dict(self):
        """Should serialize to dict."""
        profile = CapabilityProfile(
            title="Engineer",
            required_capabilities=["Python"],
        )
        data = profile.model_dump(exclude_none=True)
        assert "title" in data
        assert "required_capabilities" in data

    def test_capability_profile_e5_nice_to_have(self):
        """E-5: Should accept nice_to_have_capabilities field."""
        profile = CapabilityProfile(
            title="Engineer",
            required_capabilities=["Python"],
            nice_to_have_capabilities=["Go", "Rust"],
        )
        assert profile.required_capabilities == ["Python"]
        assert profile.nice_to_have_capabilities == ["Go", "Rust"]
        assert profile.nice_to_have_capabilities == ["Go", "Rust"]

    def test_capability_profile_e5_disqualifiers(self):
        """E-5: Should accept disqualifiers field."""
        profile = CapabilityProfile(
            title="Engineer",
            required_capabilities=["Python"],
            disqualifiers=["no startup experience", "must work on-site"],
        )
        assert profile.disqualifiers == ["no startup experience", "must work on-site"]

    def test_capability_profile_all_three_categories(self):
        """E-5: Profile with all three categories (required, nice-to-have, disqualifiers)."""
        profile = CapabilityProfile(
            title="Senior Backend Engineer",
            required_capabilities=["Python", "PostgreSQL"],
            nice_to_have_capabilities=["Go", "Kubernetes"],
            disqualifiers=["no enterprise experience", "cannot work on-site"],
            seniority="senior",
            domain="infrastructure",
        )
        assert len(profile.required_capabilities) == 2
        assert len(profile.nice_to_have_capabilities) == 2
        assert len(profile.disqualifiers) == 2

    def test_capability_profile_empty_lists_default(self):
        """E-5: Default values for new fields are empty lists."""
        profile = CapabilityProfile(title="Engineer")
        assert profile.nice_to_have_capabilities == []
        assert profile.disqualifiers == []
        assert profile.required_capabilities == []

    def test_capability_profile_backward_compat_preferred(self):
        """E-5: Should still support preferred_capabilities for backward compatibility."""
        profile = CapabilityProfile(
            title="Engineer",
            required_capabilities=["Python"],
            preferred_capabilities=["Go"],  # Old field still works
        )
        assert profile.preferred_capabilities == ["Go"]
        # nice_to_have_capabilities would be empty (separate field)
        assert profile.nice_to_have_capabilities == []


class TestIntakeProgress:
    """Test IntakeProgress schema."""
    
    def test_intake_progress_stage_1(self):
        """Should track stage 1 progress."""
        progress = IntakeProgress(
            stage="intake",
            percent_complete=25,
            missing_fields=["seniority", "domain"],
            next_question="What is the seniority level for this role?",
        )
        assert progress.stage == "intake"
        assert progress.percent_complete == 25
        assert len(progress.missing_fields) == 2
    
    def test_intake_progress_stage_2(self):
        """Should track stage 2 (interrogation)."""
        progress = IntakeProgress(
            stage="interrogation",
            percent_complete=60,
            missing_fields=["work_location"],
            next_question="Is this role on-site, remote, or hybrid?",
        )
        assert progress.stage == "interrogation"
        assert progress.percent_complete == 60
    
    def test_intake_progress_stage_3(self):
        """Should track stage 3 (ranking)."""
        progress = IntakeProgress(
            stage="ranking",
            percent_complete=100,
            missing_fields=[],
            next_question=None,
        )
        assert progress.stage == "ranking"
        assert progress.percent_complete == 100
        assert progress.missing_fields == []
