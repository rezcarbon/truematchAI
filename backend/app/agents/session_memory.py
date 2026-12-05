"""Session memory management for maintaining conversation context."""
import json

from app.core.clock import utcnow


class SessionMemory:
    """Tracks conversation context across messages within a session."""

    def __init__(self, session_id: str):
        self.session_id = session_id
        self.context = {
            "current_focus": None,  # What user is currently working on
            "active_resources": {},  # User's CVs, jobs, candidates
            "last_action": None,  # Last action taken
            "conversation_state": "idle",  # idle, processing, awaiting_confirmation
            "metadata": {
                "started_at": utcnow().isoformat(),
                "message_count": 0,
                "focus_changes": [],
            },
            # Front door fields (Phase 1)
            "role_brief": None,  # dict with title, seniority, domain, team_size, etc.
            "capability_profile": None,  # dict with structured profile data
            "ranking_results": None,  # dict with cached ranking results + timestamp
            "intake_state": "intake",  # intake, interrogation, ranking, complete
        }

    def update_focus(self, focus: str):
        """Update what user is currently focused on."""
        old_focus = self.context["current_focus"]
        self.context["current_focus"] = focus
        if old_focus != focus:
            self.context["metadata"]["focus_changes"].append({
                "from": old_focus,
                "to": focus,
                "timestamp": utcnow().isoformat(),
            })

    def add_resource(self, resource_type: str, resource_id: str, name: str):
        """Track a resource the user is working with."""
        if resource_type not in self.context["active_resources"]:
            self.context["active_resources"][resource_type] = []

        self.context["active_resources"][resource_type].append({
            "id": resource_id,
            "name": name,
            "added_at": utcnow().isoformat(),
        })

    def set_state(self, state: str):
        """Update conversation state."""
        self.context["conversation_state"] = state

    def record_action(self, action_id: str, description: str, status: str):
        """Record last action taken."""
        self.context["last_action"] = {
            "id": action_id,
            "description": description,
            "status": status,
            "timestamp": utcnow().isoformat(),
        }

    def increment_message_count(self):
        """Track number of messages in this session."""
        self.context["metadata"]["message_count"] += 1

    def update_role_brief(self, brief: dict):
        """Store role brief from intake stage."""
        self.context["role_brief"] = brief

    def get_role_brief(self) -> dict | None:
        """Retrieve stored role brief."""
        return self.context.get("role_brief")

    def update_capability_profile(self, profile: dict):
        """Store finalized capability profile."""
        self.context["capability_profile"] = profile

    def get_capability_profile(self) -> dict | None:
        """Retrieve capability profile."""
        return self.context.get("capability_profile")

    def update_ranking_cache(self, results: list):
        """Cache ranking results with timestamp."""
        self.context["ranking_results"] = {
            "results": results,
            "cached_at": utcnow().isoformat(),
        }

    def get_ranking_cache(self) -> dict | None:
        """Retrieve cached ranking results."""
        return self.context.get("ranking_results")

    def set_intake_state(self, state: str):
        """Update front door intake stage."""
        self.context["intake_state"] = state

    def get_intake_state(self) -> str:
        """Get current intake stage."""
        return self.context.get("intake_state", "intake")

    def get_context(self) -> dict:
        """Get current session context."""
        return self.context

    def to_json(self) -> str:
        """Serialize context to JSON."""
        return json.dumps(self.context, default=str)

    @classmethod
    def from_json(cls, session_id: str, json_str: str) -> "SessionMemory":
        """Deserialize context from JSON."""
        memory = cls(session_id)
        memory.context = json.loads(json_str)
        return memory
