"""Front door orchestrator: manages three-stage conversational intake flow."""
from typing import Any, List, Optional, Tuple
import uuid

from app.engines.jd_optimization import identify_missing_in_profile, gap_to_question
from app.schemas.front_door import RoleBrief, CapabilityProfile, IntakeProgress


class FrontDoorOrchestrator:
    """State machine managing intake → interrogation → ranking flow."""

    # Fixed field universe: all fields from RoleBrief and CapabilityProfile for monotonic progress
    FIXED_FIELD_UNIVERSE = {
        # RoleBrief fields (Stage 1)
        "title",
        "seniority",
        "domain",
        "team_size",
        "budget_signal",
        "urgency",
        # CapabilityProfile fields (Stage 2 and beyond)
        "experience_years",
        "work_location",
        "required_capabilities",
        "nice_to_have_capabilities",
        "hard_constraints",
        "disqualifiers",
    }

    def __init__(self):
        """Initialize orchestrator in stage 1 (intake)."""
        self.current_stage = "intake"  # intake, interrogation, ranking, complete
        self.role_brief: Optional[RoleBrief] = None
        self.capability_profile: Optional[CapabilityProfile] = None
        self.interrogation_questions_asked: List[str] = []
        self.interrogation_answers: dict[str, str] = {}
        self.session_id = str(uuid.uuid4())
        self.max_progress_seen = 0  # Track highest percent for monotonicity
        self.elicited_fields: set[str] = set()  # Fields that have been asked + answered
        self.pending_gap: Optional[str] = None  # Gap currently being asked (before answer arrives)
    
    async def stage_1_collect_role_brief(
        self, message: str, recruiter_agent=None
    ) -> Tuple[List[dict[str, Any]], str]:
        """
        Stage 1: Conversational collection of role brief.

        Returns: (actions, next_stage)
        - actions: list of action dicts (type="clarify" if need clarification)
        - next_stage: "intake" if more data needed, "interrogation" if brief complete
        """
        actions = []

        # Extract info from message using recruiter agent if available
        if recruiter_agent:
            extracted = await recruiter_agent.extract_role_brief_from_message(message)
        else:
            # Fallback: minimal extraction
            extracted = {"title": message[:50].strip() if len(message) > 0 else "Professional"}

        # Tolerate partial extraction: merge extracted fields into existing role_brief state.
        # Fields once set are never lost; only None/missing values trigger clarification.
        if self.role_brief:
            # Merge new extracted fields into existing brief, keeping existing values if not newly extracted
            brief_dict = self.role_brief.model_dump(exclude_unset=True)
            brief_dict.update({k: v for k, v in extracted.items() if v is not None})
            # Only construct RoleBrief if we have a title (required field)
            if brief_dict.get("title"):
                self.role_brief = RoleBrief(**brief_dict)
            # else: keep existing role_brief unchanged, will ask for clarification below
        else:
            # First turn: only construct role brief if extraction has title
            if extracted.get("title"):
                self.role_brief = RoleBrief(**{k: v for k, v in extracted.items() if v is not None})
            else:
                # No title extracted and no existing brief: stay in intake, ask for role
                self.role_brief = None

        # Check what's missing
        # If role_brief is None (no title collected yet), that's the first gap
        if self.role_brief:
            gaps = self._get_stage_1_gaps(self.role_brief)
        else:
            gaps = ["title"]

        if gaps:
            # Emit clarify action for first missing field
            actions.append({
                "id": str(uuid.uuid4()),
                "type": "clarify",
                "description": "Clarify role context",
                "parameters": {
                    "question": gaps[0],
                    "options": self._get_clarify_options(gaps[0]),
                    "missing": gaps,
                },
            })
            next_stage = "intake"
        else:
            # All required fields collected
            next_stage = "interrogation"

        return actions, next_stage
    
    async def stage_2_interrogate_until_profile(
        self, message: str
    ) -> Tuple[List[dict[str, Any]], str, Optional[CapabilityProfile]]:
        """
        Stage 2: Interrogation loop to build capability profile.

        Returns: (actions, next_stage, profile_or_none)
        - profile_or_none: CapabilityProfile if profile is now complete, else None
        """
        actions = []
        profile = None

        # If there was a pending gap from the previous turn, mark it as elicited
        # (the current message is the answer to that gap)
        if self.pending_gap is not None:
            self.elicited_fields.add(self.pending_gap)
            self.pending_gap = None

        # Record the answer
        self.interrogation_answers[f"q{len(self.interrogation_answers)}"] = message

        # Build profile from role_brief + accumulated answers
        if self.role_brief:
            profile = await self._build_profile_from_brief_and_answers()
            self.capability_profile = profile

        # Check what's still missing (pass elicited_fields to skip empty-but-asked gaps)
        gaps = identify_missing_in_profile(
            profile.model_dump() if profile else {},
            elicited_fields=self.elicited_fields,
        )

        if gaps:
            # Set pending_gap before emitting clarify action
            self.pending_gap = gaps[0]
            # Emit clarify action for next gap, converting field name to human-readable question
            question_text = gap_to_question(gaps[0])
            actions.append({
                "id": str(uuid.uuid4()),
                "type": "clarify",
                "description": "Interrogate for missing profile elements",
                "parameters": {
                    "question": question_text,
                    "field": gaps[0],  # Include field name for backend tracking
                    "missing": gaps,
                },
            })
            next_stage = "interrogation"
        else:
            # Profile is complete; move to ranking
            next_stage = "ranking"

        return actions, next_stage, profile
    
    def stage_3_rank_candidate_pool(
        self, profile: CapabilityProfile
    ) -> Tuple[List[dict[str, Any]], List[dict[str, Any]]]:
        """
        Stage 3: Rank candidate pool against finalized profile.
        Emit both rank and rescue_scan actions (rescue executes post-rank if applicable).
        Detect proxy knockouts and emit clarify warnings.

        Returns: (actions, rankings_or_empty)
        """
        actions = []
        rankings = []

        # Store the profile
        self.capability_profile = profile

        # Emit rank action
        actions.append({
            "id": str(uuid.uuid4()),
            "type": "rank",
            "description": "Rank candidate pool against capability profile",
            "parameters": {
                "capability_profile": profile.model_dump(),
                "ranking_criteria": "overall",
            },
        })

        # Emit rescue_scan action (executes post-rank if rank succeeds and scored_candidates > shortlist_size)
        actions.append({
            "id": str(uuid.uuid4()),
            "type": "rescue_scan",
            "description": "Identify candidates below shortlist with strong winner signals",
            "parameters": {
                "capability_profile": profile.model_dump(),
                "shortlist_size": 5,
                "threshold": 0.75,
            },
        })

        # Legibility: Detect proxy knockouts and emit clarify actions
        try:
            from app.engines.legibility import detect_years_knockouts

            profile_dict = profile.model_dump()
            knockouts = detect_years_knockouts(profile_dict)
            proxy_knockouts = [k for k in knockouts if k["classification"] == "proxy_knockout"]

            for knockout in proxy_knockouts:
                warning_text = (
                    f"This reads as years in the title — did you mean years in the title, "
                    f"or years doing that work? Title-year knockouts mechanically eliminate "
                    f"strong candidates whose titles differ; the ranking will show how many "
                    f"of your strongest pool candidates this affects."
                )
                actions.append({
                    "id": str(uuid.uuid4()),
                    "type": "clarify",
                    "description": "Knockout audit warning",
                    "parameters": {
                        "field": "knockout_audit",
                        "question": warning_text,
                    },
                })
        except Exception as e:
            import logging
            logger = logging.getLogger(__name__)
            logger.warning(f"Knockout detection failed in stage_3: {e}")

        self.current_stage = "ranking"
        return actions, rankings
    
    def _get_stage_1_gaps(self, brief: RoleBrief) -> List[str]:
        """Return list of missing fields in role brief."""
        gaps = []
        if not brief.seniority:
            gaps.append("seniority")
        if not brief.domain:
            gaps.append("domain")
        if not brief.team_size:
            gaps.append("team_size")
        return gaps
    
    def _get_clarify_options(self, field: str) -> List[str]:
        """Return suggested options for a clarifying question."""
        options_map = {
            "title": [],  # Title is free-text, no predefined options
            "seniority": ["junior", "mid", "senior", "lead"],
            "domain": ["backend", "frontend", "data", "infrastructure", "product"],
            "team_size": ["solo", "1-3", "3-5", "5-10", "10+"],
        }
        return options_map.get(field, [])
    
    async def _build_profile_from_brief_and_answers(self) -> Optional[CapabilityProfile]:
        """Build CapabilityProfile from role_brief + interrogation answers.

        Merges accumulated answers into the brief to create a complete profile.
        When live, uses LLM for structured extraction; otherwise uses deterministic fallback.
        """
        import logging
        if not self.role_brief:
            return None

        logger = logging.getLogger(__name__)

        # Deterministic fallback: basic extraction from answers
        def _deterministic_build() -> CapabilityProfile:
            skills = []
            disqualifiers = []
            for answer in self.interrogation_answers.values():
                words = answer.lower().split()
                skills.extend(words[:3])
                # Simple keyword detection for disqualifiers
                disqualifiers.extend(self._extract_disqualifiers_from_text(answer))

            # Merge accumulated answers into role brief fields
            profile_dict = {
                "title": self.role_brief.title,
                "seniority": self.role_brief.seniority,
                "domain": self.role_brief.domain,
                "required_capabilities": list(set(skills[:5])) if skills else [],
                "team_size": self.role_brief.team_size,
                "disqualifiers": list(set(disqualifiers)) if disqualifiers else [],
            }

            return CapabilityProfile(**{k: v for k, v in profile_dict.items() if v is not None})

        # Use LLM when live for structured profile building
        from app.engines.client import is_live, call_claude_json

        if is_live():
            try:
                # Compile the conversation history
                brief_text = f"Role: {self.role_brief.title}\n"
                if self.role_brief.seniority:
                    brief_text += f"Seniority: {self.role_brief.seniority}\n"
                if self.role_brief.domain:
                    brief_text += f"Domain: {self.role_brief.domain}\n"
                if self.role_brief.team_size:
                    brief_text += f"Team Size: {self.role_brief.team_size}\n"
                if self.role_brief.budget_signal:
                    brief_text += f"Budget: {self.role_brief.budget_signal}\n"
                if self.role_brief.urgency:
                    brief_text += f"Urgency: {self.role_brief.urgency}\n"

                answers_text = "Answers to follow-up questions:\n"
                for i, answer in enumerate(self.interrogation_answers.values(), 1):
                    answers_text += f"{i}. {answer}\n"

                result = call_claude_json(
                    system=(
                        "You are a recruitment expert. Build a structured capability profile "
                        "from a role brief and follow-up answers.\n\n"
                        "Return JSON with:\n"
                        "- title: job title (string)\n"
                        "- seniority: level (string, optional)\n"
                        "- domain: industry/domain (string, optional)\n"
                        "- required_capabilities: list of required skills/capabilities (list of strings)\n"
                        "- preferred_capabilities: list of nice-to-have skills (list of strings)\n"
                        "- experience_years: minimum years needed (integer, optional)\n"
                        "- team_size: team structure (string, optional)\n"
                        "- work_location: on-site/remote/hybrid (string, optional)\n"
                        "- hard_constraints: non-negotiable requirements (list of strings)\n"
                        "- disqualifiers: list of explicit disqualifying conditions (list of strings, may be empty)\n"
                        "Extract actionable information from both the brief and answers. "
                        "For disqualifiers: extract any negative criteria mentioned (e.g., 'no startups', 'must work on-site'). "
                        "If the recruiter says 'none' or 'no disqualifiers', return an empty list for disqualifiers."
                    ),
                    user_content=f"{brief_text}\n{answers_text}",
                    max_tokens=1024,
                    temperature=0.0,
                )

                # Build CapabilityProfile from result
                profile_dict = {
                    "title": result.get("title") or self.role_brief.title,
                    "seniority": result.get("seniority") or self.role_brief.seniority,
                    "domain": result.get("domain") or self.role_brief.domain,
                    "required_capabilities": result.get("required_capabilities", []),
                    "preferred_capabilities": result.get("preferred_capabilities", []),
                    "experience_years": result.get("experience_years"),
                    "team_size": result.get("team_size") or self.role_brief.team_size,
                    "work_location": result.get("work_location"),
                    "hard_constraints": result.get("hard_constraints", []),
                    "disqualifiers": result.get("disqualifiers", []),  # E-5: Explicitly include disqualifiers
                }

                return CapabilityProfile(**{k: v for k, v in profile_dict.items() if v is not None})
            except Exception as e:
                logger.warning(f"LLM profile building failed, falling back to deterministic: {e}")
                return _deterministic_build()

        # Fallback for offline/mock mode
        return _deterministic_build()

    def _extract_disqualifiers_from_text(self, text: str) -> List[str]:
        """Extract disqualifiers from freeform recruiter response.

        Uses keyword matching for offline mode. Live mode uses LLM in _build_profile_from_brief_and_answers.
        """
        disqualifiers = []
        text_lower = text.lower()

        # Detect "no disqualifiers" / "none" answers
        none_patterns = [
            "no disqualifier",
            "no deal-breaker",
            "no hard requirement",
            "no hard rule",
            "no blocker",
            "no showstopper",
            "^\\s*no\\s*$",
            "^\\s*none\\s*$",
            "^\\s*n/a\\s*$",
        ]
        for pattern in none_patterns:
            import re
            if re.search(pattern, text_lower):
                # Answer means "no disqualifiers" - return empty list to mark as asked
                return []

        # Extract specific disqualifier mentions
        disqualifier_keywords = [
            ("no startup", "No startup experience"),
            ("no enterprise", "No enterprise experience"),
            ("no remote", "No remote work"),
            ("must be local", "Must work on-site"),
            ("must be on-site", "Must work on-site"),
            ("cannot remote", "Cannot work remotely"),
            ("no freelance", "No freelance background"),
            ("no contract", "No contract experience"),
        ]

        for keyword, disq_text in disqualifier_keywords:
            if keyword in text_lower:
                disqualifiers.append(disq_text)

        return disqualifiers
    
    def _count_set_fields(self) -> int:
        """Count how many fields from fixed universe are set."""
        set_fields = 0

        # Count set RoleBrief fields
        if self.role_brief:
            brief_dict = self.role_brief.model_dump(exclude_unset=True)
            for field in ["title", "seniority", "domain", "team_size", "budget_signal", "urgency"]:
                if field in brief_dict and brief_dict[field] is not None:
                    set_fields += 1

        # Count set CapabilityProfile fields
        if self.capability_profile:
            profile_dict = self.capability_profile.model_dump(exclude_unset=True)
            for field in ["experience_years", "work_location", "required_capabilities",
                         "nice_to_have_capabilities", "hard_constraints", "disqualifiers"]:
                if field in profile_dict:
                    value = profile_dict[field]
                    # Count as set if present and non-empty (for lists) or non-None (for scalars)
                    if isinstance(value, list):
                        if value:  # Non-empty list
                            set_fields += 1
                    elif value is not None:
                        set_fields += 1

        return set_fields

    def get_progress(self) -> IntakeProgress:
        """Return current progress snapshot with monotonic percent_complete."""
        gaps = []
        percent = 0

        if self.current_stage == "intake":
            if self.role_brief:
                gaps = self._get_stage_1_gaps(self.role_brief)
            else:
                gaps = ["title"]  # Title is the first required field
            # Compute against fixed field universe
            set_fields = self._count_set_fields()
            percent = int((set_fields / len(self.FIXED_FIELD_UNIVERSE)) * 100)
        elif self.current_stage == "interrogation":
            if self.capability_profile:
                gaps = identify_missing_in_profile(
                    self.capability_profile.model_dump(),
                    elicited_fields=self.elicited_fields,
                )
            # Compute against fixed field universe (same for all stages)
            set_fields = self._count_set_fields()
            percent = int((set_fields / len(self.FIXED_FIELD_UNIVERSE)) * 100)
        elif self.current_stage == "ranking":
            set_fields = self._count_set_fields()
            percent = int((set_fields / len(self.FIXED_FIELD_UNIVERSE)) * 100)
            percent = max(percent, 90)  # At least 90% when ranking
        elif self.current_stage == "complete":
            percent = 100

        # Enforce monotonicity: never report lower than highest seen
        percent = max(percent, self.max_progress_seen)
        self.max_progress_seen = percent

        next_question = None
        if gaps:
            next_question = gap_to_question(gaps[0])

        return IntakeProgress(
            stage=self.current_stage,
            percent_complete=min(100, percent),
            missing_fields=gaps,
            next_question=next_question,
        )

    def serialise(self) -> dict[str, Any]:
        """Serialize orchestrator state to persist in DB.

        Returns dict with: stage, brief, capability_profile, elicited_fields, pending_gap.
        """
        return {
            "stage": self.current_stage,
            "brief": self.role_brief.model_dump() if self.role_brief else None,
            "capability_profile": self.capability_profile.model_dump() if self.capability_profile else None,
            "elicited_fields": list(self.elicited_fields),
            "pending_gap": self.pending_gap,
        }

    def restore(self, state: dict[str, Any]) -> None:
        """Restore orchestrator state from DB.

        Args:
            state: Dict from serialise() with stage, brief, capability_profile, elicited_fields, pending_gap.
        """
        self.current_stage = state.get("stage", "intake")

        brief_dict = state.get("brief")
        if brief_dict:
            self.role_brief = RoleBrief(**brief_dict)
        else:
            self.role_brief = None

        profile_dict = state.get("capability_profile")
        if profile_dict:
            self.capability_profile = CapabilityProfile(**profile_dict)
        else:
            self.capability_profile = None

        elicited = state.get("elicited_fields", [])
        self.elicited_fields = set(elicited) if elicited else set()

        self.pending_gap = state.get("pending_gap")
