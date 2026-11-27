"""Domain enumerations shared by models, schemas and services.

They are stored as VARCHAR with CHECK constraints rather than native Postgres ENUM types:
adding a value to a native enum needs a non-transactional `ALTER TYPE`, which makes
migrations awkward, while a CHECK constraint can be changed inside a normal migration.
"""

from enum import StrEnum


class UserRole(StrEnum):
    ADMIN = "admin"
    MANAGER = "manager"
    SALES_REP = "sales_rep"


class LeadStage(StrEnum):
    NEW = "new"
    QUALIFIED = "qualified"
    CONTACTED = "contacted"
    MEETING_SCHEDULED = "meeting_scheduled"
    PROPOSAL = "proposal"
    WON = "won"
    LOST = "lost"


# The forward path through the pipeline. "lost" can be reached from any open stage and is
# deliberately not part of the funnel.
FUNNEL_STAGES: tuple[LeadStage, ...] = (
    LeadStage.NEW,
    LeadStage.QUALIFIED,
    LeadStage.CONTACTED,
    LeadStage.MEETING_SCHEDULED,
    LeadStage.PROPOSAL,
    LeadStage.WON,
)


class LeadSource(StrEnum):
    INBOUND = "inbound"
    OUTBOUND = "outbound"
    REFERRAL = "referral"
    EVENT = "event"
    PARTNER = "partner"
    WEBSITE = "website"
    CSV_IMPORT = "csv_import"
    MANUAL = "manual"


class Seniority(StrEnum):
    C_LEVEL = "c_level"
    VP = "vp"
    DIRECTOR = "director"
    MANAGER = "manager"
    INDIVIDUAL_CONTRIBUTOR = "individual_contributor"
    UNKNOWN = "unknown"


class StageChangeSource(StrEnum):
    USER = "user"
    APPROVED_ACTION = "approved_action"
    IMPORT = "import"
    SYSTEM = "system"


class DataSource(StrEnum):
    SYNTHETIC = "synthetic"
    PUBLIC_DATASET = "public_dataset"
    IMPORT = "import"
    MANUAL = "manual"


class InsightKind(StrEnum):
    CHALLENGE = "challenge"
    BUYING_SIGNAL = "buying_signal"
    SUMMARY = "summary"


class Provenance(StrEnum):
    """Where a piece of company information came from.

    `dataset` facts were supplied by a dataset or a user; `ai_generated` content is an
    inference and must always be presented to users as such.
    """

    DATASET = "dataset"
    AI_GENERATED = "ai_generated"


class ScoringMethod(StrEnum):
    RULES = "rules"
    AI = "ai"
    HYBRID = "hybrid"


class Qualification(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class AIStatus(StrEnum):
    OK = "ok"
    # The AI part was requested but failed; the result is based on rules only.
    UNAVAILABLE = "unavailable"
    NOT_USED = "not_used"


class EmailType(StrEnum):
    COLD_OUTREACH = "cold_outreach"
    FOLLOW_UP = "follow_up"
    MEETING_REQUEST = "meeting_request"
    PRODUCT_INTRODUCTION = "product_introduction"
    RE_ENGAGEMENT = "re_engagement"


class EmailTone(StrEnum):
    PROFESSIONAL = "professional"
    FRIENDLY = "friendly"
    CONCISE = "concise"
    CONSULTATIVE = "consultative"


class DraftStatus(StrEnum):
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"


class TaskPriority(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


class TaskStatus(StrEnum):
    OPEN = "open"
    DONE = "done"
    CANCELLED = "cancelled"


class Origin(StrEnum):
    MANUAL = "manual"
    AGENT = "agent"


class ApprovalActionType(StrEnum):
    UPDATE_LEAD_STATUS = "update_lead_status"
    CREATE_FOLLOW_UP = "create_follow_up"
    ASSIGN_LEAD = "assign_lead"
    APPROVE_OUTREACH_DRAFT = "approve_outreach_draft"
    BULK_QUALIFY = "bulk_qualify"


class ApprovalStatus(StrEnum):
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTED = "executed"
    FAILED = "failed"


class ActorType(StrEnum):
    USER = "user"
    AGENT = "agent"
    SYSTEM = "system"


class AgentRunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"


class TraceKind(StrEnum):
    NODE = "node"
    LLM = "llm"
    TOOL = "tool"
    GUARD = "guard"
    ERROR = "error"


class TraceStatus(StrEnum):
    OK = "ok"
    ERROR = "error"
    REFUSED = "refused"


class EvaluationSuite(StrEnum):
    SCORING = "scoring"
    OUTREACH = "outreach"
    AGENT = "agent"


class EvaluationRunStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
