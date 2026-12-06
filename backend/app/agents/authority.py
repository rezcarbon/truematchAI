"""Authority tiers for agent actions — the TrueMatch Agent's trust contract.

Phase 0 of the AI-native pivot (04-agent-build-plan.md, decided 2026-12-01):
every action an agent proposes is classified into a tier, and
``ActionExecutor`` enforces the tier mechanically — not by prompt, not by
convention. This module is deliberately dependency-free so the policy can
be unit-tested and audited in isolation.

Tiers:
- A0 OBSERVE: read/compute only, no external effect. Runs freely.
- A1 DRAFT: produces drafts/internal artefacts. Runs in autonomous mode;
  in manual mode it waits with everything else (unchanged behaviour).
- A2 ACT: effects outside the system (sending, booking, approving).
  Executes ONLY with human approval evidence — either the calling
  context carries approval (a human confirmed in chat) or the action
  itself carries ``approved=True`` from an approval flow.
- A3 NEVER: no configuration unlocks these. Candidate rejection, final
  hiring judgements, term negotiation, third-party disclosure of
  candidate data. Blocked outright, even in autonomous mode.

Unknown action types fail closed at A2: a future handler cannot silently
acquire autonomous external effect.
"""
from __future__ import annotations

import enum


class ActionTier(enum.Enum):
    OBSERVE = "A0"
    DRAFT = "A1"
    ACT = "A2"
    NEVER = "A3"


# Classification of the registered handler vocabulary
# (app/services/action_handlers.py ACTION_HANDLERS).
_TIER_BY_TYPE: dict[str, ActionTier] = {
    "rank": ActionTier.OBSERVE,      # read-only ranking over existing data
    "rescue_scan": ActionTier.DRAFT, # produces rescue report (draft artefact), no mutations
    "analyze": ActionTier.OBSERVE,   # compute; writes internal analysis only
    "clarify": ActionTier.OBSERVE,   # informational question to the user
    "plan": ActionTier.DRAFT,        # produces a plan artefact
    "upload": ActionTier.DRAFT,      # ingests user-supplied material internally
    "schedule": ActionTier.ACT,      # creates commitments involving others
    "approve": ActionTier.ACT,       # an act of authority — needs authority
    "send": ActionTier.ACT,          # external communication
    "outreach": ActionTier.ACT,      # candidate outreach via email/whatsapp — needs approval
}

# Names that are A3 by definition. None are registered handlers today;
# the list exists so a future registration cannot slip one in under a
# plausible name. Matching is on the exact (lowercased) action type.
_NEVER_TYPES: frozenset[str] = frozenset({
    "reject",
    "reject_candidate",
    "final_decision",
    "final_judgement",
    "final_judgment",
    "negotiate",
    "negotiate_terms",
    "share_candidate",
    "disclose_candidate",
    "disclose",
})

# Unclassified types fail closed: they may be useful, but they do not get
# autonomous external effect by default.
_DEFAULT_TIER = ActionTier.ACT


def classify_action_type(action_type: str) -> ActionTier:
    """Return the authority tier for an action type (case-insensitive)."""
    normalised = (action_type or "").strip().lower()
    if normalised in _NEVER_TYPES:
        return ActionTier.NEVER
    return _TIER_BY_TYPE.get(normalised, _DEFAULT_TIER)


def may_execute(
    tier: ActionTier,
    *,
    autonomous: bool,
    context_approved: bool = False,
    action_approved: bool = False,
    always_execute: bool = False,
) -> bool:
    """Decide whether an action of ``tier`` may execute in this context.

    - NEVER: never.
    - ACT: only with approval evidence (context or per-action).
    - OBSERVE/DRAFT: in autonomous mode, or when the type is flagged
      always-execute (side-effect-free informational actions in manual
      mode, e.g. "clarify" — pre-existing executor behaviour).
    """
    if tier is ActionTier.NEVER:
        return False
    if tier is ActionTier.ACT:
        return bool(autonomous and (context_approved or action_approved))
    return bool(autonomous or always_execute)
