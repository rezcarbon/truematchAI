# Phase 5: A2 Tier (Act-with-Approval) — Outreach Actions

**Status**: T1 Design Only (Backend/Docs, No Code)  
**Date**: 2026-12-06  
**Scope**: Design the pending-action approval system, outreach templates with versioning, and multi-channel send capability for A2 actions.

---

## 1. A2 ACTION LIFECYCLE: Pending-Action Store & Approval

### 1.1 Overview

Currently, all A2 actions (send/schedule/approve) are marked "pending" on `ChatMessage.actions_taken` and require user confirmation via `/chat/actions/confirm`. This design layers a **durable pending-action store** (single-use, per-action approvals, not per-type) so:

- A2 actions persist across restarts (critical for outreach: drafts survive).
- Approvals are single-use and **record exactly what was approved** (payload immutable until execution).
- Approval can be edited before re-approval (e.g., change email subject, then re-submit).
- Audit trail shows approval chain (creator → draft → approver → executor).

### 1.2 Pending Action Table Schema

**Table: `pending_actions`**

```sql
CREATE TABLE pending_actions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    
    -- Action metadata
    action_type VARCHAR(50) NOT NULL,  -- 'send', 'schedule', 'approve', etc.
    tier VARCHAR(3) NOT NULL CHECK (tier IN ('A0', 'A1', 'A2', 'A3')),
    
    -- Payload & versioning
    payload JSONB NOT NULL,  -- {template_version_id, candidate_id, ...}
    payload_version INT NOT NULL DEFAULT 1,  -- Incremented if edited before approval
    
    -- State machine
    status VARCHAR(32) NOT NULL CHECK (status IN ('pending', 'approved', 'rejected', 'executed', 'expired')),
    -- pending: awaiting first approval
    -- approved: approved once; can be re-edited and re-approved (payload_version increments)
    -- rejected: user declined; cannot be executed
    -- executed: has run once and completed
    -- expired: older version replaced by edited version
    
    -- Approval chain
    created_by_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    
    approval_requested_at TIMESTAMP WITH TIME ZONE,  -- When submitted for approval
    approved_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
    approved_at TIMESTAMP WITH TIME ZONE,  -- Single-use: cleared after execution
    
    edited_at TIMESTAMP WITH TIME ZONE,  -- Last edit before re-approval
    edited_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
    
    executed_at TIMESTAMP WITH TIME ZONE,
    executed_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
    execution_result JSONB,  -- {status, error, channel_message_id, ...}
    
    rejection_reason VARCHAR(500),  -- Why rejected
    rejection_at TIMESTAMP WITH TIME ZONE,
    rejected_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
    
    expires_at TIMESTAMP WITH TIME ZONE,  -- TTL policy: pending actions expire after 30d
    
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now()
);

CREATE INDEX ix_pending_actions_tenant_id ON pending_actions(tenant_id);
CREATE INDEX ix_pending_actions_status ON pending_actions(status);
CREATE INDEX ix_pending_actions_created_by_id ON pending_actions(created_by_id);
CREATE INDEX ix_pending_actions_action_type ON pending_actions(action_type);
CREATE INDEX ix_pending_actions_expires_at ON pending_actions(expires_at) WHERE status = 'pending';
```

### 1.3 State Machine

```
Pending → [reject] → Rejected (terminal, audit-only)
       → [approve] → Approved
                   → [edit] → Pending (payload_version++)
                            → [approve] → Approved
                                       → [execute] → Executed (approval_approved_by cleared)
                                       → [expire] → Expired (after 30d)
```

**State Semantics**:

| State | Meaning | Approval Valid? | Can Execute? |
|-------|---------|---|---|
| **pending** | Awaiting approval | No | No |
| **approved** | Approved once; approval_approved_by holds approver | Yes | Yes (iff tenant kill switch OFF + template live) |
| **rejected** | Declined; immutable | N/A | Never |
| **executed** | Ran once; approval cleared for idempotency prevention | N/A | Never (re-queue a new action if needed) |
| **expired** | Older version; replaced by edited version | N/A | Never |

### 1.4 Approval API Endpoints

**POST `/chat/actions/approve`** — Approve a pending action

```json
{
  "action_id": "uuid",
  "payload_edits": null  // or {field: value} to edit before approving
}
```

Returns: `{action_id, status: "approved", payload_version}`

**POST `/chat/actions/reject`** — Reject a pending action

```json
{
  "action_id": "uuid",
  "reason": "Subject line too generic"
}
```

Returns: `{action_id, status: "rejected", reason}`

**POST `/chat/actions/edit-and-reapprove`** — Edit and immediately re-approve

```json
{
  "action_id": "uuid",
  "edits": {
    "payload": {template_subject: "New subject"}
  }
}
```

**GET `/chat/actions/pending`** — List pending actions for my company (unchanged from phase 4, now queries `pending_actions`)

```json
?tenant_id=&status=pending&limit=50
```

Returns: `[{action_id, action_type, payload, created_by, created_at}]`

### 1.5 Integration with `/chat/actions/confirm`

The existing `/chat/actions/confirm` endpoint (chat_actions.py:40) already handles chatbot flow. This design **reuses it**: when user confirms an A2 action in chat, it:

1. Inserts a row into `pending_actions` with `status='pending'` (not `approved`).
2. User then approves via `/chat/actions/approve`.
3. On approval: `status='approved'`, `approved_by_id` set, `approved_at` set.
4. On execution: `status='executed'`, `approved_by_id` nulled, `execution_result` populated.

### 1.6 Reused Patterns

**From `AuditTrail` (app/models/audit.py)**:
- Append-only event log (immutable, indexed by event_type/created_at).
- Integrates with `pending_actions`: insert audit event for each state transition.

**From `AgentConfig` (app/models/agent_config.py)**:
- Status enum (`draft`, `pending_approval`, `approved`, `active`, `deprecated`).
- Version numbering (`version_number INT`, `payload_version INT`).
- Approval flow: `approved_by_id`, `approved_at`, `is_default` (here: tenant kill switch).
- Audit log relationship: one-to-many for state transitions.

---

## 2. OUTREACH TEMPLATES: Versioning & Approval

### 2.1 Overview

Templates allow tenants to draft candidate outreach messages with AI assistance, version them, and lock in an approved version before the action executes. Each version is immutable; edits create a new version.

### 2.2 Outreach Template Tables

**Table: `outreach_templates`**

```sql
CREATE TABLE outreach_templates (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    
    -- Identity
    name VARCHAR(255) NOT NULL,  -- "Welcome Email", "Phone Screen Invite"
    description TEXT,
    type VARCHAR(50) NOT NULL,  -- 'email', 'whatsapp', 'sms'
    
    -- Current active version (FK for quick lookup, like AgentConfig.latest_version_id)
    active_version_id UUID REFERENCES outreach_template_versions(id) ON DELETE SET NULL,
    version_count INT NOT NULL DEFAULT 0,
    
    -- Tenant metadata
    created_by_id UUID NOT NULL REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    
    -- Soft delete
    is_archived BOOLEAN NOT NULL DEFAULT false,
    archived_at TIMESTAMP WITH TIME ZONE
);

CREATE INDEX ix_outreach_templates_tenant_id ON outreach_templates(tenant_id);
CREATE INDEX ix_outreach_templates_type ON outreach_templates(type);
```

**Table: `outreach_template_versions`**

```sql
CREATE TABLE outreach_template_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    template_id UUID NOT NULL REFERENCES outreach_templates(id) ON DELETE CASCADE,
    tenant_id UUID NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    
    -- Versioning
    version_number INT NOT NULL,  -- Incrementing: 1, 2, 3...
    
    -- Content (Jinja2 template with {{variable}} placeholders)
    subject_template VARCHAR(255),  -- Null for non-email channels
    body_template TEXT NOT NULL,  -- {{candidate_name}}, {{role_title}}, {{agency_name}}
    
    -- Approval state (reuses AgentConfigStatus pattern)
    status VARCHAR(32) NOT NULL CHECK (status IN ('draft', 'pending_approval', 'approved', 'deprecated')),
    -- draft: being edited
    -- pending_approval: submitted for review
    -- approved: locked in, can be used by outreach actions
    -- deprecated: replaced by newer version
    
    -- Approval chain
    created_by_id UUID NOT NULL REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    
    submitted_for_approval_at TIMESTAMP WITH TIME ZONE,
    submitted_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
    
    approved_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
    approved_at TIMESTAMP WITH TIME ZONE,
    
    rejection_reason TEXT,
    rejected_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
    rejected_at TIMESTAMP WITH TIME ZONE,
    
    -- Channel config (provider-specific)
    channel_config JSONB,  -- {from_address, from_name, reply_to, ...}
    
    metadata JSONB  -- Custom per-channel fields
);

CREATE INDEX ix_outreach_template_versions_template_id ON outreach_template_versions(template_id);
CREATE INDEX ix_outreach_template_versions_status ON outreach_template_versions(status);
CREATE INDEX ix_outreach_template_versions_version_number ON outreach_template_versions(template_id, version_number);
```

### 2.3 Template CRUD Endpoints

**POST `/outreach/templates`** — Create new template (draft)

```json
{
  "name": "Initial Outreach",
  "type": "email",
  "subject_template": "Opportunity at {{agency_name}}",
  "body_template": "Dear {{candidate_name}},\n\n..."
}
```

Returns: `{template_id, version_id, status: "draft"}`

**PUT `/outreach/templates/{template_id}/versions/{version_id}`** — Edit draft version

```json
{
  "body_template": "Updated body..."
}
```

Returns: `{template_id, version_id, status: "draft"}`

**POST `/outreach/templates/{template_id}/submit-approval`** — Submit version for approval

```json
{
  "version_id": "uuid",
  "notes": "Ready for review"
}
```

Returns: `{template_id, version_id, status: "pending_approval"}`

**POST `/outreach/templates/{template_id}/approve`** — Admin approves version

```json
{
  "version_id": "uuid"
}
```

Returns: `{template_id, version_id, status: "approved"}`

**GET `/outreach/templates`** — List templates (paged, optionally filtered by type)

**GET `/outreach/templates/{template_id}/versions`** — List all versions of a template

---

## 3. OUTREACH ACTION: New A2 Action Type

### 3.1 Classification in `authority.py`

Add to `_TIER_BY_TYPE`:

```python
"outreach": ActionTier.ACT,  # Sending candidate messages = A2
```

### 3.2 Outreach Action Payload

An outreach action payload (stored in `pending_actions.payload`):

```json
{
  "type": "outreach",
  "template_version_id": "uuid",
  "candidate_id": "uuid",
  "channel": "email",
  "variables": {
    "candidate_name": "Alice Chen",
    "role_title": "Senior Engineer",
    "agency_name": "TrueMatch Inc."
  },
  "options": {
    "schedule_send_at": "2026-12-07T09:00:00Z",  // optional
    "reply_to": "recruiter@acme.com"  // override template's reply_to
  }
}
```

### 3.3 Drafting: Render Template

When an agent proposes an outreach action (or a user edits a pending one), **render the template** with candidate/role variables to preview:

1. Load `outreach_template_versions` where `id = template_version_id`.
2. If status ≠ `approved`, fail: "Template version not approved for use."
3. Render `subject_template` and `body_template` using Jinja2 with `variables` dict.
4. Return rendered text to UI for user review before approval.

**Safety rule**: Only approved template versions can be rendered for outreach.

### 3.4 Sending: What the Handler Executes

When `pending_actions.status='approved'` and the front door (or a manual confirm flow) triggers execution:

1. **Verify preconditions**:
   - Candidate exists in tenant's pool (see § 5: Safety Gate 4).
   - Template version still approved (not deprecated).
   - Tenant kill switch is OFF.

2. **Render final message** using the template version and variables.

3. **Identify sender**: Message must state "Sent on behalf of {Agency} by an AI assistant." (product rule).

4. **Send via channel** (email first; WhatsApp disabled until credentials exist).

5. **Record evidence**:
   - Insert `AuditTrail` row: `event_type='outreach_sent'`, `event_data={template_version_id, candidate_id, rendered_body, channel_message_id}`.
   - Update `pending_actions`: `status='executed'`, `execution_result={channel_message_id, sent_at}`, `approved_by_id=null` (single-use).

### 3.5 Product Rule: Sender Identification

Every outreach message must include a footer or inline statement:

**Email**: 
```
---
This email was sent on behalf of [Agency Name] by an AI assistant operating under the direction of [Recruiter Name].
```

**WhatsApp** (when enabled):
```
This message was sent on behalf of [Agency Name] by an AI assistant.
```

---

## 4. SEND CHANNELS: Email (Live) & WhatsApp (Disabled)

### 4.1 Channel Provider Interface

**File**: `app/channels/channel_provider.py` (new)

```python
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional

@dataclass
class SendResult:
    """Result of a send attempt."""
    success: bool
    message_id: Optional[str] = None  # e.g., SendGrid message ID, AWS SES MessageId
    error: Optional[str] = None
    provider: str = ""

class ChannelProvider(ABC):
    """Abstract base for outreach channels."""
    
    @abstractmethod
    async def send(
        self,
        to_address: str,
        subject: str,
        body: str,
        from_address: str,
        from_name: str,
        reply_to: Optional[str] = None,
        **kwargs
    ) -> SendResult:
        """Send a message on this channel.
        
        Args:
            to_address: Recipient (email, phone, etc.)
            subject: Message subject (email only)
            body: Message body (HTML or plain text)
            from_address: Sender address
            from_name: Sender display name
            reply_to: Reply-to address (optional)
            **kwargs: Channel-specific options
            
        Returns:
            SendResult with success flag and message_id or error
        """
        ...

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if this channel has valid credentials."""
        ...

    def fail_closed_msg(self) -> str:
        """Return error message if not configured."""
        return f"{self.__class__.__name__} is not configured."
```

### 4.2 Email Channel (Live)

**File**: `app/channels/email_channel.py` (new)

Implements `ChannelProvider` using the existing `EmailService` (app/core/email_service.py):

```python
from app.channels.channel_provider import ChannelProvider, SendResult
from app.core.email_service import EmailService, EmailServiceError

class EmailChannel(ChannelProvider):
    """Email channel using EmailService."""
    
    def __init__(self, email_service: EmailService):
        self.email_service = email_service
    
    async def send(self, to_address: str, subject: str, body: str, 
                   from_address: str, from_name: str, reply_to: Optional[str] = None, **kwargs) -> SendResult:
        """Send email via EmailService."""
        try:
            # Use EmailService's send_raw_email or similar
            # (may need to extend EmailService to support this)
            message_id = await self.email_service.send_raw_email(
                to_address=to_address,
                subject=subject,
                html_body=body,
                from_address=from_address,
                from_name=from_name,
                reply_to=reply_to
            )
            return SendResult(success=True, message_id=message_id, provider="email")
        except EmailServiceError as e:
            return SendResult(success=False, error=str(e), provider="email")
    
    def is_configured(self) -> bool:
        """Email is configured if EmailService is initialized."""
        return self.email_service.provider in ("smtp", "sendgrid", "ses")
```

### 4.3 WhatsApp Channel (Disabled)

**File**: `app/channels/whatsapp_channel.py` (new)

```python
class WhatsAppChannel(ChannelProvider):
    """WhatsApp channel — disabled until Meta credentials exist."""
    
    def __init__(self, whatsapp_config: Optional[dict] = None):
        self.config = whatsapp_config or {}
        self.access_token = self.config.get("access_token")
        self.phone_number_id = self.config.get("phone_number_id")
    
    async def send(self, to_address: str, subject: str, body: str, **kwargs) -> SendResult:
        """WhatsApp send is disabled until credentials exist."""
        if not self.is_configured():
            return SendResult(
                success=False,
                error=self.fail_closed_msg(),
                provider="whatsapp"
            )
        # TODO: Implement Meta WhatsApp Business API integration
        raise NotImplementedError("WhatsApp outreach not yet implemented")
    
    def is_configured(self) -> bool:
        """Check if Meta WhatsApp Business credentials are present."""
        return bool(self.access_token and self.phone_number_id)
    
    def fail_closed_msg(self) -> str:
        return "WhatsApp is not configured. Contact support to enable it."
```

### 4.4 Channel Registry

**File**: `app/channels/__init__.py` (new)

```python
from app.channels.channel_provider import ChannelProvider, SendResult
from app.channels.email_channel import EmailChannel
from app.channels.whatsapp_channel import WhatsAppChannel
from app.config import settings

class ChannelRegistry:
    """Registry of available channels."""
    
    def __init__(self):
        self.channels: dict[str, ChannelProvider] = {}
        self._register_default_channels()
    
    def _register_default_channels(self):
        """Register channels from config."""
        from app.core.email_service import EmailService
        
        email_service = EmailService(settings)
        self.channels["email"] = EmailChannel(email_service)
        self.channels["whatsapp"] = WhatsAppChannel(
            settings.whatsapp_config  # from env or settings
        )
    
    def get(self, channel_name: str) -> Optional[ChannelProvider]:
        """Get channel by name."""
        return self.channels.get(channel_name.lower())
    
    def send_via(self, channel_name: str, **kwargs) -> SendResult:
        """Send via named channel; fail closed if unconfigured."""
        channel = self.get(channel_name)
        if not channel:
            return SendResult(success=False, error=f"Unknown channel: {channel_name}")
        if not channel.is_configured():
            return SendResult(success=False, error=channel.fail_closed_msg())
        return await channel.send(**kwargs)

_registry = ChannelRegistry()

def get_channel(name: str) -> Optional[ChannelProvider]:
    return _registry.get(name)
```

---

## 5. SAFETY GATES: Tests to Encode

### Test: A2 Actions Never Execute Without Stored Approval

```python
# backend/tests/test_phase5_safety_gates.py

async def test_a2_action_blocked_without_approval(db, user):
    """An A2 action cannot execute without a PendingAction record with status='approved'."""
    action = {
        "type": "outreach",
        "template_version_id": uuid4(),
        "candidate_id": uuid4(),
    }
    
    # Execute without approval flow
    result = await ActionExecutor.execute_actions(
        [action],
        user=user,
        db=db,
        autonomous=True,
        approved=False  # No approval evidence
    )
    
    assert result[0]["status"] == "pending"  # Must remain pending
```

### Test: Rejected Actions Never Execute

```python
async def test_rejected_action_cannot_execute(db, user):
    """An action with status='rejected' cannot be re-executed."""
    action_id = uuid4()
    
    # Create pending action, reject it
    pending = PendingAction(
        id=action_id,
        status="rejected",
        rejection_reason="Looks fishy"
    )
    db.add(pending)
    await db.commit()
    
    # Try to execute
    result = await get_pending_action_and_execute(action_id, user, db)
    assert result["error"].contains("rejected")
```

### Test: Approval Is Single-Use

```python
async def test_approval_single_use_idempotency(db, user):
    """After an action executes, its approval is cleared (approved_by_id -> null).
    Re-execution requires a new approval."""
    action_id = uuid4()
    
    # Create, approve, execute
    pending = PendingAction(
        id=action_id,
        status="approved",
        approved_by_id=user.id,
        payload={...}
    )
    db.add(pending)
    await db.commit()
    
    # First execution succeeds
    result1 = await execute_pending_action(action_id, db)
    assert result1["status"] == "executed"
    
    # Reload; approval cleared
    pending = await db.get(PendingAction, action_id)
    assert pending.approved_by_id is None
    
    # Second execution attempt fails (not approved anymore)
    result2 = await execute_pending_action(action_id, db)
    assert result2["status"] == "pending"
```

### Test: Unapproved Template Version Blocks Outreach

```python
async def test_outreach_blocked_on_unapproved_template(db, user, tenant):
    """An outreach action cannot render/send using a template version
    with status != 'approved'."""
    
    # Create template version in draft
    version = OutreachTemplateVersion(
        status="draft",
        template_id=uuid4(),
    )
    db.add(version)
    await db.commit()
    
    # Try to render for outreach
    action = {
        "type": "outreach",
        "template_version_id": version.id,
        "candidate_id": uuid4(),
        "variables": {...}
    }
    
    result = await render_outreach_action(action, db)
    assert "not approved" in result["error"]
```

### Test: Tenant Kill Switch Blocks A2 Execution

```python
async def test_tenant_kill_switch_blocks_a2(db, user, company):
    """When a company has autonomy disabled, all A2 actions remain pending."""
    
    # Disable autonomy on company
    settings = company.autonomous_settings
    settings.allow_outreach = False
    await db.commit()
    
    # Try to execute A2 action
    action = {
        "type": "outreach",
        "template_version_id": uuid4(),
    }
    
    result = await ActionExecutor.execute_actions(
        [action],
        user=user,
        db=db,
        autonomous=True,
        approved=True,  # Approved locally
    )
    
    # Still blocked by company setting
    assert result[0]["status"] == "pending"
    assert "disabled by tenant" in result[0].get("result", "")
```

### Test: Outreach Only to Candidates in Tenant's Pool

```python
async def test_outreach_blocked_candidate_not_in_pool(db, user, tenant, other_tenant):
    """An outreach action cannot send to a candidate not in the tenant's pool."""
    
    # Create candidate in other_tenant's pool
    other_pool = CandidatePool(tenant_id=other_tenant.id)
    candidate = Candidate(id=uuid4(), pool_id=other_pool.id)
    db.add_all([other_pool, candidate])
    await db.commit()
    
    # Tenant tries to send outreach to that candidate
    action = {
        "type": "outreach",
        "candidate_id": candidate.id,
        "template_version_id": uuid4(),
    }
    
    result = await execute_outreach_action(action, user, tenant, db)
    assert result["status"] == "blocked"
    assert "not in pool" in result["result"]
```

---

## 6. BUILD SEQUENCE: 3-4 Sequential Jobs

### Job 1: Pending-Action Store & Approval APIs (1–2 days)

**Files to create/modify**:
- `backend/app/models/pending_action.py` (new)
  - `PendingAction` model with state machine, indexes, relationships
  - Alembic migration: `0051_pending_actions_table.py`
- `backend/app/api/v1/pending_actions.py` (new)
  - `POST /chat/actions/approve`
  - `POST /chat/actions/reject`
  - `POST /chat/actions/edit-and-reapprove`
  - `GET /chat/actions/pending` (refactor from chat_actions.py)
- `backend/app/services/pending_action_service.py` (new)
  - Approve/reject/edit logic
  - Audit trail integration
- Modify `backend/app/api/v1/chat_actions.py`
  - `/chat/actions/confirm` now inserts `pending_actions` row

**Gate tests**:
- `test_pending_action_state_transitions.py`
- `test_pending_action_approval_single_use.py`
- `test_pending_action_expires.py`

**Schema changes**:
- New table: `pending_actions` (see § 1.2)
- New indices: 5 indices on `pending_actions`

### Job 2: Outreach Templates & Versioning (1–2 days)

**Files to create/modify**:
- `backend/app/models/outreach_template.py` (new)
  - `OutreachTemplate` model
  - `OutreachTemplateVersion` model
  - Version numbering, approval flow, audit trail
  - Alembic migration: `0052_outreach_templates_tables.py`
- `backend/app/api/v1/outreach_templates.py` (new)
  - CRUD endpoints (§ 2.3)
  - Template versioning & approval
- `backend/app/services/outreach_template_service.py` (new)
  - Render templates (Jinja2) with variable substitution
  - Version approval/rejection logic
  - Audit trail for version changes
- Modify `backend/app/core/email_service.py`
  - Add `send_raw_email(to_address, subject, html_body, from_address, from_name, reply_to)` method
    (currently only template-based sends)

**Gate tests**:
- `test_outreach_template_versioning.py`
- `test_outreach_template_approval_state_machine.py`
- `test_outreach_template_render_with_variables.py`
- `test_outreach_template_only_approved_versions_live.py`

**Schema changes**:
- New table: `outreach_templates`
- New table: `outreach_template_versions`
- New indices: 4 indices on each table

### Job 3: Channel Provider Interface & Email Channel (1 day)

**Files to create/modify**:
- `backend/app/channels/channel_provider.py` (new)
  - Abstract `ChannelProvider` base class (§ 4.1)
  - `SendResult` dataclass
- `backend/app/channels/email_channel.py` (new)
  - `EmailChannel` implementation using `EmailService`
- `backend/app/channels/whatsapp_channel.py` (new)
  - `WhatsAppChannel` stub with fail-closed behavior
- `backend/app/channels/__init__.py` (new)
  - `ChannelRegistry` singleton
  - `get_channel(name)` helper

**Gate tests**:
- `test_email_channel_send.py`
- `test_whatsapp_channel_not_configured.py`
- `test_channel_registry_lookup.py`

**Schema changes**: None (purely application logic)

### Job 4: Outreach Action Handler & Integration (1–2 days)

**Files to create/modify**:
- Modify `backend/app/agents/authority.py`
  - Add `"outreach": ActionTier.ACT` to `_TIER_BY_TYPE`
- `backend/app/services/outreach_action_handler.py` (new)
  - Handler for `type='outreach'`
  - Implements verification (§ 3.4), rendering, sending, audit trail
  - Respects tenant kill switch (autonomous_settings)
  - Enforces pool membership check
- Modify `backend/app/services/action_handlers.py`
  - Register `outreach` handler
- Modify `backend/app/models/chat.py` or create `backend/app/models/outreach_evidence.py`
  - Audit trail entries for outreach sends (optional new table if audit_trail insufficient)

**Gate tests** (from § 5):
- `test_phase5_safety_gates.py` (all 5 gates)
- `test_outreach_action_a2_tier_classification.py`
- `test_outreach_action_respects_tenant_kill_switch.py`
- `test_outreach_identifies_sender_as_ai_assistant.py`

**Schema changes**:
- Alembic migration: `0053_outreach_action_audit_events.py` (optional new audit table)
  - Or add new event types to existing `audit_trail` table

---

## 7. GAP ANALYSIS: Plan of Record (04-agent-build-plan.md)

### Gaps This Design Does NOT Cover

1. **Gap 2: Candidate Response Handling** (Phase 6–7)
   - How outreach actions relate to inbound candidate replies
   - Reply parsing, intent classification, follow-up flows
   - **This design**: Covers send only; inbound out of scope for Phase 5.

2. **Gap 4: Persistent Action State** (Beyond Phase 5)
   - Re-queueing, retries, dead-letter handling
   - Long-running outreach campaigns (send to cohort over time)
   - **This design**: Covers single pending action; campaign orchestration deferred.

3. **Approval Delegation & Groups** (Future)
   - Today: `approved_by_id` is a single user (admin).
   - Future: approval groups, vote-based approval (e.g., 2 of 3 admins), role-based routing.
   - **This design**: Single approver; extensible via `approval_group_id` FK if needed later.

4. **A2 Action Scheduling** (Future)
   - `options.schedule_send_at` is designed but not implemented.
   - Requires async job queue (Celery, APScheduler) to defer execution.
   - **This design**: Payload field present; execution logic deferred.

---

## 8. Implementation Notes

### 8.1 Jinja2 Template Safety

Outreach templates use Jinja2 for rendering. **Safety rules**:

- Whitelist variables: only `{{candidate_name}}`, `{{role_title}}`, `{{agency_name}}`, `{{recruiter_name}}` allowed.
- Disable Jinja2 extensions (no macros, no imports).
- Sanitize rendered output before sending (no HTML injection).

```python
env = jinja2.Environment(
    autoescape=True,  # Escape HTML
)
env.globals = {allowed_vars...}  # Whitelist
# No extensions
```

### 8.2 Product Rule: Sender Identification

Every outreach email must include footer:

```
---
This email was sent on behalf of [{{agency_name}}] by an AI assistant operating under the direction of [{{recruiter_name}}].
```

Enforce in `outreach_action_handler.py`:

```python
if "ai_assistant" not in rendered_body.lower():
    raise ValueError("Template must identify sender as AI assistant")
```

### 8.3 Tenant Kill Switch Integration

Outreach respects existing `AutonomousSettings.allow_outreach` (or similar flag).

Before executing `type='outreach'`:

```python
settings = await db.get(AutonomousSettings, (tenant_id,))
if not settings.allow_outreach:
    return {"status": "pending", "result": "Outreach disabled by tenant"}
```

### 8.4 Audit Trail Events

New event types for `AuditTrail.event_type`:

- `outreach_template_created`
- `outreach_template_version_submitted`
- `outreach_template_version_approved`
- `outreach_template_version_rejected`
- `outreach_sent`
- `pending_action_approved`
- `pending_action_rejected`

---

## 9. Future Extensions (Post-Phase 5)

1. **Approval Workflows**: Route actions to specific roles (e.g., "Legal" approval required for certain templates).
2. **Campaign Execution**: Batch send outreach to cohorts with retry logic.
3. **Inbound Integration**: Link outreach sends to candidate responses; track open rates, click tracking.
4. **Additional Channels**: SMS, Slack, Teams, etc., via `ChannelProvider` interface.
5. **Template Analytics**: Track which templates have highest engagement, approval/rejection rates.

---

## 10. References

- **Authority Tiers** (Phase 0): `backend/app/agents/authority.py`
- **Action Executor** (Phase 0): `backend/app/agents/action_executor.py`
- **Existing Action Flow** (Phase 4): `backend/app/api/v1/chat_actions.py`
- **ChatMessage Model** (Phase 4): `backend/app/models/chat.py:77–91`
- **Audit Trail** (Phase 3): `backend/app/models/audit.py`
- **Agent Config** (Phase 4): `backend/app/models/agent_config.py` (approval/versioning pattern)
- **Email Service**: `backend/app/core/email_service.py`
- **Candidate Notification Worker** (Phase 1): `backend/app/workers/candidate_notification.py`
- **Email Ingestion** (Phase 2): `backend/app/workers/email_ingestion.py`

---

**Author**: Claude Haiku 4.5  
**Date**: 2026-12-06  
**Branch**: fix/build-breakages
