"""Phase 3 WS2: Tests for tenant-scoped candidate pools.

Tests:
(a) Two companies seed disjoint candidates; ranking in A context returns ONLY A members
(b) Company with no members gets global fallback
(c) Seeding writes membership rows and re-seeding does not duplicate them
"""

import uuid
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User, UserRole
from app.models.company import Company
from app.models.resume import Resume
from app.models.candidate_pool_member import CandidatePoolMember
from app.services.action_handlers import RankActionHandler
from app.schemas.companies import SeedCandidatesRequest, SeedCandidate


@pytest.mark.asyncio
async def test_rank_respects_tenant_scope(db_session: AsyncSession):
    """Test that ranking in company A returns only A members, not B members."""
    # Create two companies
    company_a = Company(name="Company A", domain="company-a.com", plan="pro")
    company_b = Company(name="Company B", domain="company-b.com", plan="pro")
    db_session.add(company_a)
    db_session.add(company_b)
    await db_session.flush()

    # Create recruiters for each company
    recruiter_a = User(
        email="recruiter-a@company-a.com",
        role=UserRole.recruiter,
        company_id=company_a.id,
        display_name="Recruiter A",
    )
    recruiter_b = User(
        email="recruiter-b@company-b.com",
        role=UserRole.recruiter,
        company_id=company_b.id,
        display_name="Recruiter B",
    )
    db_session.add(recruiter_a)
    db_session.add(recruiter_b)
    await db_session.flush()

    # Create candidates for company A (5 candidates)
    candidates_a = []
    for i in range(5):
        candidate = User(
            email=f"candidate-a-{i}@example.com",
            role=UserRole.candidate,
            company_id=company_a.id,
            display_name=f"Candidate A-{i}",
        )
        db_session.add(candidate)
        await db_session.flush()
        candidates_a.append(candidate)

    # Create candidates for company B (5 candidates)
    candidates_b = []
    for i in range(5):
        candidate = User(
            email=f"candidate-b-{i}@example.com",
            role=UserRole.candidate,
            company_id=company_b.id,
            display_name=f"Candidate B-{i}",
        )
        db_session.add(candidate)
        await db_session.flush()
        candidates_b.append(candidate)

    # Create resumes for all candidates with varying skill proficiency
    for idx, candidate in enumerate(candidates_a):
        resume = Resume(
            user_id=candidate.id,
            parsed_data={
                "skills": ["Python", "Data Analysis", "SQL"],
                "experience_years": 5 + idx,
            },
            supplementary={
                "extracted_text": f"""
                Professional Summary: Data Analyst at Company A
                Skills: Python, SQL, Data Analysis, Excel, Tableau
                Experience: {5 + idx} years in data roles
                Education: BS Computer Science
                """.strip(),
                "source": "dogfood_seed",
            },
        )
        db_session.add(resume)
        await db_session.flush()

    for idx, candidate in enumerate(candidates_b):
        resume = Resume(
            user_id=candidate.id,
            parsed_data={
                "skills": ["Java", "Spring Boot", "Kubernetes"],
                "experience_years": 3 + idx,
            },
            supplementary={
                "extracted_text": f"""
                Professional Summary: Backend Engineer at Company B
                Skills: Java, Spring Boot, Kubernetes, Docker, AWS
                Experience: {3 + idx} years in backend roles
                Education: BS Software Engineering
                """.strip(),
                "source": "dogfood_seed",
            },
        )
        db_session.add(resume)
        await db_session.flush()

    # Add pool members for both companies
    for candidate in candidates_a:
        pool_member = CandidatePoolMember(
            company_id=company_a.id,
            candidate_user_id=candidate.id,
            added_by=recruiter_a.id,
            source="dogfood_seed",
        )
        db_session.add(pool_member)

    for candidate in candidates_b:
        pool_member = CandidatePoolMember(
            company_id=company_b.id,
            candidate_user_id=candidate.id,
            added_by=recruiter_b.id,
            source="dogfood_seed",
        )
        db_session.add(pool_member)

    await db_session.commit()

    # Test: Rank from recruiter A's perspective
    capability_profile_a = {
        "title": "Senior Data Analyst",
        "seniority": "senior",
        "required_skills": ["Python", "SQL", "Data Analysis"],
        "experience_years": 5,
        "domain": "analytics",
    }

    scored_a, pool_mode_a = await RankActionHandler._rank_by_profile(
        db=db_session,
        user_id=recruiter_a.id,
        capability_profile=capability_profile_a,
        candidate_ids=None,
        criteria="overall",
    )

    # Verify: Results should include only Company A candidates
    assert pool_mode_a == "company_pool", "Should use company_pool mode"
    assert len(scored_a) == 5, "Should score exactly 5 candidates from Company A"

    scored_candidate_ids = {str(r["candidate_id"]) for r in scored_a}
    candidate_a_ids = {str(c.id) for c in candidates_a}
    assert scored_candidate_ids == candidate_a_ids, "Scored candidates should all be from Company A"

    # Ensure no Company B candidates are in results
    candidate_b_ids = {str(c.id) for c in candidates_b}
    assert not scored_candidate_ids.intersection(candidate_b_ids), "No Company B candidates should be ranked"

    # Test: Rank from recruiter B's perspective
    capability_profile_b = {
        "title": "Senior Backend Engineer",
        "seniority": "senior",
        "required_skills": ["Java", "Kubernetes", "Docker"],
        "experience_years": 3,
        "domain": "backend",
    }

    scored_b, pool_mode_b = await RankActionHandler._rank_by_profile(
        db=db_session,
        user_id=recruiter_b.id,
        capability_profile=capability_profile_b,
        candidate_ids=None,
        criteria="overall",
    )

    # Verify: Results should include only Company B candidates
    assert pool_mode_b == "company_pool", "Should use company_pool mode"
    assert len(scored_b) == 5, "Should score exactly 5 candidates from Company B"

    scored_candidate_ids_b = {str(r["candidate_id"]) for r in scored_b}
    assert scored_candidate_ids_b == candidate_b_ids, "Scored candidates should all be from Company B"
    assert not scored_candidate_ids_b.intersection(candidate_a_ids), "No Company A candidates should be ranked"


@pytest.mark.asyncio
async def test_rank_no_candidates_in_company(db_session: AsyncSession):
    """Test that ranking with empty pool falls back to global."""
    # Create a company with no pool members
    company_empty = Company(name="Empty Company", domain="empty.com", plan="pro")
    db_session.add(company_empty)
    await db_session.flush()

    recruiter_empty = User(
        email="recruiter-empty@empty.com",
        role=UserRole.recruiter,
        company_id=company_empty.id,
        display_name="Recruiter Empty",
    )
    db_session.add(recruiter_empty)
    await db_session.flush()

    # Create some global candidates (not in any pool)
    global_candidate = User(
        email="global-candidate@example.com",
        role=UserRole.candidate,
        company_id=company_empty.id,
        display_name="Global Candidate",
    )
    db_session.add(global_candidate)
    await db_session.flush()

    global_resume = Resume(
        user_id=global_candidate.id,
        parsed_data={"skills": ["Python"], "experience_years": 2},
        supplementary={
            "extracted_text": "Python developer with 2 years experience",
            "source": "dogfood_seed",
        },
    )
    db_session.add(global_resume)
    await db_session.commit()

    # Rank from empty company's recruiter
    capability_profile = {
        "title": "Python Developer",
        "required_skills": ["Python"],
        "experience_years": 1,
    }

    scored, pool_mode = await RankActionHandler._rank_by_profile(
        db=db_session,
        user_id=recruiter_empty.id,
        capability_profile=capability_profile,
        candidate_ids=None,
        criteria="overall",
    )

    # Verify: Fall back to global pool mode
    assert pool_mode == "global_fallback", "Should fall back to global pool when no members"
    # With empty pool members, we expect at least the global candidate to be ranked
    assert len(scored) > 0, "Should return results from global fallback"


@pytest.mark.asyncio
async def test_seed_writes_membership_rows_idempotent(db_session: AsyncSession):
    """Test that seeding writes membership rows and re-seeding does not duplicate."""
    from app.api.v1.companies import seed_candidates

    # Create company and recruiter
    company = Company(name="Seed Test Company", domain="seedtest.com", plan="pro")
    db_session.add(company)
    await db_session.flush()

    recruiter = User(
        email="recruiter@seedtest.com",
        role=UserRole.recruiter,
        company_id=company.id,
        display_name="Test Recruiter",
    )
    db_session.add(recruiter)
    await db_session.commit()

    # First seed: 3 candidates
    request_1 = SeedCandidatesRequest(
        candidates=[
            SeedCandidate(
                name="Candidate 1",
                email="cand1@seed.com",
                resume_text="Python developer",
                parsed_data={"skills": ["Python"]},
            ),
            SeedCandidate(
                name="Candidate 2",
                email="cand2@seed.com",
                resume_text="Java developer",
                parsed_data={"skills": ["Java"]},
            ),
            SeedCandidate(
                name="Candidate 3",
                email="cand3@seed.com",
                resume_text="Go developer",
                parsed_data={"skills": ["Go"]},
            ),
        ]
    )

    response_1 = await seed_candidates(request_1, recruiter, db_session)
    assert len(response_1.created) == 3, "Should create 3 candidates"
    assert len(response_1.skipped) == 0, "Should skip no candidates"

    # Verify membership rows exist
    pool_members_1 = (
        await db_session.scalars(
            select(CandidatePoolMember).where(
                CandidatePoolMember.company_id == company.id
            )
        )
    ).all()
    assert len(pool_members_1) == 3, "Should have 3 pool members after first seed"

    for member in pool_members_1:
        assert member.source == "dogfood_seed", "Source should be dogfood_seed"
        assert member.added_by == recruiter.id, "Added by should be recruiter"

    # Second seed: Try to seed same candidates + 1 new
    request_2 = SeedCandidatesRequest(
        candidates=[
            SeedCandidate(
                name="Candidate 1",
                email="cand1@seed.com",
                resume_text="Python developer",
                parsed_data={"skills": ["Python"]},
            ),
            SeedCandidate(
                name="Candidate 2",
                email="cand2@seed.com",
                resume_text="Java developer",
                parsed_data={"skills": ["Java"]},
            ),
            SeedCandidate(
                name="Candidate 4",
                email="cand4@seed.com",
                resume_text="Rust developer",
                parsed_data={"skills": ["Rust"]},
            ),
        ]
    )

    response_2 = await seed_candidates(request_2, recruiter, db_session)
    assert len(response_2.created) == 1, "Should create only 1 new candidate"
    assert len(response_2.skipped) == 2, "Should skip 2 existing candidates"

    # Verify no duplicate pool members
    pool_members_2 = (
        await db_session.scalars(
            select(CandidatePoolMember).where(
                CandidatePoolMember.company_id == company.id
            )
        )
    ).all()
    assert len(pool_members_2) == 4, "Should have 4 pool members (3 + 1 new, no duplicates)"

    # Verify uniqueness constraint works
    unique_pairs = {
        (m.company_id, m.candidate_user_id) for m in pool_members_2
    }
    assert len(unique_pairs) == 4, "All (company_id, candidate_user_id) pairs should be unique"


@pytest.mark.asyncio
async def test_seed_existing_user_links_into_second_company(db_session: AsyncSession):
    """A candidate seeded by company A must join company B's pool when B
    seeds the same email - users are global, membership is per-company."""
    from app.api.v1.companies import seed_candidates
    company_a = Company(name="Link A", domain="linka.com", plan="pro")
    company_b = Company(name="Link B", domain="linkb.com", plan="pro")
    db_session.add_all([company_a, company_b])
    await db_session.flush()
    rec_a = User(email="rec@linka.com", role=UserRole.recruiter,
                 company_id=company_a.id, display_name="Rec A")
    rec_b = User(email="rec@linkb.com", role=UserRole.recruiter,
                 company_id=company_b.id, display_name="Rec B")
    db_session.add_all([rec_a, rec_b])
    await db_session.commit()

    req = SeedCandidatesRequest(candidates=[SeedCandidate(
        name="Shared Cand", email="shared@seed.com",
        resume_text="Python developer", parsed_data={"skills": ["Python"]},
    )])
    resp_a = await seed_candidates(req, rec_a, db_session)
    assert len(resp_a.created) == 1

    resp_b = await seed_candidates(req, rec_b, db_session)
    assert len(resp_b.created) == 0
    assert len(resp_b.skipped) == 1

    members_b = (await db_session.scalars(
        select(CandidatePoolMember).where(
            CandidatePoolMember.company_id == company_b.id)
    )).all()
    assert len(members_b) == 1, "existing user must be linked into company B pool"
    assert members_b[0].resume_id is not None
