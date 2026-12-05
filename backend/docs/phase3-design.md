# Phase 3 Design: Outcome Calibration, Tenant Scoping, Rescue Wiring, Session Persistence

**Tier**: T1 (Design-only. Code implementation in Phase 3 development.)

**Authored**: 2026-12-05  
**Status**: Ready for Rez Approval (Workstreams 1–3; Workstream 4 recommendation)

---

## Executive Summary

Phase 3 extends Phase 2's autonomous ranking to close the feedback loop. Four interconnected workstreams:

1. **Outcome Calibration**: Learn from hiring outcomes—record family scores at rank time, compute per-family predictive value, adjust winner weights, track bias/impact.
2. **Tenant-Scoped Pools**: Replace global 100-resume fetch with scoped candidate pools (requires schema change + migration).
3. **Rescue Wiring**: Emit `rescue_scan` actions conversationally after ranking (smallest change, biggest impact).
4. **Session Persistence**: Move front-door session state from in-memory to DB (decision pending user confirmation).

---

## Workstream 1: Outcome Calibration

### Headline
Winner signals must learn from real hiring outcomes. Record (candidate, winner family scores, outcome) tuples at rank time; build learning on top of existing `MetricsCollector` and `LearningPipeline` services; never build a parallel system.

### Current State
- **Winner Extraction** (`app/engines/winner_extraction.py`): Scores 5 families (delivered_outcomes, trajectory, ownership, learning_velocity, consistency) with equal 0.2 weights.
- **Metrics Collection** (`app/services/metrics_collector.py`): Calculates daily precision/recall/F1 by comparing `Assessment.capability_score >= 60` vs `HiringOutcome.hiring_decision == hired`.
- **Learning Pipeline** (`app/services/learning_pipeline.py`): Runs nightly, identifies patterns, recommends threshold adjustments; stores evolution in `CognitiveEvolutionLog`.
- **Data Models**: `HiringOutcome` (candidate, position, decision, performance_rating), `CognitiveState` (gate_thresholds, decision_weights, known_biases).

### Design

#### 1a. Record Winner Scores at Rank Time
**New table**: `winner_family_assessments`
```sql
CREATE TABLE winner_family_assessments (
  id UUID PRIMARY KEY,
  assessment_id UUID UNIQUE NOT NULL REFERENCES assessments,
  candidate_id UUID NOT NULL REFERENCES users,
  resume_id UUID NOT NULL REFERENCES resumes,
  delivered_outcomes_score FLOAT,
  trajectory_score FLOAT,
  ownership_score FLOAT,
  learning_velocity_score FLOAT,
  consistency_score FLOAT,
  overall_score FLOAT NOT NULL,
  risk_flags TEXT[],
  recorded_at TIMESTAMP NOT NULL,
  FOREIGN KEY (assessment_id) REFERENCES assessments
);
```

**Where to record**: 
- In `RankActionHandler._rank_by_profile()` (line ~809–835 in `app/services/action_handlers.py`):
  - After `compute_winner_signals()` succeeds, persist the five family scores, overall, and risk flags.
  - Link to the Assessment that will be created downstream (or store assessment_id=null, link on match later).

**Why**: Decouples winner signal capture from outcome recording; enables batch learning even if Assessment records are delayed.

#### 1b. Build Per-Family Predictive Value
**Extension to `MetricsCollector`**: Add method `compute_family_predictiveness()`:
```python
async def compute_family_predictiveness(
    self, 
    target_date: date,
    family_name: str = "delivered_outcomes"  # or trajectory, ownership, etc.
) -> dict:
    """
    For each family, compute: mean score (hired) vs mean score (rejected).
    
    Returns:
    {
      "family": "delivered_outcomes",
      "hired_avg": 0.72,
      "rejected_avg": 0.31,
      "delta": 0.41,
      "predictiveness": 0.41 / 1.0  # normalize by max possible
    }
    """
    # Query winner_family_assessments + hiring_outcomes for target_date
    # Group by outcome (hired vs rejected)
    # Compute mean per family
```

**Why**: Measure signal quality; identify which families actually predict success. Informs weight adjustment.

#### 1c. Adjust Weights Within Bounds
**Extension to `LearningPipeline._retrain_model()`**:
- After computing family predictiveness for all 5 families, update `CognitiveState.decision_weights`:
  ```python
  decision_weights = {
    "delivered_outcomes": 0.25,  # was 0.2, predictiveness 0.41 → boost
    "trajectory": 0.15,          # was 0.2, predictiveness 0.12 → reduce
    # ... etc
  }
  ```
- **Hard bounds**: each weight in [0.05, 0.40]; sum = 1.0.
- **Gradual adjustment**: never move weight > 0.05 per cycle; prevents wild swings from noise.
- Log each change to `CognitiveEvolutionLog` with before/after and predictiveness rationale.

#### 1d. Audit Trail & Adverse-Impact Monitoring
**New fields in `CognitiveEvolutionLog`**:
- `weight_changes: dict` — per-family before/after.
- `predictiveness_data: dict` — hired_avg, rejected_avg, delta per family.
- `sample_size: int` — # outcomes used in computation.

**Adverse-Impact Check** (new method `check_adverse_impact()`):
- After weight adjustment, query `HiringOutcome` for protected attributes (inferred from biometrics model, if available).
- Compute hire rate by demographic group.
- If any group's rate drops > 10% below baseline, **flag but never auto-reject**:
  ```python
  flags = check_adverse_impact(outcomes, demographic_field="inferred_gender")
  if flags:
    evolution_log.bias_signals = flags
    logger.warning(f"Adverse impact detected: {flags}")
    # Still commit weight change, but log the concern
  ```

### Diagnosis: test_learning_phase1.py Failures

**Symptom**: 5 metrics/pipeline tests fail **standalone** but **pass in Phase 1 full suite**.

**Root Cause Analysis**:
1. **Fixture scope**: `test_db` fixture creates ephemeral PostgreSQL test DB (lines 40–128). If fixture is `function` scope, each test gets fresh DB.
2. **Shared state**: BUT `_orchestrators` dict in `front_door.py` (line 52–53) is **module-level, not function-local**—persists across tests.
3. **Ordering dependency**: Standalone run vs full suite may execute tests in different order. Full suite might be initializing shared state that isolation tests don't.
4. **Solution**: 
   - Verify `test_db` fixture is `function` scope (or add explicit cleanup).
   - Add a fixture cleanup hook that clears `_orchestrators` after each test.
   - Or: move `_orchestrators` into a class-based session store (Workstream 4 would solve this).

**Tests to fix** (in `tests/test_learning_phase1.py`):
- `test_metrics_collector_calculates_tp_tn_fp_fn`: Ensure fresh DB, no cross-contamination.
- `test_metrics_collector_role_breakdown`: Same.
- `test_learning_pipeline_runs_all_steps`: Verify fixture cleanup.
- `test_learning_pipeline_updates_cognitive_state`: Same.
- `test_end_to_end_learning_cycle`: Same.

**Recommended fix**: Add autouse fixture in `tests/conftest.py`:
```python
@pytest.fixture(autouse=True)
def clear_session_state():
    """Clear module-level session state between tests."""
    from app.api.v1 import front_door
    front_door._orchestrators.clear()
    yield
```

### Files Touched
- `app/models/learning_metrics.py`: Add `winner_family_assessments` table (via alembic migration).
- `app/services/metrics_collector.py`: Add `compute_family_predictiveness()`.
- `app/services/learning_pipeline.py`: Extend `_retrain_model()` for family-based weight adjustment; add `check_adverse_impact()`.
- `app/services/action_handlers.py`: In `RankActionHandler._rank_by_profile()`, after line 831 (winner_signals computed), call new method to persist scores.
- `app/engines/winner_extraction.py`: No changes (design builds on top).
- `tests/conftest.py`: Add autouse fixture to clear session state.
- `tests/test_learning_phase1.py`: Update assertions if adverse-impact monitoring changes metric semantics.
- Database migration: Create `winner_family_assessments` table.

### Tests (Release-Gate)
- **test_winner_scores_recorded**: Assert `winner_family_assessments` row created after ranking.
- **test_family_predictiveness_computation**: Assert per-family deltas computed correctly.
- **test_weight_adjustment_within_bounds**: Assert new weights sum to 1.0 and are in [0.05, 0.40].
- **test_adverse_impact_detection**: Assert flag raised when hire rate gap > 10%.
- **test_learning_pipeline_isolation**: Assert `test_learning_phase1.py` tests pass standalone (Workstream 1 fix).

### Risks
- **Weight instability**: Small sample sizes (< 30 outcomes/day) can cause wild swings. *Mitigation*: enforce gradual adjustment (max 0.05/cycle) and require >= 10 samples per family.
- **Data quality**: Winner extraction may fail for some resumes; `winner_family_assessments` rows may be incomplete. *Mitigation*: backfill with defaults if null.
- **Cascading failures**: If `_retrain_model()` exception happens, learning halts. *Mitigation*: wrap in try/except; log but don't raise.

### Build Order
1. **Create migration** for `winner_family_assessments`.
2. **Implement family predictiveness** in `MetricsCollector`.
3. **Extend weight adjustment** in `LearningPipeline`.
4. **Wire score recording** in `RankActionHandler._rank_by_profile()`.
5. **Add adverse-impact check**.
6. **Diagnose and fix** `test_learning_phase1.py` isolation failures.
7. **Write tests** (release-gate style).

---

## Workstream 2: Tenant-Scoped Candidate Pools

### Headline
`RankActionHandler._rank_by_profile()` currently fetches **100 most recent resumes globally** (line 741–747). Design the smallest correct association so candidates are scoped to tenant, with migration and backfill.

### Current State
- **Line 741–747** (`app/services/action_handlers.py`):
  ```python
  else:
    # Fetch tenant's candidate pool (cap 100)
    # Assumes user has a company_id; get all resumes from that company's users
    # For now, simplified: get most recent 100 resumes in DB
    resumes_to_score = (
        await db.scalars(
            select(Resume)
            .order_by(Resume.created_at.desc())
            .limit(100)
        )
    ).all()
  ```
- **Problem**: No scoping. Comment says "assumes" but doesn't enforce. Candidates from all companies rank together.
- **Data**: `Resume.user_id` → `User.company_id` exists; use it.

### Design

#### 2a. Association Model: Candidate Pool Membership
**Option A (Chosen)**: Implicit via `User.company_id` + `Resume.user_id`.
- Resume belongs to candidate (via `resume.user_id`).
- Candidate belongs to company (via `user.company_id`).
- Recruiter acts within a company (via `recruiter.company_id`).
- Pool = all resumes from users in recruiter's company.

**Why**: No new table. Single source of truth: company ownership.

**New constraint** (in `User` model if not present):
```python
company_id: Mapped[UUID] = mapped_column(
    PG_UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False
)
```
Verify this exists; if nullable, migration required.

#### 2b. Query Change in `_rank_by_profile()`
**Before**:
```python
resumes_to_score = (
    await db.scalars(
        select(Resume)
        .order_by(Resume.created_at.desc())
        .limit(100)
    )
).all()
```

**After**:
```python
# Get recruiter's company_id
recruiter_user = await db.get(User, user_id)
if not recruiter_user or not recruiter_user.company_id:
    raise ValueError("User must belong to a company to rank candidates")

company_id = recruiter_user.company_id

# Fetch resumes from company's users (cap 100)
resumes_to_score = (
    await db.scalars(
        select(Resume)
        .join(User, Resume.user_id == User.id)
        .where(User.company_id == company_id)
        .order_by(Resume.created_at.desc())
        .limit(100)
    )
).all()
```

**Why**: Explicit join ensures only company's resumes are scored.

#### 2c. Migration & Backfill

**Data state**: Most existing `User` records may have `company_id = null`.

**Migration steps**:
1. **Pre-migration check**: Identify users with `company_id = null`.
   - For each, infer company from role context or recruiter who uploaded their resume.
   - Or: bulk-assign to a "default" company if inference fails.

2. **Add constraint**:
   ```sql
   ALTER TABLE users ADD CONSTRAINT users_company_id_not_null CHECK (company_id IS NOT NULL);
   ```
   Requires all users to have a company.

3. **Backfill strategy**:
   - Existing tests: mock `company_id` in test fixtures (already done in `tests/test_learning_phase1.py` lines 136–145).
   - Production data: TBD based on existing schema; coordinate with Rez.

#### 2d. Rescue Scan Pool Selector (Future-Proofing)
`RescueScanActionParams.pool_selector` (line 228 in `action_handlers.py`) already supports:
```python
pool_selector: Optional[dict] = Field(
    None,
    description='Pool selector e.g., {"type": "tenant_pool"} or {"type": "resume_ids", "ids": [...]}'
)
```

**Design reserves this for future multi-pool scenarios** (e.g., per-department pools, per-recruiter). For Phase 3, all ranking uses tenant pool implicitly.

### Files Touched
- `app/models/user.py`: Verify `company_id` is non-nullable (or add migration).
- `app/services/action_handlers.py`: Update `_rank_by_profile()` lines 741–747.
- `app/services/action_handlers.py`: Update `RankActionHandler.rescue_scan()` lines 1053–1059 similarly.
- Database migration: Backfill `user.company_id` and add NOT NULL constraint.

### Tests (Release-Gate)
- **test_rank_respects_tenant_scope**: Create 2 companies with different candidates; rank in each; verify no cross-company leakage.
- **test_rescue_scan_respects_tenant_scope**: Same for rescue scan.
- **test_rank_no_candidates_in_company**: Rank when company pool is empty; verify graceful behavior (empty results, no error).

### Risks
- **Existing data**: Null `company_id` may break existing tests. *Mitigation*: backfill in migration; update test fixtures.
- **Multi-tenant confusion**: If a recruiter belongs to multiple companies, which one? *Mitigation*: clarify auth model; each user has one `company_id` (enforced by constraint).
- **Performance**: JOIN on User may add latency. *Mitigation*: add index on `(user.company_id, resume.created_at)`.

### Build Order
1. **Verify** `User.company_id` model and constraint.
2. **Write migration** for backfill + constraint.
3. **Update query** in `_rank_by_profile()` and `rescue_scan()`.
4. **Add index** for performance.
5. **Write tests**.

---

## Workstream 3: Rescue in the Front Door

### Headline
Wire `rescue_scan` action emission into the front-door conversation. After ranking completes, check if recruiter asks to review rejected candidates; emit and execute `rescue_scan` conversationally.

### Current State
- **Rescue Scan Engine** (`app/services/action_handlers.py` lines 1038–1150): Scores below-shortlist candidates; identifies those with high winner signals despite low semantic match.
- **Front Door Orchestrator** (`app/agents/front_door_orchestrator.py`): Manages 3 stages (intake, interrogation, ranking); emits actions.
- **Front Door API** (`app/api/v1/front_door.py` lines 56–96): `_execute_autonomous_actions()` runs A0/A1 actions inline; A2+ stay emitted-only.
- **Rescue Scan is A1**: Classified in `app/agents/authority.py` as "autonomous query" tier.

### Design

#### 3a. Stage 3 Extension: Emit Rescue Scan Post-Ranking
**Current behavior** (`front_door_orchestrator.py` lines 159–185):
```python
def stage_3_rank_candidate_pool(self, profile: CapabilityProfile):
    actions.append({
        "id": str(uuid.uuid4()),
        "type": "rank",
        ...
    })
    return actions, rankings
```

**New behavior**:
```python
def stage_3_rank_candidate_pool(self, profile: CapabilityProfile):
    actions = []
    
    # 1. Emit rank action
    actions.append({
        "id": str(uuid.uuid4()),
        "type": "rank",
        "description": "Rank candidate pool against capability profile",
        "parameters": {
            "capability_profile": profile.model_dump(),
            "ranking_criteria": "overall",
        },
    })
    
    # 2. Emit rescue_scan action (A1: autonomous)
    # This runs AFTER rank completes
    actions.append({
        "id": str(uuid.uuid4()),
        "type": "rescue_scan",
        "description": "Identify candidates below shortlist with strong winner signals",
        "parameters": {
            "capability_profile": profile.model_dump(),
            "shortlist_size": 5,
            "threshold": 0.75,  # winner overall score threshold
        },
    })
    
    self.current_stage = "ranking"
    return actions, []
```

**Why emit as separate action**: Allows orchestrator to remain stateless re: ranking results. Front-door API orchestrates: execute rank, check results, then execute rescue_scan if applicable.

#### 3b. Front-Door API: Execute Rescue Scan After Rank
**Current flow** (`front_door.py` lines 150–200, simplified):
```python
orch = _orchestrators[session_id]

if orch.current_stage == "intake":
    actions, next_stage = await orch.stage_1_collect_role_brief(user_message, recruiter_agent)
elif orch.current_stage == "interrogation":
    actions, next_stage, profile = await orch.stage_2_interrogate_until_profile(user_message)
elif orch.current_stage == "ranking":
    # Execute actions (rank)
    actions = await _execute_autonomous_actions(actions, user, db)
    # TODO: Check if rescue_scan should run
```

**New logic** (in front_door.py):
```python
elif orch.current_stage == "ranking":
    # Stage 1: Execute rank action
    actions = await _execute_autonomous_actions(actions, user, db)
    
    # Stage 2: Check rank results for rescue_scan applicability
    # If rank succeeded and returned candidates, emit rescue_scan
    rank_action = next((a for a in actions if a.get("type") == "rank"), None)
    if rank_action and rank_action.get("status") == "completed":
        rank_result = rank_action.get("result", {})
        scored_candidates = rank_result.get("scored_candidates", 0)
        
        if scored_candidates >= 10:  # Only if enough candidates ranked
            # Emit rescue_scan
            rescue_action = {
                "id": str(uuid.uuid4()),
                "type": "rescue_scan",
                "description": "Identify rescue candidates",
                "parameters": {
                    "capability_profile": orch.capability_profile.model_dump() if orch.capability_profile else {},
                    "shortlist_size": 5,
                    "threshold": 0.75,
                },
            }
            
            # Execute rescue_scan (A1: autonomous)
            rescue_result = await _execute_autonomous_actions([rescue_action], user, db)
            if rescue_result:
                actions.append(rescue_result[0])
```

**Why inline execution**: Rescue scan is A1 (autonomous query); safe to run immediately. Recruiter sees both rank + rescue results in single response.

#### 3c. Conversational Integration
**What the recruiter sees**:
1. Rank results: "Top 5 candidates: [names, scores]"
2. Rescue results: "Found 2 strong candidates below the cut: [names, scores, reason for rescue]"

**Conversational flow** (in recruiter agent response text):
```
Rank results show 5 candidates above the cutoff.
Let me also check for any strong candidates we might have missed...
Found 2 rescue candidates with exceptional winner signals:
- Jane Doe (ranked #12): Strong trajectory and delivery outcomes
- Bob Smith (ranked #18): Recovery from adversity + learning velocity
Would you like to review these candidates?
```

**No new conversation turn needed**: Rescue results fold into ranking response.

### Files Touched
- `app/agents/front_door_orchestrator.py`: Extend `stage_3_rank_candidate_pool()` to emit `rescue_scan` action.
- `app/api/v1/front_door.py`: Update ranking stage handler to execute rescue_scan post-rank.
- `app/agents/recruiter_agent.py`: Extend response generation to summarize rescue results.
- `app/services/action_handlers.py`: No changes (rescue_scan handler already exists).

### Tests (Release-Gate)
- **test_rescue_scan_emitted_after_rank**: Assert `rescue_scan` action emitted after rank completes.
- **test_rescue_scan_executed_autonomously**: Assert rescue_scan results included in front-door response.
- **test_rescue_candidate_conversational_summary**: Assert conversational text summarizes rescue findings.
- **test_no_rescue_if_insufficient_candidates**: Assert rescue_scan not emitted if < 10 candidates ranked.

### Risks
- **Latency**: Rank + rescue_scan in one response could be slow if pool is large. *Mitigation*: cap pool size to 100 (already done); rescue_scan runs against sorted ranked list (fast).
- **False positives**: Rescue scan might resurrect genuinely poor candidates. *Mitigation*: threshold (0.75) is strict; flag reason so recruiter can override.

### Build Order
1. **Extend orchestrator** to emit rescue_scan action.
2. **Update front-door API** to execute post-rank.
3. **Integrate conversational response**.
4. **Write tests**.

---

## Workstream 4: Front-Door Session Persistence

### Headline
Front-door sessions are currently in-process `_orchestrators` dict (lost on restart, single-instance only). Recommend persisting to DB; defer decision to user confirmation.

### Current State
- **Line 52–53** (`app/api/v1/front_door.py`):
  ```python
  _orchestrators: dict[str, FrontDoorOrchestrator] = {}
  ```
- **Limitations**:
  - Lost on server restart.
  - Not shared across multiple instances (affects horizontal scaling).
  - No audit trail of conversation flow.

### Design: Two Options

#### Option A: Persist to DB (Recommended for Phase 3+)
**New table**: `front_door_sessions`
```sql
CREATE TABLE front_door_sessions (
  id UUID PRIMARY KEY,
  recruiter_id UUID NOT NULL REFERENCES users,
  company_id UUID NOT NULL REFERENCES companies,
  current_stage VARCHAR(50),
  role_brief JSONB,
  capability_profile JSONB,
  interrogation_history JSONB,  -- [{question, answer}]
  elicited_fields TEXT[],
  pending_gap VARCHAR(255),
  created_at TIMESTAMP,
  updated_at TIMESTAMP,
  completed_at TIMESTAMP
);
```

**Changes**:
- Replace `_orchestrators` dict with:
  ```python
  async def get_or_create_session(session_id: str, user: User, db: AsyncSession):
      stmt = select(FrontDoorSession).where(FrontDoorSession.id == UUID(session_id))
      session = await db.execute(stmt)
      if not session:
          session = FrontDoorSession(
              id=session_id,
              recruiter_id=user.id,
              company_id=user.company_id,
              current_stage="intake"
          )
          db.add(session)
          await db.flush()
      return session
  ```

- Serialize/deserialize orchestrator state to/from DB:
  ```python
  def to_dict(self) -> dict:
      return {
          "current_stage": self.current_stage,
          "role_brief": self.role_brief.model_dump() if self.role_brief else None,
          "capability_profile": self.capability_profile.model_dump() if self.capability_profile else None,
          "interrogation_answers": self.interrogation_answers,
          "elicited_fields": list(self.elicited_fields),
          "pending_gap": self.pending_gap,
      }
  
  @classmethod
  def from_dict(cls, data: dict):
      orch = cls()
      orch.current_stage = data.get("current_stage", "intake")
      if data.get("role_brief"):
          orch.role_brief = RoleBrief(**data["role_brief"])
      # ... etc
      return orch
  ```

**Benefits**:
- Survives server restart.
- Scales to multiple instances.
- Audit trail for compliance.
- Enables session resume after network failure.

**Costs**:
- Adds DB writes on every turn (but acceptable; non-blocking).
- Requires serialization/deserialization boilerplate.
- Schema evolution complexity as front-door flow changes.

#### Option B: Keep In-Memory (Minimal)
**Keep as-is**: No persistence. Accept limitations (restart-loss, single-instance).

**Trigger to revisit**: When operational requirement (multi-instance deployment, session recovery) becomes critical.

### Recommendation
**Persist to DB now** (Option A). Rationale:
- Phase 3 is pushing system toward production readiness.
- Serialization cost is low (one JSONB column per turn).
- Audit trail and recovery are operational requirements for a recruiting tool.
- Deferring creates tech debt that compounds.

**If user opts to defer**: Document trigger ("defer until multi-instance deployment requirement") and schedule review for Phase 4.

### Files (If Proceeding)
- `app/models/front_door_session.py`: New model.
- `app/api/v1/front_door.py`: Replace dict with DB lookups.
- `app/agents/front_door_orchestrator.py`: Add `to_dict()`, `from_dict()` methods.
- Database migration: Create `front_door_sessions` table.

---

## Cross-Workstream Dependency Graph

```
Workstream 1 (Outcome Calibration)
  ├─ Records winner scores at rank time (uses W3 ranking)
  └─ Learns weights for W3 future rankings
  
Workstream 2 (Tenant Scoping)
  ├─ Scopes pool for W3 ranking
  └─ Scopes outcomes for W1 learning
  
Workstream 3 (Rescue Wiring)
  ├─ Uses W2 scoped pool
  ├─ Uses W1 winner signals
  ├─ Emits from W4 session
  └─ Records outcomes for W1 learning
  
Workstream 4 (Session Persistence)
  └─ Persists state across W3 interactions
```

**Build order**:
1. **W2** (Tenant scoping) — foundational; enables all others to operate correctly.
2. **W1** (Outcome calibration) — independent; can run in parallel with W2.
3. **W3** (Rescue wiring) — depends on W2 (pool) and W1 (scores); do last.
4. **W4** (Session persistence) — optional; can proceed in parallel or Phase 4.

---

## Release-Gate Tests

All tests follow "Phase 2 E3 release-gate" pattern: focused, deterministic, DB-based.

### Workstream 1
- `test_winner_scores_recorded` — scores persisted after ranking.
- `test_family_predictiveness_computation` — per-family deltas computed.
- `test_weight_adjustment_bounds` — new weights valid.
- `test_adverse_impact_detection` — flags raised correctly.
- `test_learning_phase1_isolation` — W1 fix resolves test failures.

### Workstream 2
- `test_rank_respects_tenant_scope` — no cross-company leakage.
- `test_rescue_respects_tenant_scope` — rescue scan scoped correctly.
- `test_empty_company_pool` — graceful behavior.

### Workstream 3
- `test_rescue_scan_emitted_post_rank` — action emitted.
- `test_rescue_scan_executed_autonomously` — results in response.
- `test_rescue_conversational_summary` — text generated.
- `test_rescue_threshold_applied` — only high-score candidates rescued.

### Workstream 4 (If DB Persistence Chosen)
- `test_session_persists_across_turns` — state recovered from DB.
- `test_session_survives_restart` — new instance reads old session.
- `test_session_serialization_roundtrip` — to_dict/from_dict symmetry.

---

## Unknowns & Open Questions

1. **W1 — Adverse-impact monitoring**: Who provides demographic data? Inferred from biometrics model? Explicit user input? TBD with data/privacy team.

2. **W2 — Existing data backfill**: Strategy for migrating null `company_id` values. Coordinate with Rez.

3. **W3 — Rescue threshold**: Is 0.75 winner overall score the right cutoff? Recommend A/B test after initial tuning.

4. **W4 — Decision**: User confirmation needed on DB persistence vs deferral.

---

## Checklist for Rez Approval

- [ ] W1 outcome calibration design accepted.
- [ ] W1 test isolation fix approach approved.
- [ ] W2 tenant scoping & schema change approved (non-trivial).
- [ ] W2 backfill strategy confirmed.
- [ ] W3 rescue wiring conversational integration approved.
- [ ] W4 session persistence decision: Persist now? Or defer?
- [ ] Timeline: When can Phase 3 development begin?

---

## Success Criteria

**Phase 3 complete when**:
1. Outcome calibration loop closed: winner scores recorded, families calibrated, weights adjusted.
2. Tenant scoping enforced: no cross-company data leakage.
3. Rescue conversation integrated: recruiters see rescue results inline.
4. (If opted) Sessions persist and survive restarts.
5. All release-gate tests pass.
6. Zero adverse-impact flags in production (or logged + investigated).

