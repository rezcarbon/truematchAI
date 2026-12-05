"""Integration tests for E-4 rescue scan handler.

Tests:
1. With golden panel + senior profile: Chris Anderson IS rescued (winner 0.80 >= 0.75), Alexandra Park NOT rescued (0.30 < 0.75)
2. Three winners (Rezan, Sofia, Marcus) NOT in rescue list (made top 5 shortlist)
3. No mutations: Decision count unchanged after scan
4. Authority: rescue_scan resolves to A1 (DRAFT) tier, executes without external approval
"""
import uuid

import pytest
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.authority import classify_action_type, ActionTier
from app.models.decision import Decision
from app.models.resume import Resume
from app.models.user import User
from app.services.action_handlers import RescueScanActionHandler, RescueScanActionParams


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Test: Authority Tier Classification
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class TestRescueScanAuthority:
    """Verify rescue_scan is registered at A1 tier (DRAFT)."""

    def test_rescue_scan_tier_is_draft(self):
        """rescue_scan should be classified as A1 (DRAFT)."""
        tier = classify_action_type("rescue_scan")
        assert tier is ActionTier.DRAFT

    def test_rescue_scan_case_insensitive(self):
        """rescue_scan classification should be case-insensitive."""
        assert classify_action_type("RESCUE_SCAN") is ActionTier.DRAFT
        assert classify_action_type(" rescue_scan ") is ActionTier.DRAFT


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Fixtures
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


@pytest.fixture
def senior_swe_profile() -> dict:
    """Senior Software Engineer profile: keyword/title gate that buries Chris Anderson."""
    return {
        "title": "Senior Software Engineer",
        "seniority": "senior",
        "required_capabilities": ["5+ years SWE", "system design"],
        "nice_to_have_capabilities": ["team leadership"],
        "disqualifiers": [],
    }


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Tests: Rescue Pool Identification
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


@pytest.mark.asyncio
class TestRescueScanResults:
    """Test rescue scan identifies correct candidates."""

    @pytest.mark.asyncio
    async def test_chris_anderson_rescued(
        self,
        db_session: AsyncSession,
        golden_panel: dict,
        senior_swe_profile: dict,
    ):
        """Chris Anderson RESCUED under Senior SWE profile where keyword/title gate buries him.

        Setup: Probe assert that Chris ranks below shortlist under Senior SWE profile.
        Then: Verify rescue finds him with strong winner score (>= 0.75) and specific filter failure.
        """
        recruiter = User(
            id=uuid.uuid4(),
            email="recruiter@test.com",
            role="recruiter",
            company_id=None,
        )
        db_session.add(recruiter)
        await db_session.flush()

        # Probe 1: Rank Chris under Senior SWE profile to verify he's below shortlist cut
        from app.services.action_handlers import RankActionHandler
        chris_user_id = str(golden_panel["Chris Anderson"]["user_id"])
        rankings, pool_mode = await RankActionHandler._rank_by_profile(
            db=db_session,
            user_id=None,
            capability_profile=senior_swe_profile,
            candidate_ids=[str(golden_panel[name]["user_id"]) for name in golden_panel.keys()],
            criteria="senior_swe",
        )
        rankings = sorted(rankings, key=lambda r: r["score"], reverse=True)

        # Find Chris's rank under this profile
        chris_rank = None
        for i, rank in enumerate(rankings):
            if str(rank["candidate_id"]) == chris_user_id:
                chris_rank = i + 1
                chris_standard_score = rank["score"]
                break

        assert chris_rank is not None, "Chris Anderson should be in ranking results"
        assert chris_rank > 3, f"Chris should be BELOW the top-3 shortlist (rank {chris_rank}) under Senior SWE profile"

        # Probe 2: Run rescue scan and verify Chris is rescued with specific filter failure
        # Shortlist cut = 3: an agency top-3 shortlist. Chris ranks 4th under
        # this profile, so he sits in the pile the scan re-screens.
        result = await RescueScanActionHandler._run_rescue_scan_static(
            db_session,
            recruiter.id,
            senior_swe_profile,
            shortlist_size=3,
            threshold=0.75,
        )

        # Find Chris Anderson in rescued list
        chris_resume_id = str(golden_panel.get("Chris Anderson", {}).get("resume_id", ""))
        chris_rescued = next(
            (r for r in result.get("rescued", [])
             if chris_resume_id and str(r.get("candidate_id")) == chris_resume_id),
            None
        )

        assert chris_rescued is not None, "Chris Anderson should be in rescue pool under Senior SWE profile"
        assert chris_rescued["winner_overall"] >= 0.75, f"Chris rescue winner score {chris_rescued['winner_overall']} should be >= 0.75"

        # Verify specific filter failures are cited (the gate that buried him)
        filter_failures = chris_rescued.get("filter_failures", [])
        assert len(filter_failures) > 0, "Should have specific filter failures for Chris"

        # At least one failure must be SPECIFIC: it names the gate criterion
        # that failed him and cites the numeric score it produced (no filler).
        import re as _re
        gate_failures = [f for f in filter_failures
            if f.get("criterion") and _re.search(r"\d", f.get("reason", ""))]
        assert len(gate_failures) > 0, f"Should cite specific gate failures, got: {filter_failures}"

    @pytest.mark.asyncio
    async def test_alexandra_park_not_rescued(
        self,
        db_session: AsyncSession,
        golden_panel: dict,
        senior_swe_profile: dict,
    ):
        """Alexandra Park (winner 0.30 < 0.75) SHOULD NOT be rescued."""
        recruiter = User(
            id=uuid.uuid4(),
            email="recruiter@test.com",
            role="recruiter",
            company_id=None,
        )
        db_session.add(recruiter)
        await db_session.flush()

        result = await RescueScanActionHandler._run_rescue_scan_static(
            db_session,
            recruiter.id,
            senior_swe_profile,
            shortlist_size=5,
            threshold=0.75,
        )

        # Find Alexandra Park in rescued list
        alex_resume_id = str(golden_panel.get("Alexandra Park", {}).get("resume_id", ""))
        alex_rescued = next(
            (r for r in result.get("rescued", [])
             if alex_resume_id and str(r.get("candidate_id")) == alex_resume_id),
            None
        )

        assert alex_rescued is None, "Alexandra Park should NOT be in rescue pool (winner score too low)"

    @pytest.mark.asyncio
    async def test_top_winners_not_in_rescue(
        self,
        db_session: AsyncSession,
        golden_panel: dict,
        senior_swe_profile: dict,
    ):
        """Top 3 winners (Rezan, Sofia, Marcus) should NOT be in rescue (made shortlist)."""
        recruiter = User(
            id=uuid.uuid4(),
            email="recruiter@test.com",
            role="recruiter",
            company_id=None,
        )
        db_session.add(recruiter)
        await db_session.flush()

        result = await RescueScanActionHandler._run_rescue_scan_static(
            db_session,
            recruiter.id,
            senior_swe_profile,
            shortlist_size=5,
            threshold=0.75,
        )

        rescued_candidate_ids = {r.get("candidate_id") for r in result.get("rescued", [])}

        # Top winners should not be in rescue
        for name in ["Rezan Khan", "Sofia Mendez", "Marcus Chen"]:
            top_winner = golden_panel.get(name)
            if top_winner:
                assert str(top_winner["resume_id"]) not in rescued_candidate_ids, f"{name} should NOT be in rescue (made top shortlist)"

    @pytest.mark.asyncio
    async def test_rescue_output_format(
        self,
        db_session: AsyncSession,
        golden_panel: dict,
        senior_swe_profile: dict,
    ):
        """Verify rescue scan output has required fields."""
        recruiter = User(
            id=uuid.uuid4(),
            email="recruiter@test.com",
            role="recruiter",
            company_id=None,
        )
        db_session.add(recruiter)
        await db_session.flush()

        result = await RescueScanActionHandler._run_rescue_scan_static(
            db_session,
            recruiter.id,
            senior_swe_profile,
            shortlist_size=5,
            threshold=0.75,
        )

        # Check output format
        assert "scanned" in result
        assert "shortlist_size" in result
        assert "threshold" in result
        assert "rescued" in result

        assert isinstance(result["scanned"], int)
        assert result["shortlist_size"] == 5
        assert result["threshold"] == 0.75
        assert isinstance(result["rescued"], list)

        # Check rescued entry format
        for entry in result["rescued"]:
            assert "candidate_id" in entry
            assert "winner_overall" in entry
            assert "winner_family_scores" in entry
            assert "top_evidence_claims" in entry
            assert "filter_failures" in entry

            # Verify scores are floats in [0, 1]
            assert 0 <= entry["winner_overall"] <= 1
            for score in entry["winner_family_scores"].values():
                assert 0 <= score <= 1

            # Verify filter failures have reason
            for failure in entry["filter_failures"]:
                assert "criterion" in failure
                assert "reason" in failure
                assert len(failure["reason"]) > 0  # Non-empty reason


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Tests: No Mutations Guarantee
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


@pytest.mark.asyncio
class TestRescueScanNoMutations:
    """Verify rescue scan does NOT mutate database state."""

    @pytest.mark.asyncio
    async def test_no_decision_records_created(
        self,
        db_session: AsyncSession,
        golden_panel: dict,
        senior_swe_profile: dict,
    ):
        """Rescue scan should NOT create Decision records."""
        recruiter = User(
            id=uuid.uuid4(),
            email="recruiter@test.com",
            role="recruiter",
            company_id=None,
        )
        db_session.add(recruiter)
        await db_session.commit()

        # Count decisions before
        decisions_before = await db_session.scalar(select(func.count(Decision.id)))

        # Run rescue scan
        await RescueScanActionHandler._run_rescue_scan_static(
            db_session,
            recruiter.id,
            senior_swe_profile,
            shortlist_size=5,
            threshold=0.75,
        )
        await db_session.commit()

        # Count decisions after
        decisions_after = await db_session.scalar(select(func.count(Decision.id)))

        assert decisions_before == decisions_after, "Rescue scan should not create Decision records"

    @pytest.mark.asyncio
    async def test_no_resume_modifications(
        self,
        db_session: AsyncSession,
        golden_panel: dict,
        senior_swe_profile: dict,
    ):
        """Rescue scan should NOT modify resume records."""
        recruiter = User(
            id=uuid.uuid4(),
            email="recruiter@test.com",
            role="recruiter",
            company_id=None,
        )
        db_session.add(recruiter)
        await db_session.commit()

        # Capture original resume data
        resumes_before = {}
        for name, candidate in golden_panel.items():
            resume = await db_session.get(Resume, candidate["resume_id"])
            if resume:
                resumes_before[name] = {
                    "parsed_data": resume.parsed_data,
                    "raw_narrative": resume.raw_narrative,
                    "supplementary": resume.supplementary,
                }

        # Run rescue scan
        await RescueScanActionHandler._run_rescue_scan_static(
            db_session,
            recruiter.id,
            senior_swe_profile,
            shortlist_size=5,
            threshold=0.75,
        )
        await db_session.commit()

        # Verify resume data unchanged
        for name, candidate in golden_panel.items():
            resume = await db_session.get(Resume, candidate["resume_id"])
            if resume and name in resumes_before:
                assert resume.parsed_data == resumes_before[name]["parsed_data"]
                assert resume.raw_narrative == resumes_before[name]["raw_narrative"]


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Helper
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


# Extend RescueScanActionHandler with static method for easier testing
_original_rescue_scan = None

async def _run_rescue_scan_static(
    db_session: AsyncSession,
    user_id: uuid.UUID,
    capability_profile: dict,
    shortlist_size: int = 5,
    threshold: float = 0.75,
) -> dict:
    """Static wrapper for rescue_scan logic (for testing)."""
    from app.services.action_handlers import RankActionHandler
    return await RankActionHandler.rescue_scan(
        db=db_session,
        user_id=user_id,
        capability_profile=capability_profile,
        pool_selector=None,
        shortlist_size=shortlist_size,
        threshold=threshold,
    )

RescueScanActionHandler._run_rescue_scan_static = staticmethod(_run_rescue_scan_static)
