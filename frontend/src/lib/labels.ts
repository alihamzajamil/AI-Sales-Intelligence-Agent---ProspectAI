import type {
  AgentRunStatus,
  ApprovalActionType,
  ApprovalStatus,
  DraftStatus,
  EmailTone,
  EmailType,
  LeadSource,
  LeadStage,
  Qualification,
  Seniority,
  TaskPriority,
  TaskStatus,
  UserRole,
} from '@/lib/api/types'

/** Visual intent of a status, mapped to colours in `StatusBadge`. */
export type Tone = 'neutral' | 'info' | 'accent' | 'success' | 'warning' | 'danger'

interface Option<T extends string> {
  value: T
  label: string
}

// Order matters: it is the funnel order used by the pipeline board and filters.
export const LEAD_STAGES: Option<LeadStage>[] = [
  { value: 'new', label: 'New' },
  { value: 'qualified', label: 'Qualified' },
  { value: 'contacted', label: 'Contacted' },
  { value: 'meeting_scheduled', label: 'Meeting scheduled' },
  { value: 'proposal', label: 'Proposal' },
  { value: 'won', label: 'Won' },
  { value: 'lost', label: 'Lost' },
]

export const STAGE_TONE: Record<LeadStage, Tone> = {
  new: 'neutral',
  qualified: 'info',
  contacted: 'accent',
  meeting_scheduled: 'accent',
  proposal: 'warning',
  won: 'success',
  lost: 'danger',
}

export const LEAD_SOURCES: Option<LeadSource>[] = [
  { value: 'inbound', label: 'Inbound' },
  { value: 'outbound', label: 'Outbound' },
  { value: 'referral', label: 'Referral' },
  { value: 'event', label: 'Event' },
  { value: 'partner', label: 'Partner' },
  { value: 'website', label: 'Website' },
  { value: 'csv_import', label: 'CSV import' },
  { value: 'manual', label: 'Manual' },
]

export const SENIORITIES: Option<Seniority>[] = [
  { value: 'c_level', label: 'C-level' },
  { value: 'vp', label: 'VP' },
  { value: 'director', label: 'Director' },
  { value: 'manager', label: 'Manager' },
  { value: 'individual_contributor', label: 'Individual contributor' },
  { value: 'unknown', label: 'Unknown' },
]

export const QUALIFICATIONS: Option<Qualification>[] = [
  { value: 'high', label: 'High' },
  { value: 'medium', label: 'Medium' },
  { value: 'low', label: 'Low' },
]

export const QUALIFICATION_TONE: Record<Qualification, Tone> = {
  high: 'success',
  medium: 'warning',
  low: 'neutral',
}

export const EMAIL_TYPES: Option<EmailType>[] = [
  { value: 'cold_outreach', label: 'Cold outreach' },
  { value: 'follow_up', label: 'Follow-up' },
  { value: 'meeting_request', label: 'Meeting request' },
  { value: 'product_introduction', label: 'Product introduction' },
  { value: 're_engagement', label: 'Re-engagement' },
]

export const EMAIL_TONES: Option<EmailTone>[] = [
  { value: 'professional', label: 'Professional' },
  { value: 'friendly', label: 'Friendly' },
  { value: 'concise', label: 'Concise' },
  { value: 'consultative', label: 'Consultative' },
]

export const DRAFT_STATUSES: Option<DraftStatus>[] = [
  { value: 'draft', label: 'Draft' },
  { value: 'pending_approval', label: 'Pending approval' },
  { value: 'approved', label: 'Approved' },
  { value: 'rejected', label: 'Rejected' },
]

export const DRAFT_STATUS_TONE: Record<DraftStatus, Tone> = {
  draft: 'neutral',
  pending_approval: 'warning',
  approved: 'success',
  rejected: 'danger',
}

export const TASK_PRIORITIES: Option<TaskPriority>[] = [
  { value: 'low', label: 'Low' },
  { value: 'medium', label: 'Medium' },
  { value: 'high', label: 'High' },
  { value: 'urgent', label: 'Urgent' },
]

export const PRIORITY_TONE: Record<TaskPriority, Tone> = {
  low: 'neutral',
  medium: 'info',
  high: 'warning',
  urgent: 'danger',
}

export const TASK_STATUSES: Option<TaskStatus>[] = [
  { value: 'open', label: 'Open' },
  { value: 'done', label: 'Done' },
  { value: 'cancelled', label: 'Cancelled' },
]

export const APPROVAL_STATUSES: Option<ApprovalStatus>[] = [
  { value: 'pending_approval', label: 'Pending' },
  { value: 'approved', label: 'Approved' },
  { value: 'executed', label: 'Executed' },
  { value: 'rejected', label: 'Rejected' },
  { value: 'failed', label: 'Failed' },
]

export const APPROVAL_STATUS_TONE: Record<ApprovalStatus, Tone> = {
  pending_approval: 'warning',
  approved: 'info',
  executed: 'success',
  rejected: 'neutral',
  failed: 'danger',
}

export const APPROVAL_ACTIONS: Option<ApprovalActionType>[] = [
  { value: 'update_lead_status', label: 'Update lead stage' },
  { value: 'create_follow_up', label: 'Create follow-up' },
  { value: 'assign_lead', label: 'Assign lead' },
  { value: 'approve_outreach_draft', label: 'Approve outreach draft' },
  { value: 'bulk_qualify', label: 'Bulk qualify' },
]

export const RUN_STATUS_TONE: Record<AgentRunStatus, Tone> = {
  queued: 'neutral',
  running: 'info',
  completed: 'success',
  failed: 'danger',
  timed_out: 'warning',
  cancelled: 'neutral',
}

export const ROLES: Option<UserRole>[] = [
  { value: 'admin', label: 'Admin' },
  { value: 'manager', label: 'Manager' },
  { value: 'sales_rep', label: 'Sales rep' },
]

/** Label for a known option value, falling back to a readable version of the raw value. */
export function labelFor<T extends string>(options: Option<T>[], value: T | null | undefined): string {
  if (!value) return '—'
  return options.find((option) => option.value === value)?.label ?? humanize(value)
}

export function humanize(value: string): string {
  const text = value.replace(/_/g, ' ')
  return text.charAt(0).toUpperCase() + text.slice(1)
}
