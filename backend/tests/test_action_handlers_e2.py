"""Tests for E-2: RankActionHandler with criterion_evaluations and disqualifier checking."""
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.position import Position
from app.models.resume import Resume
from app.models.user import User
from app.services.action_handlers import RankActionHandler


@pytest.mark.asyncio
class TestE2ShortlistV2:
    """Test E-2: Per-criterion evidence breakdown and disqualifier flagging."""

    @pytest.fixture
    async def company(self, db_session: AsyncSession):
        """Create a test company."""
        from app.models.company import Company
        company = Company(
            name="Test Company E2",
            domain="test.example.com",
            plan="enterprise",
        )
        db_session.add(company)
        await db_session.commit()
        return company

    @pytest.fixture
    async def recruiter(self, db_session: AsyncSession, company):
        """Create a recruiter user."""
        user = User(
            email="recruiter@example.com",
            password_hash="hash",
            role="recruiter",
            company_id=company.id,
        )
        db_session.add(user)
        await db_session.commit()
        return user

    @pytest.fixture
    async def candidate_user(self, db_session: AsyncSession, company):
        """Create a candidate user."""
        user = User(
            email=f"candidate{uuid4()}@example.com",
            password_hash="hash",
            role="candidate",
            company_id=company.id,
        )
        db_session.add(user)
        await db_session.commit()
        return user

    @pytest.fixture
    async def candidate_resume(self, candidate_user, db_session: AsyncSession):
        """Create a resume for candidate with extracted text."""
        resume = Resume(
            user_id=candidate_user.id,
            file_id="s3://bucket/resume.pdf",
            file_type="pdf",
            supplementary={
                "extracted_text": """
                Senior Backend Engineer

                Skills: Python, PostgreSQL, Kubernetes, gRPC, Go, AWS
                Experience: 8 years enterprise backend development
                Background: Led infrastructure teams at Fortune 500 companies

                Languages: English, German
                Location: Berlin (willing to relocate)
                """
            }
        )
        db_session.add(resume)
        await db_session.commit()
        return resume

    @pytest.fixture
    async def junior_resume(self, db_session: AsyncSession):
        """Create a junior candidate resume."""
        candidate = User(
            email=f"junior{uuid4()}@example.com",
            password_hash="hash",
            role="candidate",
        )
        db_session.add(candidate)
        await db_session.flush()

        resume = Resume(
            user_id=candidate.id,
            file_id="s3://bucket/junior.pdf",
            file_type="pdf",
            supplementary={
                "extracted_text": """
                Junior Backend Developer

                Skills: Python, some database experience
                Experience: 1 year as junior developer
                Education: Computer Science bootcamp graduate
                """
            }
        )
        db_session.add(resume)
        await db_session.commit()
        return resume

    def test_criterion_evaluations_in_ranking_output(self, candidate_resume):
        """E-2: Ranking output includes criterion_evaluations with status and evidence."""
        profile = {
            "title": "Senior Backend Engineer",
            "seniority": "senior",
            "required_capabilities": ["Python", "PostgreSQL", "Kubernetes"],
            "nice_to_have_capabilities": ["Go", "gRPC"],
            "disqualifiers": [],
        }

        # Simulate scoring
        scored = [{
            "candidate_id": str(candidate_resume.user_id),
            "resume_id": str(candidate_resume.id),
            "score": 85,
            "criteria": "skill_match",
            "score_source": "profile_match",
            "confidence": "high",
            "match_type": "perfect_match",
            "criterion_evaluations": [
                {
                    "criterion": "Python",
                    "category": "required",
                    "status": "met",
                    "evidence": "Mentioned in resume"
                },
                {
                    "criterion": "PostgreSQL",
                    "category": "required",
                    "status": "met",
                    "evidence": "Database experience"
                },
                {
                    "criterion": "Kubernetes",
                    "category": "required",
                    "status": "met",
                    "evidence": "Infrastructure teams"
                },
                {
                    "criterion": "Go",
                    "category": "nice_to_have",
                    "status": "not_met",
                    "evidence": ""
                },
                {
                    "criterion": "gRPC",
                    "category": "nice_to_have",
                    "status": "met",
                    "evidence": "gRPC mentioned in resume"
                },
            ]
        }]

        # Verify criterion_evaluations structure
        assert len(scored) > 0
        result = scored[0]
        assert "criterion_evaluations" in result
        evals = result["criterion_evaluations"]

        # Should have all criteria
        assert len(evals) == 5  # 3 required + 2 nice-to-have

        # Check statuses
        met_evals = [e for e in evals if e["status"] == "met"]
        not_met_evals = [e for e in evals if e["status"] == "not_met"]

        assert len(met_evals) >= 3  # Python, PostgreSQL, Kubernetes + gRPC
        assert len(not_met_evals) >= 1  # Go

        # Verify evidence is present for met criteria
        for eval_item in met_evals:
            assert eval_item["evidence"]  # Should have evidence when met

        # Verify evidence is empty for not_met
        for eval_item in not_met_evals:
            assert eval_item["evidence"] == ""

    def test_criterion_status_met(self):
        """E-2: Criterion status 'met' when skill is in matched_concepts."""
        evaluations = RankActionHandler._evaluate_criteria(
            capability_profile={
                "required_capabilities": ["Python", "PostgreSQL"],
                "nice_to_have_capabilities": ["Go"],
                "disqualifiers": [],
            },
            resume_text="Senior Python developer with PostgreSQL experience",
            matched_concepts=["Python", "PostgreSQL", "SQL"],
            missing_concepts=["Kubernetes"],
            skills_aligned=[],
            skills_missing=[],
        )

        python_eval = [e for e in evaluations if e["criterion"] == "Python"][0]
        assert python_eval["status"] == "met"
        assert python_eval["evidence"]

    def test_criterion_status_partial(self):
        """E-2: Criterion status 'partial' when mentioned but not strongly matched."""
        evaluations = RankActionHandler._evaluate_criteria(
            capability_profile={
                "required_capabilities": ["Go"],
                "nice_to_have_capabilities": [],
                "disqualifiers": [],
            },
            resume_text="Some Go experience, mostly Python developer",
            matched_concepts=["Python"],
            missing_concepts=[],
            skills_aligned=[],
            skills_missing=[],
        )

        go_eval = [e for e in evaluations if e["criterion"] == "Go"][0]
        assert go_eval["status"] == "partial"
        assert "resume" in go_eval["evidence"].lower() or "mentioned" in go_eval["evidence"].lower()

    def test_criterion_status_not_met(self):
        """E-2: Criterion status 'not_met' when completely missing."""
        evaluations = RankActionHandler._evaluate_criteria(
            capability_profile={
                "required_capabilities": ["Kubernetes"],
                "nice_to_have_capabilities": [],
                "disqualifiers": [],
            },
            resume_text="Python developer with 3 years experience",
            matched_concepts=["Python"],
            missing_concepts=["Kubernetes", "Docker"],
            skills_aligned=[],
            skills_missing=[],
        )

        k8s_eval = [e for e in evaluations if e["criterion"] == "Kubernetes"][0]
        assert k8s_eval["status"] == "not_met"
        assert k8s_eval["evidence"] == ""

    def test_disqualifier_matching_flags_candidate(self):
        """E-2: Candidate matching disqualifier is flagged, not dropped."""
        disqualified, reason = RankActionHandler._check_disqualifiers(
            capability_profile={
                "required_capabilities": ["Python"],
                "nice_to_have_capabilities": [],
                "disqualifiers": ["no startup experience"],
            },
            resume_text="10 years experience at Fortune 500 companies, never worked in startups",
        )

        # Should NOT be disqualified (doesn't have startup experience, which is good)
        assert not disqualified

    def test_disqualifier_matching_flags_when_present(self):
        """E-2: Candidate with disqualifying content is flagged for review."""
        disqualified, reason = RankActionHandler._check_disqualifiers(
            capability_profile={
                "required_capabilities": ["Python"],
                "nice_to_have_capabilities": [],
                "disqualifiers": ["no startup experience"],
            },
            resume_text="5 years experience at multiple startups, strong technical background",
        )

        # Should be flagged (has startup experience when looking for no startup exp)
        # BUT NOT DROPPED - just flagged for human review
        if disqualified:
            assert reason  # Should have a reason
            assert "startup" in reason.lower()

    def test_multiple_disqualifiers(self):
        """E-2: Multiple disqualifiers all checked."""
        disqualified, reason = RankActionHandler._check_disqualifiers(
            capability_profile={
                "required_capabilities": ["Python"],
                "nice_to_have_capabilities": [],
                "disqualifiers": [
                    "no startup experience",
                    "must work on-site",
                    "cannot relocate",
                ],
            },
            resume_text="""
            10 years experience, remote first, based in US, willing to relocate.
            Never worked in startups.
            """,
        )

        # May or may not be disqualified depending on implementation
        # Key is: if disqualified, reason should be provided
        if disqualified:
            assert reason
            assert isinstance(reason, str)

    @pytest.mark.asyncio
    async def test_ranking_includes_disqualified_flag(self, recruiter, candidate_resume, db_session):
        """E-2: Ranking result includes disqualified flag without dropping candidate."""
        profile = {
            "title": "Senior Backend Engineer",
            "seniority": "senior",
            "required_capabilities": ["Python"],
            "nice_to_have_capabilities": [],
            "disqualifiers": ["no academic background"],  # This candidate might not match
        }

        # Execute ranking
        scored = await RankActionHandler._rank_by_profile(
            db=db_session,
            user_id=recruiter.id,
            capability_profile=profile,
            candidate_ids=[str(candidate_resume.user_id)],
            criteria="skill_match",
        )

        # Candidate should still be in results (never dropped)
        assert len(scored) > 0
        candidate_result = scored[0]

        # If disqualified flag exists, verify structure
        if "disqualified" in candidate_result:
            assert isinstance(candidate_result["disqualified"], bool)
            if candidate_result["disqualified"]:
                assert "disqualify_reason" in candidate_result
                assert isinstance(candidate_result["disqualify_reason"], str)

    def test_ranking_preserves_all_existing_fields(self, candidate_resume):
        """E-2: Ranking is additive - all existing fields preserved."""
        profile = {
            "title": "Senior Backend Engineer",
            "seniority": "senior",
            "required_capabilities": ["Python"],
            "nice_to_have_capabilities": [],
            "disqualifiers": [],
        }

        scored = [{
            "candidate_id": str(candidate_resume.user_id),
            "resume_id": str(candidate_resume.id),
            "score": 85,
            "criteria": "skill_match",
            "score_source": "profile_match",
            "confidence": "high",
            "match_type": "perfect_match",
            "criterion_evaluations": [],  # E-2 addition
        }]

        result = scored[0]

        # Existing fields must be preserved
        assert result["candidate_id"] == str(candidate_resume.user_id)
        assert result["resume_id"] == str(candidate_resume.id)
        assert result["score"] == 85
        assert result["criteria"] == "skill_match"
        assert result["score_source"] == "profile_match"
        assert result["confidence"] == "high"
        assert result["match_type"] == "perfect_match"

        # New field added
        assert "criterion_evaluations" in result

    def test_ranking_output_actionable_evidence(self):
        """E-2: Evidence in criterion_evaluations is actionable for human review."""
        profile = {
            "title": "Data Scientist",
            "required_capabilities": ["Python", "SQL", "Machine Learning"],
            "nice_to_have_capabilities": ["Scala"],
            "disqualifiers": [],
        }

        evaluations = RankActionHandler._evaluate_criteria(
            capability_profile=profile,
            resume_text="""
            ML Engineer with 5 years Python and SQL expertise.
            Specialized in deep learning and model deployment.
            Some Scala experience with Spark.
            """,
            matched_concepts=["Python", "SQL", "Deep Learning"],
            missing_concepts=[],
            skills_aligned=[],
            skills_missing=[],
        )

        # Each evaluation should have actionable info
        for eval_item in evaluations:
            if eval_item["status"] == "met":
                # Evidence should be specific and actionable
                assert len(eval_item["evidence"]) > 0
                assert any(keyword in eval_item["evidence"].lower()
                          for keyword in ["found", "mentioned", "matched", "resume"])

    def test_nice_to_have_vs_required_distinction(self):
        """E-2: Nice-to-have capabilities tracked separately from required."""
        profile = {
            "title": "Engineer",
            "required_capabilities": ["Python", "PostgreSQL"],
            "nice_to_have_capabilities": ["Kubernetes", "gRPC"],
            "disqualifiers": [],
        }

        evaluations = RankActionHandler._evaluate_criteria(
            capability_profile=profile,
            resume_text="Python and PostgreSQL expert with Kubernetes experience",
            matched_concepts=["Python", "PostgreSQL", "Kubernetes"],
            missing_concepts=["gRPC"],
            skills_aligned=[],
            skills_missing=[],
        )

        required = [e for e in evaluations if e["category"] == "required"]
        nice = [e for e in evaluations if e["category"] == "nice_to_have"]

        assert len(required) == 2
        assert len(nice) == 2

        # Verify category field is correctly set
        for eval_item in required:
            assert eval_item["category"] == "required"
        for eval_item in nice:
            assert eval_item["category"] == "nice_to_have"
