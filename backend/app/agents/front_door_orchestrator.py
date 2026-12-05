"""Front door orchestrator: manages three-stage conversational intake flow."""
from typing import Any, List, Optional, Tuple
import uuid

from app.engines.jd_optimization import identify_missing_in_profile
from app.schemas.front_door import RoleBrief, CapabilityProfile, IntakeProgress


class FrontDoorOrchestrator:
    """State machine managing intake → interrogation → ranking flow."""
    
    def __init__(self):
        """Initialize orchestrator in stage 1 (intake)."""
        self.current_stage = "intake"  # intake, interrogation, ranking, complete
        self.role_brief: Optional[RoleBrief] = None
        self.capability_profile: Optional[CapabilityProfile] = None
        self.interrogation_questions_asked: List[str] = []
        self.interrogation_answers: dict[str, str] = {}
        self.session_id = str(uuid.uuid4())
    
    def stage_1_collect_role_brief(
        self, message: str
    ) -> Tuple[List[dict[str, Any]], str]:
        """
        Stage 1: Conversational collection of role brief.
        
        Returns: (actions, next_stage)
        - actions: list of action dicts (type="clarify" if need clarification)
        - next_stage: "intake" if more data needed, "interrogation" if brief complete
        """
        actions = []
        
        # Extract basic info from message (mock implementation)
        # In real usage, this would call recruiter_agent.extract_role_brief_from_message()
        brief = RoleBrief(
            title=message[:50].strip() if len(message) > 0 else "Engineer"
        )
        self.role_brief = brief
        
        # Check what's missing
        gaps = self._get_stage_1_gaps(brief)
        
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
    
    def stage_2_interrogate_until_profile(
        self, message: str
    ) -> Tuple[List[dict[str, Any]], str, Optional[CapabilityProfile]]:
        """
        Stage 2: Interrogation loop to build capability profile.
        
        Returns: (actions, next_stage, profile_or_none)
        - profile_or_none: CapabilityProfile if profile is now complete, else None
        """
        actions = []
        profile = None
        
        # Record the answer
        self.interrogation_answers[f"q{len(self.interrogation_answers)}"] = message
        
        # Build profile from role_brief + accumulated answers
        if self.role_brief:
            profile = self._build_profile_from_brief_and_answers()
            self.capability_profile = profile
        
        # Check what's still missing
        gaps = identify_missing_in_profile(profile.model_dump() if profile else {})
        
        if gaps:
            # Emit clarify action for next gap
            actions.append({
                "id": str(uuid.uuid4()),
                "type": "clarify",
                "description": "Interrogate for missing profile elements",
                "parameters": {
                    "question": gaps[0],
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
            "seniority": ["junior", "mid", "senior", "lead"],
            "domain": ["backend", "frontend", "data", "infrastructure", "product"],
            "team_size": ["solo", "1-3", "3-5", "5-10", "10+"],
        }
        return options_map.get(field, [])
    
    def _build_profile_from_brief_and_answers(self) -> Optional[CapabilityProfile]:
        """Build CapabilityProfile from role_brief + interrogation answers."""
        if not self.role_brief:
            return None

        # Extract skills from answers (mock implementation)
        skills = []
        for answer in self.interrogation_answers.values():
            # Very basic extraction: split on common delimiters
            words = answer.lower().split()
            # Could use more sophisticated NLP here
            skills.extend(words[:3])

        profile = CapabilityProfile(
            title=self.role_brief.title,
            seniority=self.role_brief.seniority,
            domain=self.role_brief.domain,
            required_capabilities=list(set(skills[:5])) if skills else [],
            team_size=self.role_brief.team_size,
        )

        return profile
    
    def get_progress(self) -> IntakeProgress:
        """Return current progress snapshot."""
        gaps = []
        percent = 0
        
        if self.current_stage == "intake":
            gaps = self._get_stage_1_gaps(self.role_brief or RoleBrief(title=""))
            percent = max(0, 100 - len(gaps) * 25)
        elif self.current_stage == "interrogation":
            if self.capability_profile:
                gaps = identify_missing_in_profile(self.capability_profile.model_dump())
            percent = max(25, 100 - len(gaps) * 15)
        elif self.current_stage == "ranking":
            percent = 95
        elif self.current_stage == "complete":
            percent = 100
        
        next_question = None
        if gaps:
            next_question = f"Could you clarify the {gaps[0]}?"
        
        return IntakeProgress(
            stage=self.current_stage,
            percent_complete=min(100, percent),
            missing_fields=gaps,
            next_question=next_question,
        )
