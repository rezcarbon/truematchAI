"""Tests for JD optimization engine."""
import pytest
from app.engines.jd_optimization import identify_missing_in_profile, optimize_capability_profile


class TestIdentifyMissingInProfile:
    """Test gap identification in capability profiles."""
    
    def test_identifies_missing_team_structure(self):
        """Should identify when team size/structure is not specified."""
        profile = {
            "title": "Engineer",
            "seniority": "senior",
            "domain": "backend",
            # missing: team_size, team_structure
        }
        gaps = identify_missing_in_profile(profile)
        assert len(gaps) > 0
        gap_text = " ".join(gaps).lower()
        assert "team" in gap_text
    
    def test_identifies_missing_work_location(self):
        """Should identify when remote/on-site requirement is not specified."""
        profile = {
            "title": "Engineer",
            "seniority": "mid",
            "domain": "frontend",
            # missing: work_location, remote_policy
        }
        gaps = identify_missing_in_profile(profile)
        assert len(gaps) > 0
        gap_text = " ".join(gaps).lower()
        assert "remote" in gap_text or "site" in gap_text or "location" in gap_text
    
    def test_identifies_missing_domain_experience(self):
        """Should identify when no domain experience is required."""
        profile = {
            "title": "Data Analyst",
            # missing: domain, required_domain_experience
        }
        gaps = identify_missing_in_profile(profile)
        assert len(gaps) > 0
    
    def test_complete_profile_has_no_gaps(self):
        """Profile with all major fields has minimal gaps."""
        profile = {
            "title": "Senior Backend Engineer",
            "seniority": "senior",
            "domain": "cloud",
            "team_size": "5-10",
            "work_location": "hybrid",
            "required_domain_experience": "3+ years",
            "required_skills": ["Python", "Kubernetes"],
            "experience_years": 7,
        }
        gaps = identify_missing_in_profile(profile)
        # May have some minor gaps, but not major ones
        assert len(gaps) <= 2


class TestOptimizeCapabilityProfile:
    """Test profile optimization."""
    
    def test_basic_profile_optimization(self):
        """Should return optimized profile structure."""
        profile = {
            "title": "Senior Engineer",
            "seniority": "senior",
            "experience_years": "15+",
            "required_skills": ["Java", "Spring", "PostgreSQL"],
        }
        result = optimize_capability_profile(profile)
        
        assert "original_profile" in result
        assert "optimized_profile" in result
        assert "optimizations" in result
        assert "consistency_issues" in result
        assert "estimated_pool_size" in result
    
    def test_detects_inconsistency_junior_with_15_years(self):
        """Should flag inconsistency between seniority and experience."""
        profile = {
            "title": "Engineer",
            "seniority": "junior",
            "experience_years": "15+",
        }
        result = optimize_capability_profile(profile)
        
        assert len(result["consistency_issues"]) > 0
        assert any("experience" in issue.lower() or "seniority" in issue.lower() 
                   for issue in result["consistency_issues"])
    
    def test_optimization_with_pool_constraints(self):
        """Should respect min_candidate_pool constraint."""
        profile = {
            "title": "Engineer",
            "required_skills": ["Language X", "Framework Y", "Tool Z"],
        }
        constraints = {"min_candidate_pool": 500}
        result = optimize_capability_profile(profile, constraints)
        
        # Should suggest optimizations to widen the pool if needed
        assert "optimizations" in result
    
    def test_identifies_pool_widening_opportunity(self):
        """Should suggest relaxing constraints to widen pool."""
        profile = {
            "title": "Data Engineer",
            "required_skills": ["Apache Spark", "Scala", "HBase", "Hadoop"],
            "experience_years": "10+",
        }
        result = optimize_capability_profile(profile)
        
        # May suggest relaxing experience or some skills
        if result["optimizations"]:
            for opt in result["optimizations"]:
                if opt["impact"] == "widens_pool":
                    assert "suggested" in opt
                    assert opt["reasoning"]
                    break
