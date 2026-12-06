# Phase 2 — Winner Detection & Rescue Design

> **Date:** 2026-12-05  
> **Tier:** T1 (Design only — documentation, codebase maps, schema extensions; no implementations)  
> **Scope:** E-3 (winner signal extraction, claim verification tiers) + E-4 (rescue scanning agent)

---

## Executive Summary

**Phase 2** extends the Phase 1 conversational front door (role intake → JD interrogation → candidate ranking) with **winner detection** (E-3) and **rescue scanning** (E-4). It answers two questions:

1. **E-3: Which candidates are winners?** Extract and verify claims in candidate profiles using three tiers (asserted / corroborated / verified), compute five winner signal families (delivered outcomes, trajectory, ownership under adversity, learning velocity, consistency), and flag contradictions without pedigree scoring.
2. **E-4: Who did we miss?** An A1 agent scans rejected candidates to identify those whose "failure" was a filter bug, not lack of fit — capturing roles where non-standard titles or unbranded employers got dropped by keyword gates.

**Key Design Constraint:** Winner detection **must never** reward employer/school brand, job title prestige, or credential pedigree. Only **quantified outcomes, demonstrated growth trajectories, and coherence** matter.

---

## 1. CANDIDATE INVENTORY

### How Candidates Exist in This System

**Models:**
- **User** (`backend/app/models/user.py:23–46`) — Base entity. `role: UserRole = candidate | recruiter | admin`. `company_id` nullable (null for candidates, set for recruiters).
- **Resume** (`backend/app/models/resume.py:23–46`) — Candidate's CV. Fields:
  - `parsed_data: dict | None` — Encrypted structured extraction (skills, experience, education)
  - `raw_narrative: str | None` — Encrypted full CV text
  - `supplementary: dict | None` — Encrypted metadata: `{"extracted_text": "...", "english_text": "...", ...}`

**Candidate Record Creation Routes (Without Direct DB Writes):**

1. **Candidate Self-Signup** (REST API):
   - Endpoint: `POST /api/v1/auth/register` (implicit from User model; not explicitly shown but inferred from UserRole enum)
   - Creates User with `role=candidate`, `company_id=null`
   - No Resume yet; Resume is uploaded separately

2. **Resume Upload & Parse** (REST API → Celery Task):
   - Endpoint: `POST /api/v1/resumes/upload` (inferred; upload action stores file_id)
   - Action handler: `UploadActionHandler.handle()` (`backend/app/services/action_handlers.py:281–360`)
   - Creates Resume record with `file_id`, triggers Celery task `parse_resume`
   - Task populates `parsed_data`, `raw_narrative`, `supplementary["extracted_text"]`

3. **Recruiter-Side: Bulk Candidate Seed** (New Endpoint for E-3 Dogfood):
   - **Requirement:** Seed ~8 synthetic candidates for dogfood tenant without direct DB writes
   - **Proposed Endpoint:** `POST /api/v1/companies/{company_id}/seed-candidates`
   - **Auth:** Recruiter of that company only
   - **Payload:**
     ```json
     {
       "candidates": [
         {
           "name": "string",
           "email": "string",
           "resume_text": "string (full CV text)",
           "source": "dogfood_seed" | "manual_upload"
         }
       ]
     }
     ```
   - **Flow:**
     1. For each candidate, check if User with that email exists; create if not
     2. Create Resume with `supplementary["extracted_text"] = resume_text`
     3. Queue light parsing (no LLM; deterministic extraction)
     4. Return created candidate IDs

**What Text/Evidence a Candidate Carries:**

| Field | Type | Example | Used By |
|-------|------|---------|---------|
| `resume.supplementary["extracted_text"]` | str | Full CV (5–20 KB) | Semantic matching, E-3 extraction |
| `resume.parsed_data["work_experience"]` | dict list | `[{title, company, duration, ...}]` | E-3 trajectory, E-4 title matching |
| `resume.parsed_data["skills"]` | str list | `["Python", "AWS", "React"]` | Criterion evaluation |
| `resume.parsed_data["education"]` | dict list | `[{school, degree, field, ...}]` | E-3 pedigree detection (not scored) |
| `resume.parsed_data["achievements"]` | str list | Extracted bullet points | E-3 outcome signals |

### How Rank Handler Obtains the Pool

**Current (Phase 1):**
- Path: `RankActionHandler._rank_by_profile()` (`backend/app/services/action_handlers.py:672–813`)
- Logic (lines 709–719): If no `candidate_ids` provided, fetch "tenant's candidate pool" as:
  ```python
  resumes_to_score = (
      await db.scalars(
          select(Resume)
          .order_by(Resume.created_at.desc())
          .limit(100)
      )
  ).all()
  ```
- **Issue:** This is **global** (all resumes in DB), not tenant-scoped. Needs `company_id` join.

**E-3 Fix Required:**
- Path: Modify `_rank_by_profile()` to accept optional `pool_selector: dict`
- Implementation (pseudo):
  ```python
  if pool_selector.get("type") == "tenant_pool" and user.company_id:
      resumes_to_score = (
          await db.scalars(
              select(Resume)
              .join(User, Resume.user_id == User.id)
              .where(User.company_id == user.company_id)  # ← TENANT SCOPED
              .order_by(Resume.created_at.desc())
              .limit(100)
          )
      ).all()
  ```

---

## 2. RANK PATH END-TO-END (Phase 1 Today, E-3 Insertion Points)

### Current Ranking Flow (Phase 1)

```
RankActionHandler.handle()
  ↓
Input: capability_profile dict
  ├─ seniority, title, required_capabilities, nice_to_have_capabilities, disqualifiers
  │
  ├─ _rank_by_profile(capability_profile, candidate_ids=[...])
  │  ├─ _profile_to_jd_text(profile) → pseudo-JD string
  │  ├─ For each Resume:
  │  │  ├─ semantic_match.semantic_score(resume_text, jd_text) → (score, matched_concepts, missing_concepts)
  │  │  ├─ EnhancedMatcher.match_with_components(candidate_profile, jd_text) → MatchResult
  │  │  ├─ _evaluate_criteria() → list[criterion_evaluation]  ← E-2 (already implemented)
  │  │  │  ├─ For each required_capability: status = met|partial|not_met, evidence = text match
  │  │  │  └─ For each nice_to_have: same
  │  │  │
  │  │  └─ _check_disqualifiers() → (disqualified, reason) ← E-2 (flags, doesn't drop)
  │  │
  │  └─ Sort by overall_score DESC, return top 10
  │
  ├─ Output: rankings list
  │  ├─ candidate_id, resume_id, score (0-100)
  │  ├─ criterion_evaluations: [{criterion, category, status, evidence}]
  │  └─ disqualified?: bool, disqualify_reason?: str
  │
  └─ Store in action result, no persistence to DB
```

**Files:**
- `backend/app/services/action_handlers.py:500–813` — RankActionHandler
- `backend/app/engines/semantic_match.py` — scoring (called at line 740, 657)
- `backend/app/engines/matching/matcher.py` — EnhancedMatcher (called at line 752)

### E-3: Winner Signal Extraction & Verification Tiers

**New Insertion Points:**

1. **Claim Extraction** (new service: `app/engines/winner_extraction.py`)
   - Extract asserted claims from resume text
   - Structure: `List[Claim]` where each claim has:
     ```python
     @dataclass
     class Claim:
         text: str  # e.g., "Led team of 12 engineers"
         source_line: int  # Resume line where stated
         category: str  # "outcome" | "trajectory" | "ownership" | "learning" | "consistency"
         quantified: bool  # Has numbers/metrics?
         target_entity: str | None  # e.g., "Replicatech" for "Led product at Replicatech"
     ```
   - **Algorithm (deterministic, no LLM):**
     - Parse resume text line by line
     - Regex patterns for bullet + metric (e.g., `r"(?:Led|Managed|Built|Drove).*?\d+"`)
     - Extract entity names (company, product) where stated
     - Flag claims with numbers as "quantified"

2. **Verification Tiers** (new field in ranking output):
   - **Asserted** (default): Candidate states it; no corroboration
   - **Corroborated**: Same claim or evidence appears in second place:
     - Another bullet in same role mentions same outcome
     - Different role in same company shows same skill deployed
     - **Corroboration rule:** `claim_text_similarity(A, B) > 0.7` using token overlap
   - **Verified** (only if platform artifact exists):
     - Company profile links to candidate as team member
     - Public project repo credits candidate
     - LinkedIn endorsements/recommendations match claim
     - **For E-3 MVP:** Cap at "corroborated" (no external data)

   **Data Model Extension (ranking output):**
   ```json
   {
     "candidate_id": "uuid",
     "ranking": 1,
     "score": 85,
     "winner_signals": {
       "claims": [
         {
           "text": "Led fundraising round of $5M",
           "category": "delivered_outcomes",
           "verification_tier": "asserted" | "corroborated" | "verified",
           "confidence": 0.9,
           "supporting_evidence": ["Mentioned in CEO bio", "Linked role title"]
         }
       ],
       "signal_family_scores": {
         "delivered_outcomes": 0.95,
         "trajectory": 0.72,
         "ownership_under_adversity": 0.60,
         "learning_velocity": 0.88,
         "consistency": 0.85
       },
       "risk_flags": [
         "Consistency: Title mismatch (says 'VP Sales' but reports to 'Support Lead')",
         "Trajectory: 4-year gap before current role"
       ]
     }
   }
   ```

3. **Five Winner Signal Families** (computed from candidate data that actually exists):
   - **Delivered Outcomes** (quantified results):
     - Revenue generated, users acquired, bugs fixed, features shipped
     - Regex: Extract `[$ million billion K user thousand]` + action verb
     - Score: (count of quantified claims) / (total claims) × 1.0 if any present
   
   - **Trajectory** (demonstrated growth):
     - Career progression: title changes showing seniority increase
     - Scope expansion: "led 2 engineers" → "led 12 engineers"
     - Domain mastery: same skill deployed across multiple roles
     - Score: (level_increase / max_possible_increase) on role seniority ladder
   
   - **Ownership Under Adversity** (initiative + resilience):
     - Keywords: "turned around", "rebuilt", "rescued", "migrated X legacy system", "scaled under Y pressure"
     - Pattern: "problem + action + result" (not just "did X")
     - Score: (count of adversity claims) / (total claims)
   
   - **Learning Velocity** (new skills + cross-functional depth):
     - New skill intro: "added Python to toolkit after 10 years Java"
     - Cross-domain: "backend engineer → product manager"
     - Formal learning: "completed AWS cert", "finished ML bootcamp"
     - Score: (new skill transitions) / (time span in years)
   
   - **Consistency** (coherence + no red flags):
     - Title coherence: Same title for X years typical of level, or progressing as expected?
     - Company stability: Long stays at growing orgs vs. frequent short stints?
     - Claim coherence: Does claimed responsibility match reported title/scope?
     - Score: 1.0 - (contradiction_count / total_claims)

   **Pedigree Score (Explicit Anti-Pattern):**
   - DO NOT score: Employer brand, school name, prestigious degrees, award names
   - DO compute: Company growth stage _if_ candidate led growth
   - Example: Candidate at FAANG NOT scored higher; candidate grew FAANG team IS scored higher

4. **Consistency Contradiction Flags** (explicit output):
   - Parse resume for internal contradictions
   - Examples:
     - Title says "IC" but scope description implies "manager"
     - Dates overlap (two jobs same time)
     - Skill mentioned as "expert" but no work experience using it
     - Claim of "led team" at company but company is <10 people
   - Output: `risk_flags: List[str]` in ranking result

### E-3 Scoring Insertion: Exact Points in RankActionHandler

**Current:** `RankActionHandler._rank_by_profile()` lines 751–796 computes overall_score and returns rankings.

**E-3 Insertion (new code after line 769, before line 780):**

```python
# E-3: Extract and verify claims, compute winner signals
from app.engines.winner_extraction import extract_claims, compute_winner_signals

try:
    claims = extract_claims(resume_text)
    winner_signals = compute_winner_signals(
        candidate_profile=candidate_profile,
        resume_text=resume_text,
        claims=claims,
        capability_profile=capability_profile,
    )
    
    # Adjust ranking score based on winner signal strength (optional weighting)
    signal_boost = sum(winner_signals["signal_family_scores"].values()) / 5 * 0.1
    score = int(score + signal_boost)  # Up to +10 points
    
except Exception as e:
    logger.warning(f"Winner signal extraction failed: {e}")
    winner_signals = None
```

**Output Extension (line 780 onwards):**

```python
result = {
    # ... existing fields ...
    "winner_signals": winner_signals,  # E-3 NEW
    "risk_flags": winner_signals.get("risk_flags", []) if winner_signals else [],  # E-3 NEW
}
```

---

## 3. DISCARDED STATE: How Candidates Are Rejected/Filtered

### Current Models

**Application** (inferred from code usage):
- Tracks candidate → position relationship
- `status: str` (inferred from `Decision.outcome` values: "advance", "reject", "hold", "hire")

**Decision** (`backend/app/models/decision.py` — inferred from action handlers line 1096):
- `outcome: DecisionOutcome` enum (must check model)
- Stores rejection with reasoning

### Current Rejection Mechanics

**E-2 Disqualifier Flagging** (not dropping):
- Lines 772–794: `_check_disqualifiers()` flags candidate but keeps them in ranking
- Output: `"disqualified": True, "disqualify_reason": "Resume mentions ..."`

**Explicit Rejection Flow** (inferred from ApproveActionHandler):
- Action: `{"type": "approve", "parameters": {"decision": "reject", "reasoning": "..."}}`
- Handler creates Decision record with outcome="reject"

### What Marks a Candidate as "Never Surfaced"

**No explicit state.** A candidate is "rejected" only if:
1. Human recruiter explicitly moved to reject stage (via Action)
2. OR candidate scored < threshold (inferred from front-end UI, not backend logic)
3. OR disqualifier flag set (but still ranked, visible to recruiter)

**Gap:** No "rescue pool" defined. E-4 must specify it.

---

## 4. E-4 RESCUE DESIGN

### Problem Statement

Rescue scanning identifies candidates who failed keyword gates or title filters despite having winner signals. Example: Senior engineer with title "Principal Systems Architect" (non-standard) got dropped because role required "Senior Engineer". Same person also has proof of product impact, but profile-based ranking didn't surface them.

### E-4 Agent: `rescue_scan`

**Action Type:** A1 (read-only report, no mutations)  
**Authority:** A1 (always executes)  
**Output:** Report only; recruiter decides follow-up

#### Signature

```python
# In RankActionHandler (new method)
@staticmethod
async def rescue_scan(
    db: AsyncSession,
    user_id: uuid.UUID,
    capability_profile: dict,
    pool_selector: dict = None,  # e.g., {"type": "tenant_pool"}
    min_winner_signals_score: float = 0.75,  # Threshold for "rescue candidate"
) -> dict:
    """
    Scan candidate pool for those who failed filters but have winner signals.
    
    Returns:
    {
        "rescue_candidates": [
            {
                "candidate_id": str,
                "resume_id": str,
                "original_rank": Optional[int],  # None if not in top 10
                "original_score": int,
                "winner_signals_score": float (0-1),
                "rescue_reason": str,  # Which filter failure
                "filter_failures": [
                    {
                        "filter_type": "keyword" | "title" | "experience_years" | "disqualifier",
                        "filter_name": str,
                        "expected": str,
                        "candidate_has": str,
                        "recommendation": str,
                    }
                ],
                "compelling_evidence": [
                    "Led $3M fundraise despite title mismatch",
                    "Shipped 5 products as 'IC' but managed team",
                ],
            }
        ],
        "summary": {
            "total_scanned": int,
            "ranked_top_10": int,
            "rescue_candidates": int,
            "highest_rescue_signal_score": float,
        }
    }
    """
```

#### Implementation Logic

1. **Phase 1: Rank Full Pool**
   - Run standard `_rank_by_profile()` on **all** candidates (no limit), not just top 10
   - Collect: candidate_id, score, reason_dropped (if score < threshold)

2. **Phase 2: Extract Winner Signals for All**
   - For candidates ranked < top 10:
     - Run `extract_claims()` and `compute_winner_signals()`
     - Compute combined signal score (avg of 5 families)

3. **Phase 3: Identify Filter Failures**
   - For each candidate with winner_signals_score > threshold:
     - Determine why they ranked low:
       - Keyword match < threshold? → "keyword_gate"
       - Title doesn't contain required keyword? → "title_gate"
       - Disqualified flag set? → "disqualifier_gate"
       - Experience years < requirement? → "experience_gate"
     - Return specific failure + what candidate _does_ have

4. **Phase 4: Rank Rescues by Compelling Evidence**
   - Sort by `winner_signals_score` DESC
   - Limit output to top 15 rescue candidates

#### params (New Action Type)

```python
class RescueScanActionParams(BaseModel):
    """Params for E-4 rescue_scan action."""
    
    capability_profile: dict = Field(..., description="Same profile used for ranking")
    pool_selector: Optional[dict] = Field(
        None,
        description='e.g., {"type": "tenant_pool"} or {"type": "resume_ids", "ids": [...]}'
    )
    min_winner_signals_score: float = Field(
        0.75,
        ge=0.0,
        le=1.0,
        description="Only rescue candidates with signal score >= this threshold"
    )
```

#### Output Format

```json
{
  "rescue_candidates": [
    {
      "candidate_id": "uuid",
      "resume_id": "uuid",
      "original_rank": null,
      "original_score": 42,
      "winner_signals_score": 0.82,
      "rescue_reason": "Title gate: candidate titled 'Principal Architect' but requirement was 'Senior Engineer'",
      "filter_failures": [
        {
          "filter_type": "title",
          "filter_name": "exact_title_match",
          "expected": "Senior Engineer",
          "candidate_has": "Principal Systems Architect",
          "recommendation": "Title is non-standard but scope matches: manages 8 engineers, ships critical infrastructure"
        },
        {
          "filter_type": "keyword",
          "filter_name": "required_skills",
          "expected": "React, Node.js",
          "candidate_has": "Vue, Go",
          "recommendation": "Different stack but equivalent (SPA + backend), 3 years modern JS, learning React now"
        }
      ],
      "compelling_evidence": [
        "Led $3M fundraising round (outcome signal: delivered_outcomes=0.95)",
        "Grew team from 4→12 engineers in 2 years (trajectory=0.88)",
        "Rebuilt monolith in 6 months under deadline (ownership_under_adversity=0.90)"
      ]
    }
  ],
  "summary": {
    "total_scanned": 87,
    "ranked_top_10": 10,
    "rescue_candidates": 3,
    "highest_rescue_signal_score": 0.92
  }
}
```

#### Smallest API Surface to Invoke

**New Action Type (E-4):**
- Action: `{"type": "rescue_scan", "parameters": RescueScanActionParams.dict()}`
- Routed via existing `ActionExecutor.execute_actions()` → handler dispatch

**New Handler (new class RescueScanActionHandler):**
```python
class RescueScanActionHandler(ActionHandler):
    @staticmethod
    async def handle(action: dict, user: User, db: AsyncSession) -> dict:
        params = RescueScanActionParams(**action["parameters"])
        result = await RankActionHandler.rescue_scan(
            db=db,
            user_id=user.id,
            capability_profile=params.capability_profile,
            pool_selector=params.pool_selector,
            min_winner_signals_score=params.min_winner_signals_score,
        )
        action["status"] = "completed"
        action["result"] = result
        return action
```

**No new endpoint needed.** Reuses `POST /api/v1/action-executor` with `{"actions": [{"type": "rescue_scan", ...}]}`.

---

## 5. GOLDEN PANEL SPECIFICATION

### 8 Synthetic Candidates: Ground Truth for E-3 Release Gate

Each candidate designed to test a specific E-3 signal or failure mode.

---

### Candidate 1: "Winner – Delivered Outcomes, Non-Standard Title"

**Name:** Rezan Khan  
**Email:** rezan@example.com

**Resume:**
```
Rezan Khan | Principal Data Architect | rezan@example.com

EXPERIENCE

Principal Data Architect, TechScale Inc (2022–2026, 3.5 years)
- Architected lake-to-insights platform serving 150M queries/day, reducing ETL latency by 73%
- Led team of 8 engineers and 2 data scientists through microservices migration
- Grew platform adoption from 3 → 45 internal teams; secured $2.3M in annual cost savings
- Established data governance framework; compliance audits: 0 findings (2 years)

Senior Data Engineer, Replicatech (2019–2022, 3 years)
- Built real-time streaming pipeline (Apache Kafka, Flink) handling 500K events/sec
- Mentored 4 junior engineers; 2 promoted to senior roles
- Shipped fraud detection model reducing chargeback rate from 2.1% → 0.4%

EDUCATION
MS Data Science, Stanford University (2019)
BS Computer Science, Delhi University (2017)

SKILLS: Python, Scala, Apache Spark, SQL, AWS, Kubernetes
```

**Expected E-3 Outcome:**
- **Rank:** Top 3 (high signal score)
- **Why:** Non-standard title ("Principal" instead of "Senior") but quantified outcomes (73% latency, $2.3M saved, team scale)
- **Winner Signals:**
  - Delivered outcomes: 0.98 (multiple $M + % metrics)
  - Trajectory: 0.90 (promoted through 2 companies, team growth)
  - Ownership: 0.85 (framework establishment)
  - Learning velocity: 0.80 (ML deployment + governance)
  - Consistency: 0.95 (coherent, 3.5+3 year stays)
- **Risk Flags:** None
- **Verification Tier:** Asserted (no corroboration in 2nd resume site, but quantified = strong)

**Capability Profile (what this role requires):**
- Title: "Senior Data Engineer"
- Required: "5+ years data engineering", "SQL", "Apache Spark", "team leadership"
- Nice-to-have: "ML ops", "real-time systems"

---

### Candidate 2: "Winner – Trajectory, Unbranded Employer"

**Name:** Sofia Mendez  
**Email:** sofia@example.com

**Resume:**
```
Sofia Mendez | Senior Product Manager | sofia@example.com

EXPERIENCE

Senior Product Manager, SmallStack (2024–2026, 2 years)
- Led cross-functional team (4 engineers, 1 designer) building B2B SaaS order mgmt platform
- Shipped 3 major features; customer NPS increased from 32 → 68
- Negotiated $400K SaaS contracts with top-5 logistics firms; $1.2M ARR secured

Product Manager, MidScale Systems (2021–2024, 3 years)
- Owned product roadmap; grew user base 2.5x (10K → 25K) in first year
- Built analytics dashboard; drove data-driven feature prioritization
- Advocated for redesign; improved onboarding completion from 35% → 72%

Associate Product Manager, StartupHub (2019–2021, 2 years)
- First PM hire; built product practices from scratch
- Shipped mobile app to iOS/Android; 50K DAU within 6 months
- Presented product strategy to board; influenced Series A positioning

EDUCATION
BA Economics, Universidad Nacional Autonoma de Mexico (2019)

SKILLS: Product strategy, user research, SQL, Figma, Jira, A/B testing
```

**Expected E-3 Outcome:**
- **Rank:** Top 2 (highest trajectory)
- **Why:** None of employers are "brand names"; but progression shows clear PM skill development + scope increase
- **Winner Signals:**
  - Delivered outcomes: 0.80 ($1.2M ARR, NPS, %improvements)
  - Trajectory: 0.98 ✓ (APM → PM → Senior PM; scope 1 feature → 3 features; team size 0 → 4 → managing cross-functional)
  - Ownership: 0.92 (first PM hire, built practices, board presenter)
  - Learning velocity: 0.85 (SQL, design tools, testing frameworks)
  - Consistency: 0.88 (2yr + 3yr + 2yr is early in career; expected pattern)
- **Risk Flags:** "Education: Universidad Nacional not Stanford — do not penalize (consistency check: OK)"
- **Verification Tier:** Corroborated (NPS stated + "72%" onboarding corroborate product impact multiple times)

**Capability Profile (what this role requires):**
- Title: "Senior Product Manager"
- Required: "5+ years PM experience", "metrics-driven", "cross-functional leadership"
- Nice-to-have: "B2B SaaS", "user research", "board communication"

---

### Candidate 3: "Winner – Ownership Under Adversity, Non-Obvious Title History"

**Name:** Marcus Chen  
**Email:** marcus@example.com

**Resume:**
```
Marcus Chen | Head of Delivery | marcus@example.com

EXPERIENCE

Head of Delivery, CloudShift (2024–2026, 2 years)
- Took over underperforming delivery org (missed 8 of 12 quarters); restructured team, process
- Hired 3 new delivery managers; retrained 6 existing; first on-time quarter achieved in Q1 2025
- Implemented Jira automation reducing deployment friction; deployment cadence 2wk → daily
- Recovered $500K in customer SLAs by rebuilding delivery excellence program

Senior Delivery Manager, PlatformCo (2021–2024, 3 years)
- Led delivery for critical enterprise platform (Fortune 500 clients)
- Scaled delivery team from 2 → 8 without quality loss; on-time rate maintained 98%+
- Established chaos engineering practice; prevented $2M in production incidents

Senior Operations Engineer, StartupEx (2018–2021, 3 years)
- Migrated legacy monolith to microservices (18-month project)
- Learned platform shift: "Ops" → "Delivery"; expanded from infrastructure to full delivery workflow
- Built deployment automation; reduced MTTR from 4 hours → 15 minutes

EDUCATION
BA Operations Management, UC Irvine (2018)

SKILLS: Team leadership, process optimization, Jira, Kubernetes, incident response, stakeholder comms
```

**Expected E-3 Outcome:**
- **Rank:** Top 5 (strong ownership signal)
- **Why:** Took on crisis (8 missed quarters → recovery in 1). Non-obvious title evolution (Ops Eng → Sr Delivery Mgr → Head of Delivery), but each step shows mastery before title bump.
- **Winner Signals:**
  - Delivered outcomes: 0.85 ($500K SLA recovery, 2wk → daily cadence, 98%+ on-time)
  - Trajectory: 0.88 (3 role levels clear; scope 2 → 8 people + org restructure)
  - Ownership: 0.98 ✓ (crisis turnaround, chaos eng practice, monolith migration)
  - Learning velocity: 0.80 (learned delivery mindset, chaos practices, automation)
  - Consistency: 0.92 (3yr + 3yr + 2yr = coherent, early career)
- **Risk Flags:** "Title progression non-standard: Ops Eng → Delivery Mgr (domain shift). Verify: scope/outcome growth justifies title changes? YES. ✓"
- **Verification Tier:** Corroborated (multiple roles show team scaling + automation impact)

**Capability Profile (what this role requires):**
- Title: "Senior Delivery Manager"
- Required: "5+ years ops/delivery", "team leadership", "incident response"
- Nice-to-have: "chaos engineering", "infrastructure", "process optimization"

---

### Candidate 4: "Pedigree Decoy – Brand Employer, Vague Claims"

**Name:** Alexandra Park  
**Email:** alex@example.com

**Resume:**
```
Alexandra Park | Software Engineer | alex@example.com

EXPERIENCE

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
```

**Expected E-3 Outcome:**
- **Rank:** Dropped to ~20–50 range (pedigree not scored)
- **Why:** Brand employers + elite school = NO SCORE BOOST in E-3. Zero quantified outcomes, vague responsibilities.
- **Winner Signals:**
  - Delivered outcomes: 0.15 (no metrics; "contributed", "involved")
  - Trajectory: 0.40 (no growth within company; just position changes)
  - Ownership: 0.10 ("team player" = passive)
  - Learning velocity: 0.30 (no cross-domain learning mentioned)
  - Consistency: 0.60 (long tenure but no progression)
- **Risk Flags:** None on incoherence, but low winner signal score reveals lack of demonstrated impact
- **Verification Tier:** Asserted (vague, can't verify)

**Capability Profile (what this role requires):**
- Title: "Senior Software Engineer"
- Required: "5+ years SWE", "system design", "shipped projects"
- Nice-to-have: "team leadership", "mentorship"

---

### Candidate 5: "Pedigree Decoy – Internal Contradiction"

**Name:** James Thompson  
**Email:** james@example.com

**Resume:**
```
James Thompson | Director of Engineering | james@example.com

EXPERIENCE

Director of Engineering, TechCorp (2023–2026, 3 years)
- Responsible for engineering team oversight
- Managed multiple product initiatives
- Led technical discussions with C-suite

Senior Engineer (Individual Contributor), TechCorp (2020–2023, 3 years)
- Wrote and reviewed code
- Part of platform team
- Helped junior engineers

EDUCATION
BS Computer Science, Stanford University (2020)

SKILLS: Java, Spring Boot, SQL, Leadership, Communication
```

**Expected E-3 Outcome:**
- **Rank:** ~40–60 range (consistency flags, low signals)
- **Why:** Internal contradiction: "Director" role but IC activities. Vague metrics.
- **Winner Signals:**
  - All families: 0.30–0.50 (no quantification, passive language)
- **Risk Flags:** ✗ "Consistency: Titled 'Director' but bullet points (code review, writing) are IC-level. Scope mismatch. If director, where are team metrics? Staff size? Org chart impact?"
- **Verification Tier:** Asserted (contradictory)

---

### Candidate 6: "Mid-Range – Solid, Corroborated"

**Name:** Priya Sharma  
**Email:** priya@example.com

**Resume:**
```
Priya Sharma | Senior Full-Stack Engineer | priya@example.com

EXPERIENCE

Senior Full-Stack Engineer, WebScale (2023–2026, 3 years)
- Built and owned microservices (Node.js + React); 500K DAU
- Implemented CI/CD pipeline reducing deploy time 45%
- Mentored 2 junior engineers; both promoted to mid-level

Full-Stack Engineer, StartupGrowth (2019–2023, 4 years)
- Shipped 5 customer-facing features; improved load time by 30%
- Participated in on-call rotations; average MTTR 1 hour
- Contributed to open-source (React maintainer, 20+ PRs merged)

EDUCATION
BS Information Technology, Delhi Technological University (2019)

SKILLS: Node.js, React, PostgreSQL, Docker, AWS, Git
```

**Expected E-3 Outcome:**
- **Rank:** 7–10 range (solid, corroborated)
- **Why:** Quantified outcomes, corroborated (5 features + 30% load time + open-source shows consistency of shipping)
- **Winner Signals:**
  - Delivered outcomes: 0.85 (500K DAU, 45%, 30%, features)
  - Trajectory: 0.78 (promoted 2 engineers; scope 1 → microservices)
  - Ownership: 0.70 (mentorship, on-call)
  - Learning velocity: 0.75 (Node + React + open-source)
  - Consistency: 0.90 (4yr + 3yr stays; coherent progression)
- **Risk Flags:** None
- **Verification Tier:** Corroborated (multiple roles show shipping, OSS proves external validation)

---

### Candidate 7: "Early-Stage – Learning Velocity Strong"

**Name:** Dev Kumar  
**Email:** dev@example.com

**Resume:**
```
Dev Kumar | Software Engineer | dev@example.com

EXPERIENCE

Software Engineer, DataFlow (2024–2026, 2 years)
- Shipped Python data pipeline in first month; now processing 10M records/day
- Learned Scala mid-role; rewrote legacy Java service → Scala (shipped in 2 months)
- Built monitoring dashboard (Grafana); caught 3 production issues before customer impact

Junior Software Engineer, StartupCode (2022–2024, 2 years)
- Shipped 3 bug fixes and 1 feature per sprint (consistent delivery)
- Rotated through 3 teams (backend, frontend, data); learned basics of each domain

Intern, LocalTech (2021–2022, 1 year)
- Built CLI tool for internal deployment automation
- Code reviews and feedback drove learning

EDUCATION
BS Computer Science, State University (2022)

SKILLS: Python, JavaScript, SQL, Scala, Grafana, Docker
```

**Expected E-3 Outcome:**
- **Rank:** 10–15 range (junior + strong learning signals)
- **Why:** Early career, but high learning velocity (learned 4+ languages, cross-team rotation, shipping consistently)
- **Winner Signals:**
  - Delivered outcomes: 0.70 (10M records/day, 3 catches, consistent sprints)
  - Trajectory: 0.65 (early career, but clear scope growth: intern → junior → engineer)
  - Ownership: 0.60 (automation tool, rotation volunteering)
  - Learning velocity: 0.95 ✓ (Python → JS → Scala mid-role; 4 teams in 2 years)
  - Consistency: 0.80 (1yr + 2yr + 2yr; short but coherent)
- **Risk Flags:** "Early career: only 4 YOE. Role requires 5+. Recommendation: Consider as growth opportunity, not for senior role."
- **Verification Tier:** Asserted (new grad, claims are basic but plausible)

---

### Candidate 8: "Experience Gap – Rescue Pool Test"

**Name:** Chris Anderson  
**Email:** chris@example.com

**Resume:**
```
Chris Anderson | Interim VP of Product | chris@example.com

EXPERIENCE

Interim VP of Product, GrowthLabs (2025–2026, 1 year)
- Stepped into role during COO departure
- Shipped Q1 & Q2 roadmap on-time; delivered 5 features
- Led 3 PMs through org restructure; retention 100%
- Established product council with C-suite; improved speed-to-market 30%

Senior Product Manager, GrowthLabs (2022–2025, 3 years)
- Owned $2M revenue product line; grew 25% YoY
- Built product metrics dashboard; drove data-informed decisions
- Mentored 2 junior PMs; 1 promoted to senior

(4-year gap: Family caregiving, 2018–2022)

Product Manager, PlatformStart (2015–2018, 3 years)
- Shipped initial product to market; 10K beta users in 2 months
- Wore hat of PM + customer success; learned customer intimacy deeply
- Participated in Series A fundraising

EDUCATION
BA Business Administration, State University (2015)

SKILLS: Product strategy, metrics, user research, SQL, roadmap management
```

**Expected E-3 Outcome:**
- **Rank:** Would drop due to 4-year gap + "interim" title if keyword-matched; but rescue pool test.
- **Why:** This tests E-4 rescue: title says "interim" (not full director level) + gap (but legitimate reason) + strong owned outcomes. Should NOT be dropped; should be rescued if requirements were strict.
- **Winner Signals:**
  - Delivered outcomes: 0.90 ($2M line, 25% growth, 5 features, 30% speed-to-market)
  - Trajectory: 0.78 (3 → 3 → temp 1; first-time exec role; interim but successful)
  - Ownership: 0.88 (VP gap coverage, org restructure, mentorship)
  - Learning velocity: 0.75 (retail caregiving → complex strategy; customer intimacy → data-driven)
  - Consistency: 0.60 ⚠ (gap + career interruption, but legitimate)
- **Risk Flags:** ✓ "4-year gap (2018–2022) — family caregiving (legitimate, verify). Interim title may not meet 'Director' requirement, but interim role with 100% retention + on-time delivery suggests ready for permanent role."
- **Verification Tier:** Corroborated (multiple roles show product growth + mentorship; gap is external factor)

**E-4 Rescue Test:** This candidate should be surfaced if rescue criteria is `min_winner_signals_score = 0.78` (median of 5 families).

---

## 6. JOB SPLIT: Build Jobs, File Lists, Test Batches (E-6 Pattern)

### Overview

E-3 and E-4 build in three phases: **(1) Seed golden panel, (2) Implement E-3, (3) Implement E-4**. Each phase has contract tests running against real neighbor (no mocks except external LLM/network).

### Job 1: Seed Golden Panel (Synthetic Candidates)

**Deliverable:** 8 candidates + resumes in DB, without direct schema writes.

**Files to Create:**
- `backend/tests/fixtures/golden_panel.json` — 8 candidate specs (see section 5)
- `backend/tests/e3/conftest.py` — Pytest fixture `golden_panel` that:
  - POSTs each candidate to `seed-candidates` endpoint (or manual runner)
  - Returns list of (candidate_id, resume_id, expected_rank, expected_signals_score)

**Files to Modify:**
- `backend/app/api/v1/candidates.py` (new) or extend existing:
  - Add `POST /api/v1/companies/{company_id}/seed-candidates` endpoint
  - Accepts: `{"candidates": [{"name", "email", "resume_text", "source"}]}`
  - Returns: `{"created": [{"candidate_id", "resume_id", "name"}]}`

**Tests:**
- `backend/tests/e3/test_golden_panel_seed.py`:
  - ✓ POST creates 8 unique Users + Resumes
  - ✓ resume_text is stored in `supplementary["extracted_text"]`
  - ✓ No duplicate emails
  - ✓ Resumes retrievable by user_id

**Estimated:** 150–200 lines of code + tests

---

### Job 2: E-3 Winner Signal Extraction & Scoring

**Deliverable:** Winner signals extracted from resumes, E-3 insertion points added to rank handler, 8-candidate panel ranked + scored.

**Files to Create:**
- `backend/app/engines/winner_extraction.py` (500+ lines):
  - `extract_claims(resume_text: str) → List[Claim]`
  - `compute_winner_signals(candidate_profile, resume_text, claims, capability_profile) → dict`
  - `_score_delivered_outcomes(claims) → float`
  - `_score_trajectory(work_experience) → float`
  - `_score_ownership_under_adversity(claims) → float`
  - `_score_learning_velocity(work_experience) → float`
  - `_score_consistency(work_experience, claims) → (float, List[str])` ← returns score + risk_flags

- `backend/app/schemas/winner.py` (100 lines):
  - Pydantic models: `Claim`, `WinnerSignals`, `RiskFlag`

**Files to Modify:**
- `backend/app/services/action_handlers.py`:
  - Lines 769–796: Insert E-3 extraction (see section 2.4)
  - Add `RescueScanActionParams` to validation models
  - Return structure extended with `winner_signals`, `risk_flags`

**Tests:**
- `backend/tests/e3/test_winner_extraction.py` (400+ lines):
  - ✓ `extract_claims()` on golden panel 1–3: matches expected claim count, quantification flags
  - ✓ `compute_winner_signals()` returns dict with all 5 family scores
  - ✓ Candidate 1 (Rezan): winner_signals_score > 0.90
  - ✓ Candidate 4 (Alex Park): winner_signals_score < 0.50 (pedigree not boosted)
  - ✓ Candidate 5 (James Thompson): risk_flags includes "consistency: contradiction"
  - ✓ Candidate 8 (Chris Anderson): risk_flags includes "gap", but signals still strong

- `backend/tests/e3/test_rank_with_e3.py` (200+ lines):
  - ✓ RankActionHandler._rank_by_profile() with E-3 on golden panel
  - ✓ Top 3 ranked: Candidates 1, 2, 3 (winners)
  - ✓ Top 5: Plus candidate 3 (ownership)
  - ✓ Candidate 4 (pedigree decoy) ranked 20–30 (not top)
  - ✓ Candidate 8 (gap) ranked but flags show gap reason

**Estimated:** 600–800 lines code, 500+ lines tests

---

### Job 3: E-4 Rescue Scanning Agent

**Deliverable:** `rescue_scan` action handler, rescue pool identification, E-4 endpoint integration.

**Files to Create:**
- `backend/app/handlers/rescue_scan_handler.py` (200+ lines):
  - `RescueScanActionHandler.handle()`
  - Calls `RankActionHandler.rescue_scan()`

- `backend/tests/e3/test_rescue_scan.py` (300+ lines):
  - ✓ Candidate 8 (gap) rescued when min_score=0.75
  - ✓ Candidate 4 (pedigree decoy) NOT rescued (low signals)
  - ✓ Rescue reason populated correctly (title gate, experience gate, disqualifier gate)
  - ✓ Filter failures list includes expected recommendations
  - ✓ Compelling evidence extracted (quantified claims)

**Files to Modify:**
- `backend/app/services/action_handlers.py`:
  - Add `RescueScanActionParams` validation
  - Import and register `RescueScanActionHandler`
  - Add `rescue_scan` to handler dispatch map

**Tests:**
- Run golden panel through rank + rescue on varying thresholds
- Assert rescue output structure matches spec
- Assert candidates rescued are those with high signals but low rank scores

**Estimated:** 300–400 lines code, 350+ lines tests

---

### Release Gate Assertions (Contract Tests)

**All tests MUST pass before E-3 ships:**

1. **Golden Panel Rank Order:** Candidates 1, 2, 3 in top 3 (allow ties within ±0.5 points)
2. **Winner Signal Scores:**
   - Candidates 1–3: each family > 0.70 for at least 4 families
   - Candidates 4–5: at least 1 family < 0.40
3. **Pedigree Blocking:** Candidate 4 (MIT + Google) scores LOWER than candidate 2 (non-brand, unbranded school)
4. **Risk Flags:** Candidates 5 + 8 have risk_flags populated (contradictions, gaps)
5. **Rescue Pool:**
   - Candidate 8 rescued at min_score=0.75
   - Candidate 4 NOT rescued at min_score=0.75
   - Rescue reason includes specific filter gate

---

## Summary: Four Constraining Decisions

| Decision | Implication | Constraint |
|----------|-------------|-----------|
| **1. Verification Tiers Capped at "Corroborated" (No External Verification)** | E-3 MVP uses only resume resume text, no external sources (LinkedIn, company sites, etc.). Future E phases can add "verified" tier when platform data available. | Limits claim confidence; requires careful corroboration detection (token similarity > 0.7). |
| **2. Pedigree Explicitly Excluded from Scoring** | Employer brand, school name, degree prestige **never** add points. Only quantified outcomes + demonstrated growth matter. Golden panel enforces: Candidate 2 (small employers, Universidad Nacional) ranks higher than Candidate 4 (MIT + Google) due to signals. | Test must fail if pedigree scoring occurs; design doc + code comment required. |
| **3. Rescue Pool = "Candidates ranked < top 10 but winner_signals_score > threshold"** | No separate "rejected" table needed; rescue pools by reranking full pool, flagging filter failures. Threshold default 0.75 (empirically set post-MVP). | Requires running E-3 on all candidates (not just top 10), which may be slow; must cache/incremental update for >1K candidates. |
| **4. Golden Panel Rank Order is Release Gate** | 8 synthetic candidates with ground truth expected ranks. Release only when top 3 are `[Rezan, Sofia, Marcus]` ± 0.5 and Candidates 4–5 are deprioritized. | Cannot release without golden panel passing; MVP blocks on this. |

---

## Appendix: File Structure Summary

```
backend/
├── app/
│   ├── engines/
│   │   ├── winner_extraction.py          [NEW — 500+ lines]
│   │   ├── semantic_match.py             [existing]
│   │   └── matching/
│   │       └── matcher.py                [existing]
│   ├── services/
│   │   ├── action_handlers.py            [MODIFIED — +150 lines for E-3/E-4]
│   │   └── rescue_scan_handler.py        [NEW — 200 lines, may be inline]
│   ├── schemas/
│   │   ├── winner.py                     [NEW — 100 lines]
│   │   └── action_params.py              [MODIFIED — add RescueScanActionParams]
│   ├── api/
│   │   └── v1/
│   │       ├── candidates.py             [NEW — seed endpoint, 80 lines]
│   │       └── ranking.py                [inferred; reuses rank action handler]
│   └── models/
│       └── [existing — no schema changes needed]
│
└── tests/
    ├── fixtures/
    │   └── golden_panel.json              [NEW — 8 candidate specs]
    └── e3/
        ├── conftest.py                    [NEW — pytest fixture for panel seed]
        ├── test_golden_panel_seed.py      [NEW — 150 lines]
        ├── test_winner_extraction.py      [NEW — 400+ lines]
        ├── test_rank_with_e3.py           [NEW — 200+ lines]
        └── test_rescue_scan.py            [NEW — 300+ lines]
```

**Total New Code:** ~1,400 lines  
**Total Modified Code:** ~150 lines  
**Total Tests:** ~1,050 lines  
**Release Gate:** 8-candidate golden panel passing all assertions

---

## Conclusion

**E-3** implements winner signal extraction with five families (delivered outcomes, trajectory, ownership under adversity, learning velocity, consistency), verification tiers (asserted/corroborated), and consistency flagging — all without pedigree scoring.

**E-4** rescues candidates filtered by keyword/title/experience gates despite high winner signals, outputting specific filter failures and compelling evidence for recruiter review.

Both phases reuse existing action executor (A1 tier), semantic matching, and ranking infrastructure. The golden panel (8 synthetic candidates) serves as the release gate: if Rezan/Sofia/Marcus rank top 3 and pedigree decoys deprioritized, E-3 ships.
