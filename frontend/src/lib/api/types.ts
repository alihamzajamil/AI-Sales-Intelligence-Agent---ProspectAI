import type { components } from './schema'

type Schemas = components['schemas']

export type User = Schemas['UserRead']
export type UserRole = Schemas['UserRole']
export type UserSummary = Schemas['UserSummary']

export type LeadListItem = Schemas['LeadListItem']
export type LeadDetail = Schemas['LeadDetail']
export type LeadCreate = Schemas['LeadCreate']
export type LeadUpdate = Schemas['LeadUpdate']
export type LeadStage = Schemas['LeadStage']
export type LeadSource = Schemas['LeadSource']
export type Seniority = Schemas['Seniority']
export type Qualification = Schemas['Qualification']
export type ImportReport = Schemas['ImportReport']

export type CompanyListItem = Schemas['CompanyListItem']
export type CompanyRead = Schemas['CompanyRead']
export type CompanyCreate = Schemas['CompanyCreate']
export type CompanyInsight = Schemas['CompanyInsightRead']
export type CompanySearchResponse = Schemas['CompanySearchResponse']

export type LeadScore = Schemas['LeadScoreRead']
export type CriterionResult = Schemas['CriterionResult']
export type ScoringMethod = Schemas['ScoringMethod']
export type ScoringProfile = Schemas['ScoringProfileRead']
export type ScoringConfig = Schemas['ScoringConfig']
export type CriterionWeights = Schemas['CriterionWeights']

export type Draft = Schemas['DraftRead']
export type DraftStatus = Schemas['DraftStatus']
export type EmailType = Schemas['EmailType']
export type EmailTone = Schemas['EmailTone']

export type FollowUp = Schemas['FollowUpRead']
export type TaskPriority = Schemas['TaskPriority']
export type TaskStatus = Schemas['TaskStatus']

export type Approval = Schemas['ApprovalRead']
export type ApprovalDetail = Schemas['ApprovalDetail']
export type ApprovalStatus = Schemas['ApprovalStatus']
export type ApprovalActionType = Schemas['ApprovalActionType']
export type AuditEntry = Schemas['AuditEntry']

export type AgentRun = Schemas['AgentRunRead']
export type AgentRunStatus = Schemas['AgentRunStatus']
export type TraceStep = Schemas['TraceStepRead']

export type EvaluationRun = Schemas['EvaluationRunRead']
export type EvaluationResult = Schemas['EvaluationResultRead']
export type EvaluationSuite = Schemas['EvaluationSuite']

export type PipelineSummary = Schemas['PipelineSummary']
export type DashboardSummary = Schemas['DashboardSummary']
export type AIActivityItem = Schemas['AIActivityItem']
export type AIStatus = Schemas['app__api__v1__ai__AIStatus']
