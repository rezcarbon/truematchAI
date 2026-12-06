# Phase 1 Associate Front Door Design

**Date:** 2026-12-03  
**Tier:** T1 (Build, documentation-only; existing files unmodified)  
**Purpose:** Inventory the machinery needed for a stateful conversational hiring flow: role brief intake → JD interrogation → draft shortlist from tenant candidate pool.

---

## Executive Summary

The Phase 1 Associate front door is a **three-stage conversational intake** that runs entirely through the **action executor** using only A0/A1 action types (`clarify`, `analyze`, `rank`, `plan`, `upload`). It chains four key machinery components:

1. **Recruiter Agent** – orchestrates the conversation and emits actions
2. **JD Engines** – extract capability profiles and interrogate for missing elements  
3. **Semantic Matching Stack** – ranks candidate pool against role/profile
4. **Session Memory** – persists conversation state across messages

This document provides **concrete, verified signatures** for each component and flags gaps where new code is required.

---

## Architecture Overview

```
User Input
    ↓
Recruiter Agent (respond_with_persona)
    ↓
SessionMemory (load/save state)
    ↓
Action Executor (execute_actions)
    ├── A0: clarify (surface questions)
    ├── A0: analyze (parse JD/resume, extract profile)
    ├── A1: rank (score candidate pool)
    ├── A1: plan (multi-step hiring flow)
    └── A1: upload (ingest files)
    ↓
JD Engines
├── jd_evolution.analyze_evolution()
├── jd_simulation_engine.simulate_jd()
├── intake.analyze_jd()
└── [MISSING: JD optimization service]
    ↓
Matching Stack
├── semantic_match.semantic_score()
├── matcher.EnhancedMatcher.match_with_components()
└── [MISSING: bulk ranking service]
    ↓
Chat API (store messages)
```

---

## Stage 1: Conversational Intake of Role Brief

**Goal:** Collect the role context (title, seniority, domain, team context).

### Recruiter Agent: Intake Phase

**Module:** `app/agents/recruiter_agent.py`

#### Signature

```python
class RecruiterAgent(PersonaEnhancedAgentMixin, EnhancedBaseAgent):
    def __init__(self, db: AsyncSession, company_id: str)
    
    async def respond_with_persona(
        self,
        message: str,
        user_id: str,
        session_id: str,
        explicit_objective: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Returns:
        {
            "response": str,  # Conversational text
            "actions": list[dict],  # Actions to execute
            "persona": {"id": str, "name": str, "title": str},
            "objective": Optional[str],  # Detected hiring objective
            "mode": str,  # "general", "sourcing", "screening", "pipeline"
        }
        """
```

#### Current Capabilities (Verified)

- ✅ Loads open positions (up to 5) for recruiter's company
- ✅ Tracks pending candidates in early pipeline stages
- ✅ Maintains persona system for objective-based personalization
- ✅ Tracks effectiveness scores for persona usage analytics
- ✅ Updates conversation history

#### Gaps for Front Door

1. **Role Brief Extraction:** Current implementation only *loads* existing context; it doesn't *extract* a structured role profile from conversational input.
   - **Gap:** No `extract_role_brief()` method to parse recruiter's natural language into structured role data (title, seniority, team size, domain, urgency, budget signals).

2. **Intake State Tracking:** No explicit state machine for intake phase (e.g., "awaiting title," "awaiting seniority," "awaiting candidate source").
   - **Gap:** No intake-phase state enum; `respond_with_persona` returns actions but doesn't tell the caller "I need you to clarify the seniority level."

---

## Stage 2: JD Interrogation Until Capability Profile Exists

**Goal:** Convert the role brief into a capability profile by interrogating the recruiter for missing elements.

### JD Engines

All JD engines operate on **structured JD text** or a **parsed Position object** and return structured capability data. None currently extract capability profiles from *conversational brief* or *interrogate* for missing elements.

#### 1. JD Evolution (`app/engines/jd_evolution.py`)

**Module Path:** `app/engines/jd_evolution.py`

##### Signature

```python
def analyze_evolution(versions: list[dict]) -> dict[str, Any]:
    """
    Args:
        versions: List of dicts, each with keys:
            - version: int
            - description: str (JD text)
            - jd_quality_score: int (0-100)
            - parsed_requirements: dict with 'required_capabilities' list
    
    Returns:
    {
        "method": "jd-evolution-v1",
        "deterministic": True,
        "trend": "stable" | "improving" | "degrading",
        "drift_signals": [
            {
                "type": "experience_creep" | "scope_expansion" | "quality_decline",
                "detail": str,
                "direction": "up" | "down",
            }
        ],
        "recommendations": list[str],
        "evolved_requirements_draft": str | None,
    }
    """

def detect_drift(versions: list[dict]) -> dict[str, Any]:
    """
    Returns drift analysis WITHOUT LLM (deterministic, always works):
    {
        "method": "jd-evolution-v1",
        "deterministic": True,
        "trend": "stable" | "improving" | "degrading",
        "drift_signals": [...]
    }
    """
```

##### Current Capabilities (Verified)

- ✅ Deterministic drift detection across JD versions (experience creep, scope expansion, quality decline)
- ✅ Trend detection (stable, improving, degrading)
- ✅ LLM-based recommendations (when live)
- ✅ Evolved requirements draft generation

##### Gaps for Front Door

1. **No single-JD profile extraction:** `analyze_evolution` requires *multiple versions* of a JD to detect trends. For initial intake, the recruiter provides ONE brief; we need a function to extract a capability profile from a single JD or brief.
   - **Gap:** No `extract_capability_profile(jd_text: str) -> dict` function.

2. **No interrogation loop:** No method to identify missing elements in a capability profile and ask the recruiter for them.
   - **Gap:** No `identify_gaps(profile: dict) -> list[str]` to surface missing elements (e.g., "No team size specified; is this a solo hire or team lead?").

---

#### 2. JD Simulation Engine (`app/engines/jd_simulation_engine.py`)

**Module Path:** `app/engines/jd_simulation_engine.py`

##### Signature

```python
class JDSimulationEngine:
    def __init__(self, db: AsyncSession, claude_client: ClaudeClient)
    
    async def simulate_jd(self, request: JDSimulationRequest) -> JDSimulationResult:
        """
        Args:
            request: JDSimulationRequest(
                id: uuid,
                position_id: Optional[uuid],
                jd_text: Optional[str],
                simulation_type: "quality" | "archetype" | "market_comparison",
                user_id: uuid,
            )
        
        Returns:
            JDSimulationResult(
                critical_capabilities: list[CapabilityGapItem],
                missing_clarity: list[str],
                capability_recommendations: list[CapabilityGapItem],
                requirement_difficulty_score: int (0-100),
                experience_years_assessment: str,
                tech_stack_balance: str,
                creep_warnings: list[CreepWarning],
                fit_by_archetype: dict[str, ArchetypeFitScore],
                best_archetype_fit: Optional[str],
                talent_pool_estimate: str,
                quality_score: int (0-100),
                market_positioning: str,
                missing_sections: list[str],
                quality_issues: list[str],
                suggested_job_title_variations: list[str],
                improved_role_description: str,
                capability_verbiage_suggestions: list[WordingSuggestion],
                benefits_suggestions: list[str],
                culture_fit_language: str,
            )
        """

    async def _parse_jd(self, jd_text: str) -> dict:
        """
        Returns:
        {
            "title": str,
            "requirements": list[str],
            "experience_level": str,
            "tech_stack": list[str],
            "soft_skills": list[str],
            "responsibilities": list[str],
        }
        """

    async def _analyze_capability_clarity(self, jd_requirements: dict) -> dict:
        """
        Returns:
        {
            "critical": list[{"capability", "current_description", "recommended_description"}],
            "clarity_issues": list[str],
            "recommendations": list[...]
        }
        """

    async def _test_archetype_fit(self, jd_requirements: dict) -> dict[str, dict]:
        """
        Returns:
        {
            "junior": {"archetype": str, "fit_score": int, "matched_capabilities": list, "missing_capabilities": list},
            "mid": {...},
            "senior": {...},
            "lead": {...}
        }
        """
```

##### Current Capabilities (Verified)

- ✅ Parses JD into structured requirements (title, experience level, tech stack, soft skills, responsibilities)
- ✅ Analyzes capability clarity and identifies vague requirements
- ✅ Detects requirement creep (unrealistic combinations, overly broad tech stack)
- ✅ Tests JD against candidate archetypes (junior/mid/senior/lead)
- ✅ Scores JD quality (completeness, clarity, realism)
- ✅ Generates wording suggestions to improve JD
- ✅ Assesses market standards for the role

##### Gaps for Front Door

1. **No real-time interrogation:** `simulate_jd` takes a complete JD and returns comprehensive analysis. For front-door intake, we need to *progressively* interrogate the recruiter as the profile builds, not wait until a "complete" JD exists.
   - **Gap:** No `interrogate_for_missing_elements(partial_profile: dict) -> IntProgress` to identify and surface missing elements one at a time.

2. **No integration with brief → profile conversion:** No bridge from recruiter's natural-language brief to `JDSimulationRequest`.
   - **Gap:** No `brief_to_jd_text(role_brief: dict) -> str` to format a conversational role brief as a temporary JD for analysis.

3. **No session-level state:** Each call to `simulate_jd` is stateless; there's no notion of "this is interrogation step 3 of 5; do we have seniority? team size? domain?"
   - **Gap:** No session-scoped interrogation tracker.

---

#### 3. Intake Engine (`app/engines/intake.py`)

**Module Path:** `app/engines/intake.py`

##### Signature

```python
def analyze_jd(jd_text: str) -> dict[str, Any]:
    """
    Decompose a job description into structured requirements.
    
    Args:
        jd_text: Full JD text
    
    Returns:
    {
        "responsibilities": list[str],
        "required_capabilities": list[str],
        "preferred_capabilities": list[str],
        "seniority": str,
        "domain": str,
        "hard_constraints": list[str],
        "skills": list[str],
        "experience": list[...],
        "narrative": str,
    }
    """
    # Calls Claude with fast model; returns MOCK if offline.
```

##### Current Capabilities (Verified)

- ✅ Deterministic fallback: returns MOCK data if `is_live() == False`
- ✅ Decomposes JD into structured fields (requirements, seniority, domain, constraints)
- ✅ Uses fast model (cheaper/faster extraction)

##### Gaps for Front Door

1. **No capability profile shape:** `analyze_jd` returns a flat dict of requirements; it doesn't create a *capability profile* (the structured data needed for ranking).
   - **Gap:** No `extract_capability_profile(jd_or_brief: str) -> CapabilityProfile` with a defined schema.

2. **No interrogation support:** No method to ask what's missing (e.g., "No remote/on-site requirement; does this role require on-site presence?").
   - **Gap:** No `ask_for_missing(profile: dict) -> List[Question]`.

---

#### 4. JD Optimization Service (MISSING)

**Problem:** No existing service to optimize a capability profile—e.g., to suggest relaxed requirements to widen the candidate pool, or to validate that the profile is internally consistent.

**Gap Signatures (Must Be Implemented):**

```python
# app/engines/jd_optimization.py (NEW FILE)

def optimize_capability_profile(
    profile: dict,
    constraints: Optional[dict] = None,
) -> dict[str, Any]:
    """
    Refine a capability profile based on market data and consistency checks.
    
    Args:
        profile: Capability profile from intake engine
        constraints: Optional {"max_difficulty_score": int, "min_candidate_pool": int}
    
    Returns:
    {
        "original_profile": dict,
        "optimized_profile": dict,
        "optimizations": [
            {
                "field": str,  # e.g., "experience_years"
                "original": str,
                "suggested": str,
                "reasoning": str,
                "impact": "widens_pool" | "narrows_pool" | "clarifies",
            }
        ],
        "estimated_pool_size": str,  # e.g., "100-200 qualified candidates"
        "consistency_issues": list[str],
    }
    """

def identify_missing_in_profile(profile: dict) -> List[str]:
    """
    Identify gaps in a capability profile to surface as clarifying questions.
    
    Returns list of questions, e.g.:
    - "No team structure specified; is this a solo hire or team lead?"
    - "No remote work policy; is this role 100% on-site?"
    - "No domain experience required; will candidates from adjacent domains work?"
    """
```

---

## Stage 3: Draft Shortlist from Tenant Candidate Pool

**Goal:** Rank the tenant's candidate pool (resumes, prior applicants) against the finalized capability profile.

### Matching Stack

#### 1. Semantic Matching (`app/engines/semantic_match.py`)

**Module Path:** `app/engines/semantic_match.py`

##### Signature

```python
def semantic_score(resume_text: str, jd_text: str) -> dict[str, Any]:
    """
    Concept-level semantic score (0-100) from raw CV and JD text.
    
    Args:
        resume_text: Full resume text
        jd_text: Full JD text
    
    Returns:
    {
        "score": int (0-100),  # Semantic match percentage
        "method": str,  # "embedding:model2vec" or "lexical-span-v2"
        "deterministic": True,
        "matched_concepts": list[str] (up to 8),
        "missing_concepts": list[str] (up to 8),
        "match_threshold": float,
    }
    """

def active_method() -> str:
    """Return the active matching method (embedding or lexical fallback)."""
```

##### Current Capabilities (Verified)

- ✅ Deterministic concept-level matching (no LLM)
- ✅ Embedding-based matching with static model (model2vec) when available
- ✅ Lexical fallback when embedding unavailable (token-overlap heuristic)
- ✅ Reproducible scores (same CV + JD always yields same score)
- ✅ Concept extraction (matched & missing concepts)

##### Gaps for Front Door

- None for single-pair matching. The gap is at the *bulk ranking* level (see below).

---

#### 2. Enhanced Matcher (`app/engines/matching/matcher.py`)

**Module Path:** `app/engines/matching/matcher.py`

##### Signature

```python
class EnhancedMatcher:
    def __init__(self)
    
    def match_with_components(
        self,
        candidate_profile: dict,
        job_description: str,
        role_level: Optional[str] = None,
    ) -> MatchResult:
        """
        Analyze match between candidate and job with component breakdown.
        
        Args:
            candidate_profile: {
                "resume_text": str,
                "skills": list[str],
                "experience_years": float,
                "current_title": str,
            }
            job_description: Full JD text
            role_level: "junior" | "mid" | "senior" | "lead" (optional)
        
        Returns:
            MatchResult(
                keyword_score: float (0-100),
                semantic_score: float (0-100),
                capability_score: float (0-100),
                overall_score: float (0-100),
                match_type: MatchType ("perfect_match" | "hidden_gem" | "overqualified" | "growth_opportunity" | "partial_match"),
                explanation: str,
                skills_aligned: list[Skill],
                skills_missing: list[Skill],
                matched_concepts: list[str],
                missing_concepts: list[str],
                component_details: dict,
            )
        """

class MatchResult:
    keyword_score: float
    semantic_score: float
    capability_score: float
    overall_score: float
    match_type: MatchType
    explanation: str
    skills_aligned: list[Skill]
    skills_missing: list[Skill]
    matched_concepts: list[str]
    missing_concepts: list[str]
    component_details: dict
    
    def to_dict(self) -> dict
```

##### Current Capabilities (Verified)

- ✅ Multi-signal matching: keyword + semantic + capability
- ✅ Weighted scoring (30% keyword, 35% semantic, 35% capability)
- ✅ Match type classification (perfect, hidden gem, overqualified, growth opportunity, partial)
- ✅ Skill extraction and alignment tracking
- ✅ Concept matching from semantic signal

##### Gaps for Front Door

1. **No bulk ranking operation:** `match_with_components` ranks *one* candidate against one job. For the front door, we need to rank a *candidate pool* (10–100+ resumes) against one role in a single operation.
   - **Gap:** No `rank_candidate_pool(candidates: List[dict], jd: str, role_level: str) -> List[RankedCandidate]` method.

2. **No session-scoped candidate pool:** No notion of "the tenant's candidate pool for this session" or caching to avoid re-scoring the same CVs.
   - **Gap:** Session memory doesn't track candidate pool state; each ranking call must re-fetch and re-score.

---

## Session Memory & Conversation Persistence

### SessionMemory (`app/agents/session_memory.py`)

**Module Path:** `app/agents/session_memory.py`

##### Signature

```python
class SessionMemory:
    def __init__(self, session_id: str)
    
    def update_focus(self, focus: str) -> None
    def add_resource(self, resource_type: str, resource_id: str, name: str) -> None
    def set_state(self, state: str) -> None
    def record_action(self, action_id: str, description: str, status: str) -> None
    def increment_message_count(self) -> None
    def get_context(self) -> dict:
        """
        Returns:
        {
            "current_focus": str | None,
            "active_resources": {
                "resume": [{"id": str, "name": str, "added_at": str}],
                "position": [...],
                ...
            },
            "last_action": {"id": str, "description": str, "status": str, "timestamp": str},
            "conversation_state": "idle" | "processing" | "awaiting_confirmation",
            "metadata": {
                "started_at": str,
                "message_count": int,
                "focus_changes": list[{"from": str, "to": str, "timestamp": str}],
            }
        }
        """
    
    def to_json(self) -> str
    
    @classmethod
    def from_json(cls, session_id: str, json_str: str) -> SessionMemory
```

##### Current Capabilities (Verified)

- ✅ Tracks current focus (what the user is working on)
- ✅ Tracks active resources (resumes, positions, candidates)
- ✅ Records last action and status
- ✅ Tracks conversation state (idle, processing, awaiting_confirmation)
- ✅ Tracks metadata (start time, message count, focus changes)
- ✅ JSON serialization for persistence

##### Gaps for Front Door

1. **No role brief storage:** `active_resources` tracks resume/position, but not the *evolving role brief* from Stage 1 intake.
   - **Gap:** No `store_role_brief(brief: dict)` or `get_role_brief() -> dict`.

2. **No capability profile tracking:** No field to store the *finalized* capability profile from Stage 2.
   - **Gap:** No `store_capability_profile(profile: dict)` or `get_capability_profile() -> dict`.

3. **No ranking session state:** After ranking, we should cache results to avoid re-scoring if the recruiter asks to "show me the top 5 again" or "re-rank by experience."
   - **Gap:** No `store_ranking_results(results: list)` or cached ranking state.

---

### SessionMemoryManager (`app/agents/session_memory_manager.py`)

**Module Path:** `app/agents/session_memory_manager.py`

##### Signature

```python
class SessionMemoryManager:
    @staticmethod
    async def get_or_create(session_id: uuid.UUID, db: AsyncSession) -> SessionMemory:
        """Load from DB or create new."""
    
    @staticmethod
    async def save(session_id: uuid.UUID, memory: SessionMemory, db: AsyncSession) -> None:
        """Save to DB."""
    
    @staticmethod
    async def clear(session_id: uuid.UUID, db: AsyncSession) -> None:
        """Delete from DB."""
```

##### Current Capabilities (Verified)

- ✅ Loads session memory from `ChatSessionMemory` table (by session_id)
- ✅ Creates new memory if session doesn't exist
- ✅ Persists to database with timestamps
- ✅ Clears session memory on demand

##### No Gaps

The manager is sufficient for persistence; gaps are in the *content* of `SessionMemory` itself (see above).

---

### Chat API (`app/api/v1/chat.py`)

**Module Path:** `app/api/v1/chat.py`

##### Signature

```python
@router.post("/conversations", response_model=ConversationResponse, status_code=status.HTTP_201_CREATED)
async def create_conversation(
    request: ConversationCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Create a new conversation."""

@router.post("/conversations/{conversation_id}/messages", response_model=MessageResponse, status_code=status.HTTP_201_CREATED)
async def send_message(
    conversation_id: UUID,
    request: MessageCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Send a message in a conversation. Stores in Message table."""
```

##### Current Capabilities (Verified)

- ✅ Creates conversations (title, timestamps)
- ✅ Stores messages (content, role, metadata, timestamps)
- ✅ Retrieves conversation detail with all messages
- ✅ Proper authorization (user owns conversation/messages)

##### Gaps for Front Door

1. **No agent integration:** Chat API stores messages but doesn't invoke the recruiter agent or action executor.
   - **Gap:** No endpoint that calls `recruiter_agent.respond_with_persona()` and `action_executor.execute_actions()` as part of the chat flow.

2. **No session memory integration:** Message storage is decoupled from session memory; they're not synchronized.
   - **Gap:** No code path that loads session memory before invoking the agent, then saves it after the agent responds.

---

## Action Executor & Handler Dispatch

### ActionExecutor (`app/agents/action_executor.py`)

**Module Path:** `app/agents/action_executor.py`

##### Signature

```python
class ActionExecutor:
    @staticmethod
    async def execute_actions(
        actions: list[dict],
        user: User,
        db: AsyncSession,
        autonomous: bool = False,
        approved: bool = False,
    ) -> list[dict]:
        """
        Execute a list of actions and return results.
        
        Args:
            actions: List of action dicts with keys:
                - id: str
                - type: str ("clarify" | "analyze" | "rank" | "schedule" | "approve" | "send" | "plan" | "upload")
                - description: str
                - parameters: dict
                - approved: Optional[bool]
            user: User performing actions
            db: Database session
            autonomous: If True, execute A0/A1; if False, mark pending
            approved: If True, context carries approval for A2 actions
        
        Returns:
            Updated actions with status ("pending" | "completed" | "failed" | "blocked") and result
        """
```

##### Current Capabilities (Verified)

- ✅ Authority tier enforcement (A3 blocked, A2 requires approval, A0/A1 execute)
- ✅ Handler dispatch via `get_handler_for_action(action_type)`
- ✅ Idempotency support (checks `idempotency_key`)
- ✅ Comprehensive audit logging
- ✅ Error handling and transaction rollback
- ✅ Always-execute list for side-effect-free actions (e.g., `clarify`)

##### No Gaps

The executor is production-ready for A0/A1 actions (all front-door stages use only these).

---

### Action Handlers (`app/services/action_handlers.py`)

**Module Path:** `app/services/action_handlers.py`

Handlers implement `async def handle(action: dict, user: User, db: AsyncSession) -> dict`.

#### **A0 Handler: ClarifyActionHandler**

```python
class ClarifyActionHandler(ActionHandler):
    @staticmethod
    async def handle(action: dict, user: User, db: AsyncSession) -> dict:
        """
        Surface a clarifying question (no data changes).
        
        Parameters:
        {
            "question": str,
            "options": Optional[list[str]],  # Suggested answers (up to 6)
            "missing": Optional[list[str]],  # Missing fields
        }
        
        Returns:
        {
            "status": "completed",
            "result": {
                "needs_user_input": True,
                "question": str,
                "options": list[str],
                "missing": list[str],
            }
        }
        """
```

##### Current Capabilities (Verified)

- ✅ Surfaces questions with optional suggested answers
- ✅ Tracks missing fields for context
- ✅ Always executes (in _ALWAYS_EXECUTE list)

##### No Gaps

Sufficient for front-door interrogation.

---

#### **A0 Handler: AnalyzeActionHandler**

```python
class AnalyzeActionHandler(ActionHandler):
    @staticmethod
    async def handle(action: dict, user: User, db: AsyncSession) -> dict:
        """
        Trigger analysis (CV or JD) and queue task.
        
        Parameters:
        {
            "resume_id": str (uuid),
            "position_id": Optional[str] (uuid),
            "analysis_type": "cv_analysis" | "jd_analysis",
        }
        
        Returns:
        {
            "status": "completed",
            "result": {
                "analysis_id": str (uuid),
                "assessment_id": Optional[str],
                "analysis_type": str,
                "status": "assessment_started" | "needs_position",
                "initiated_at": str (iso8601),
            }
        }
        """
```

##### Current Capabilities (Verified)

- ✅ Validates resume exists and user owns it
- ✅ Creates Assessment record if position is provided
- ✅ Queues real assessment task (Celery: `run_assessment.delay()`)
- ✅ Returns analysis_id for tracking

##### Gaps for Front Door

1. **No capability profile analysis:** `analyze_action` triggers a full assessment (scoring a resume against a position). For front-door intake, we may need to analyze a *brief* or *partial profile* without a full position.
   - **Gap:** No action type for "analyze_role_brief" or "extract_capability_profile".

---

#### **A1 Handler: RankActionHandler**

```python
class RankActionHandler(ActionHandler):
    @staticmethod
    async def handle(action: dict, user: User, db: AsyncSession) -> dict:
        """
        Rank candidates against a position.
        
        Parameters:
        {
            "position_id": str (uuid),
            "candidate_ids": list[str] (up to 100 uuids),
            "criteria": "skill_match" | "experience" | "availability" | "overall",
        }
        
        Returns:
        {
            "status": "completed",
            "result": {
                "ranking_id": str (uuid),
                "position_id": str,
                "total_candidates": int,
                "scored_candidates": int,
                "rankings": list[
                    {
                        "rank": int,
                        "candidate_id": str,
                        "resume_id": Optional[str],
                        "score": int (0-100),
                        "criteria": str,
                        "score_source": "capability_assessment" | "semantic" | "no_resume",
                        "confidence": "high" | "medium" | "low",
                    }
                ],
                "ranked_at": str (iso8601),
            }
        }
        """
```

##### Current Capabilities (Verified)

- ✅ Validates position exists
- ✅ Scores each candidate using existing assessment (if available) or semantic match
- ✅ Sorts candidates by score (descending)
- ✅ Returns top 10 rankings
- ✅ Proper fallback for candidates without resumes (score = 0, visible in ranking)

##### Gaps for Front Door

1. **No capability-profile-based ranking:** `rank_action` requires a `position_id` to exist in the database. For early-stage front-door intake, we may want to rank candidates against a *temporary* or *draft* role profile that hasn't been saved as a Position yet.
   - **Gap:** No action type for "rank_against_profile" (using a dict profile instead of a Position ID).

---

## Recommended Minimal Build List

### New Files (Must Create)

1. **`backend/app/engines/jd_optimization.py`** (120–150 lines)
   - Implement `optimize_capability_profile(profile, constraints) -> dict`
   - Implement `identify_missing_in_profile(profile) -> List[str]`
   - Responsibilities:
     - Identify gaps in a profile (e.g., "no team size specified")
     - Surface consistency issues (e.g., "15+ years experience but junior seniority")
     - Suggest optimizations to widen candidate pool without sacrificing role fit

2. **`backend/app/agents/front_door_orchestrator.py`** (200–250 lines)
   - Implement `FrontDoorOrchestrator` class to manage the three-stage flow
   - Methods:
     - `stage_1_collect_role_brief(message: str) -> (actions, next_state)`
     - `stage_2_interrogate_until_profile(message: str) -> (actions, next_state, profile_or_none)`
     - `stage_3_rank_candidate_pool(profile: dict) -> (actions, rankings)`
   - Responsibilities:
     - Decide which stage the conversation is in
     - Orchestrate interrogation loop (ask, receive, validate, ask next)
     - Trigger ranking when profile is complete

3. **`backend/app/schemas/front_door.py`** (60–80 lines)
   - Define Pydantic models for:
     - `RoleBrief` (title, seniority, domain, team_size, budget_signal, urgency)
     - `CapabilityProfile` (extracted from JD or brief; minimal validated schema)
     - `IntakeProgress` (stage, percent_complete, missing_fields, next_question)

4. **`backend/app/api/v1/front_door.py`** (80–120 lines)
   - New endpoint: `POST /api/v1/front-door/chat/{session_id}`
     - Accept user message
     - Load session memory
     - Call recruiter agent (via orchestrator)
     - Execute actions
     - Save session memory
     - Return response + actions + progress
   - Responsibilities:
     - Bridge between chat API and agent/orchestrator
     - Session memory lifecycle (load, update, save)
     - Action execution and result collection

5. **`backend/tests/test_front_door_integration.py`** (150–200 lines)
   - Integration tests:
     - Test stage 1: collect role brief from messages
     - Test stage 2: interrogate for missing elements, build profile
     - Test stage 3: rank candidate pool
     - Test session memory persistence across turns
     - Test action executor integration with clarify/analyze/rank

### Modified Files (Extend Existing)

1. **`backend/app/agents/session_memory.py`**
   - Add fields to `SessionMemory.context`:
     - `"role_brief": dict | None` – the evolving role data
     - `"capability_profile": dict | None` – the finalized profile
     - `"ranking_results": dict | None` – cached ranking results (with timestamp)
     - `"intake_state": str` – e.g., "collecting_title", "collecting_seniority", "interrogating", "ranking"
   - Add methods:
     - `update_role_brief(brief: dict) -> None`
     - `update_capability_profile(profile: dict) -> None`
     - `update_ranking_cache(results: list) -> None`

2. **`backend/app/agents/recruiter_agent.py`**
   - Add method: `async def extract_role_brief_from_message(message: str) -> dict`
     - Calls Claude to extract structured role data from natural language
     - Returns `{"title": str, "seniority": str, ...}` or partial dict
   - Add method: `async def interrogate_for_missing(profile: dict) -> str`
     - Calls `jd_optimization.identify_missing_in_profile(profile)`
     - Phrases the gaps as natural-language questions

3. **`backend/app/engines/__init__.py`**
   - Export new `jd_optimization` module

4. **`backend/app/api/v1/__init__.py`**
   - Include new `front_door` router

### New Tests (Must Create)

1. **`backend/tests/test_jd_optimization.py`** (80–100 lines)
   - Test `optimize_capability_profile` with various profiles
   - Test `identify_missing_in_profile` for common gaps
   - Test optimization suggestions

2. **`backend/tests/test_front_door_orchestrator.py`** (120–150 lines)
   - Test stage transitions
   - Test interrogation loop termination
   - Test ranking trigger

---

## Gaps Summary

### Critical Gaps (Block Front Door)

| Gap | Location | Impact | Solution |
|-----|----------|--------|----------|
| No role brief → capability profile pipeline | Recruiter Agent | Can't convert natural language to structured profile | Implement `FrontDoorOrchestrator.stage_1_*` and `extract_role_brief_from_message` |
| No interrogation loop for missing profile elements | JD Optimization (new) | Can't ask recruiter for missing data progressively | Implement `identify_missing_in_profile` |
| No session-scoped profile/brief storage | Session Memory | Profile is lost between messages | Add `role_brief` and `capability_profile` to `SessionMemory.context` |
| No front-door chat endpoint | API | No way to invoke the flow from UI | Implement `POST /api/v1/front-door/chat/{session_id}` |
| No orchestrator to manage three-stage flow | App Layer | No state machine for intake/interrogation/ranking | Implement `FrontDoorOrchestrator` class |
| No bulk ranking against temporary profile | Matching Stack | Can only rank against saved Position (database) | Implement `rank_against_profile` variant in `RankActionHandler` or new `rank_draft_profile` action type |

### Minor Gaps (Enhancements)

| Gap | Location | Impact | Solution |
|-----|----------|--------|----------|
| No real-time JD analysis as brief builds | JD Simulation Engine | Can't show recruiter quality score mid-intake | Implement `simulate_jd` calls during interrogation (not blocking) |
| No candidate pool caching | Session Memory | Re-scores same CVs on each ranking query | Add `ranking_results` with timestamp to `SessionMemory.context` |
| No drift detection for evolving profiles | JD Evolution | Can't track how recruiter's requirements change mid-session | Store multiple profile versions in session memory and call `analyze_evolution` |

---

## Execution Flow (End-to-End)

```
User → Chat API POST /front-door/chat/{session_id}
  ↓
Load SessionMemory + intake state
  ↓
Call RecruiterAgent.respond_with_persona(message)
  ├─ Extract role brief (if stage 1)
  ├─ Identify missing (if stage 2)
  └─ Emit clarify/analyze/rank actions
  ↓
Call ActionExecutor.execute_actions()
  ├─ ClarifyActionHandler → surface question
  ├─ AnalyzeActionHandler → trigger assessment
  └─ RankActionHandler → score candidates
  ↓
Call FrontDoorOrchestrator to decide next state
  ├─ Advance to next interrogation Q?
  ├─ Finalize profile?
  └─ Trigger ranking?
  ↓
Update + save SessionMemory
  ↓
Return {response, actions, progress_state} to UI
```

---

## Validation Checklist

- ✅ **JD Evolution:** Verified `analyze_evolution(versions) -> dict` and `detect_drift(versions) -> dict` signatures
- ✅ **JD Simulation Engine:** Verified `simulate_jd(request) -> JDSimulationResult` and all `_analyze_*` methods
- ✅ **Semantic Matching:** Verified `semantic_score(resume_text, jd_text) -> dict` determinism
- ✅ **Enhanced Matcher:** Verified `match_with_components(candidate_profile, job_description, role_level) -> MatchResult`
- ✅ **Session Memory:** Verified `SessionMemory` and `SessionMemoryManager` signatures
- ✅ **Chat API:** Verified `create_conversation` and `send_message` endpoints
- ✅ **Action Executor:** Verified authority tier enforcement and handler dispatch
- ✅ **Action Handlers:** Verified `ClarifyActionHandler`, `AnalyzeActionHandler`, `RankActionHandler` signatures
- ✅ **Recruiter Agent:** Verified `respond_with_persona` returns correct dict shape
- ✅ **Intake Engine:** Verified `analyze_jd(jd_text) -> dict` structure

---

## Conclusion

The Phase 1 Associate front door can be built using existing machinery for the core operations (parsing, matching, session persistence). The critical additions are:

1. **JD Optimization Service** to identify gaps in profiles and suggest improvements
2. **Front Door Orchestrator** to manage the three-stage conversational flow
3. **Extended Session Memory** to persist role briefs and capability profiles
4. **Chat API Integration** layer to wire the agent and action executor into the message flow

All new code routes side effects through **A0/A1 actions only** (clarify, analyze, rank, plan, upload), respecting the authority tier framework. No modifications to existing production files are required.

**Estimated implementation:** ~1,000–1,200 lines of new code + ~200 lines of minor extensions to 3 existing files, plus 150–250 lines of integration tests.
