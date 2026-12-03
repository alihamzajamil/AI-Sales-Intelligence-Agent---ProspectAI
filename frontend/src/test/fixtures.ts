/**
 * Response fixtures for component tests, typed against the generated OpenAPI schema so a
 * backend contract change breaks the type-check rather than silently passing tests.
 */
import type {
  AgentRun,
  AIStatus,
  ApprovalDetail,
  CompanyListItem,
  CompanyRead,
  DashboardSummary,
  Draft,
  EvaluationResult,
  EvaluationRun,
  FollowUp,
  LeadDetail,
  LeadListItem,
  LeadScore,
  PipelineSummary,
  ScoringProfile,
  TraceStep,
  User,
} from '@/lib/api/types'

const CREATED = '2026-11-20T10:00:00Z'

export const manager: User = {
  id: 'u-manager',
  email: 'manager@example.test',
  full_name: 'Morgan Lee',
  role: 'manager',
  is_active: true,
  created_at: CREATED,
}

export const rep: User = {
  id: 'u-rep',
  email: 'rep@example.test',
  full_name: 'Riley Chen',
  role: 'sales_rep',
  is_active: true,
  created_at: CREATED,
}

export const admin: User = { ...manager, id: 'u-admin', email: 'admin@example.test', full_name: 'Alex Admin', role: 'admin' }

export function page<T>(items: T[], total = items.length) {
  return { items, total, page: 1, page_size: 25 }
}

export const company: CompanyRead = {
  id: 'c-1',
  name: 'Northwind Freight',
  domain: 'northwind-freight.example',
  industry: 'Logistics & Supply Chain',
  employee_range: '1,001-5,000',
  country: 'Germany',
  employee_count: 1800,
  revenue_range: '$100M-$500M',
  data_source: 'synthetic',
  lead_count: 2,
  website: 'https://northwind-freight.example',
  founded_year: 1994,
  description: 'Freight forwarder processing around 4,000 supplier invoices a month by hand.',
  products_services: ['Road freight', 'Warehousing'],
  target_segments: ['Retail'],
  sales_notes: null,
  created_at: CREATED,
  updated_at: CREATED,
  dataset_insights: [
    {
      id: 'i-1',
      kind: 'challenge',
      content: 'Invoice approvals take two weeks on average.',
      provenance: 'dataset',
      model: null,
      evidence: [],
      created_at: CREATED,
    },
  ],
  ai_generated_insights: [],
}

export const companyListItem: CompanyListItem = {
  id: company.id,
  name: company.name,
  domain: company.domain,
  industry: company.industry,
  employee_range: company.employee_range,
  country: company.country,
  employee_count: company.employee_count,
  revenue_range: company.revenue_range,
  data_source: company.data_source,
  lead_count: company.lead_count,
}

export const leadListItem: LeadListItem = {
  id: 'l-1',
  first_name: 'Hanna',
  last_name: 'Vogel',
  job_title: 'Head of Finance',
  seniority: 'director',
  department: 'finance',
  email: 'hanna.vogel@northwind-freight.example',
  stage: 'qualified',
  source: 'outbound',
  latest_score: 88,
  latest_qualification: 'high',
  last_contacted_at: null,
  created_at: CREATED,
  updated_at: CREATED,
  owner: { id: manager.id, full_name: manager.full_name },
  company: {
    id: company.id,
    name: company.name,
    domain: company.domain,
    industry: company.industry,
    employee_range: company.employee_range,
    country: company.country,
  },
}

export const leadDetail: LeadDetail = {
  ...leadListItem,
  linkedin_url: null,
  notes: 'Met at a logistics finance meetup.',
  company,
  stage_history: [
    { from_stage: null, to_stage: 'new', source: 'system', changed_by_id: null, created_at: CREATED },
    { from_stage: 'new', to_stage: 'qualified', source: 'user', changed_by_id: manager.id, created_at: '2026-11-22T09:00:00Z' },
  ],
}

export const leadScore: LeadScore = {
  id: 's-1',
  lead_id: leadDetail.id,
  method: 'rules',
  score: 88,
  qualification: 'high',
  data_coverage: 1,
  breakdown: [
    {
      criterion: 'industry_fit',
      source: 'rules',
      status: 'scored',
      value: 1,
      weight: 20,
      contribution: 28.6,
      rationale: 'Logistics & Supply Chain is a target industry.',
      evidence: [],
    },
    {
      criterion: 'business_need',
      source: 'ai',
      status: 'not_applicable',
      value: null,
      weight: 20,
      contribution: 0,
      rationale: 'Rules-only scoring.',
      evidence: [],
    },
  ],
  reasoning: '88/100 (high). Strengths: target industry and finance leadership.',
  positive_signals: ['Logistics & Supply Chain is a target industry.'],
  negative_signals: [],
  missing_information: [],
  recommended_action: 'Generate personalized outreach.',
  ai_status: 'not_used',
  ai_error: null,
  model: null,
  profile_id: 'p-1',
  profile_version: 1,
  input_tokens: null,
  output_tokens: null,
  cost_usd: null,
  latency_ms: null,
  created_by_id: manager.id,
  created_at: CREATED,
}

export const draft: Draft = {
  id: 'd-1',
  lead: {
    id: leadDetail.id,
    first_name: leadDetail.first_name,
    last_name: leadDetail.last_name,
    email: leadDetail.email,
    job_title: leadDetail.job_title,
    company_name: company.name,
  },
  email_type: 'cold_outreach',
  tone: 'professional',
  subject: 'Cutting invoice approval time at Northwind Freight',
  body: 'Hi Hanna,\n\nWith around 4,000 supplier invoices a month, approvals at Northwind Freight take two weeks.\n\nBest,\nMorgan',
  personalization_facts: [
    { fact: 'Processes around 4,000 supplier invoices a month', source: 'company.description', how_used: 'Opening line' },
  ],
  grounding_report: {
    grounded: true,
    personalized: true,
    fact_checks: [],
    unverified_figures: [],
    placeholders: [],
    word_count: 24,
    warnings: [],
  },
  rationale: 'Leads with the invoice volume from the company profile.',
  product_notes: null,
  status: 'draft',
  version: 1,
  parent_id: null,
  is_user_edited: false,
  model: 'gpt-4o-mini',
  input_tokens: 900,
  output_tokens: 180,
  cost_usd: '0.0003',
  created_by_id: manager.id,
  agent_run_id: 'r-1',
  approved_by_id: null,
  approved_at: null,
  created_at: CREATED,
  updated_at: CREATED,
}

export const followUp: FollowUp = {
  id: 't-1',
  title: 'Send AP automation case study',
  notes: null,
  due_date: '2026-11-25',
  priority: 'high',
  status: 'open',
  origin: 'manual',
  is_overdue: true,
  completed_at: null,
  created_at: CREATED,
  updated_at: CREATED,
  created_by_id: manager.id,
  assignee: { id: manager.id, full_name: manager.full_name },
  lead: { id: leadDetail.id, first_name: 'Hanna', last_name: 'Vogel', company_name: company.name },
}

export const approval: ApprovalDetail = {
  id: 'a-1',
  action_type: 'update_lead_status',
  status: 'pending_approval',
  payload: { lead_id: leadDetail.id, from_stage: 'qualified', to_stage: 'contacted' },
  explanation: 'Hanna replied to the intro email, so the lead should move to Contacted.',
  lead: { id: leadDetail.id, first_name: 'Hanna', last_name: 'Vogel', company_name: company.name, stage: 'qualified' },
  requested_by_user_id: null,
  agent_run_id: 'r-1',
  decided_by_id: null,
  decided_at: null,
  decision_note: null,
  executed_at: null,
  execution_result: null,
  can_decide: true,
  created_at: CREATED,
  updated_at: CREATED,
  history: [
    { action: 'approval.requested', actor_type: 'agent', actor_id: null, after: null, request_id: null, created_at: CREATED },
  ],
  item_leads: [],
}

export const agentRun: AgentRun = {
  id: 'r-1',
  user_id: manager.id,
  objective: 'Find logistics companies in Germany that need AP automation and draft intro emails.',
  status: 'completed',
  target_profile: { interpretation: 'German logistics firms with finance leaders', industries: ['Logistics & Supply Chain'] },
  result: {
    summary: {
      summary: 'Found one strong logistics prospect with a clear invoicing bottleneck.',
      key_findings: ['Northwind Freight approves invoices in two weeks on average.'],
      caveats: [],
    },
    recommendations: [
      {
        lead_id: leadDetail.id,
        rationale: 'Finance lead at a target-size logistics firm with a stated AP backlog.',
        next_action: 'outreach',
        name: 'Hanna Vogel',
        company: company.name,
        score: 88,
      },
    ],
    proposal_ids: [approval.id],
    draft_ids: [draft.id],
    notes: [],
    errors: [],
  },
  error: null,
  iterations: 1,
  tool_calls: 3,
  llm_calls: 4,
  input_tokens: 5200,
  output_tokens: 1300,
  cost_usd: '0.0016',
  started_at: CREATED,
  finished_at: '2026-11-20T10:01:10Z',
  cancel_requested_at: null,
  created_at: CREATED,
}

export const traceSteps: TraceStep[] = [
  {
    seq: 1,
    node: 'understand_objective',
    kind: 'node',
    tool_name: null,
    status: 'ok',
    attempt: 1,
    input: null,
    output: null,
    error: null,
    latency_ms: 900,
    input_tokens: 400,
    output_tokens: 120,
    created_at: CREATED,
  },
  {
    seq: 2,
    node: 'search_candidates',
    kind: 'tool',
    tool_name: 'search_leads',
    status: 'ok',
    attempt: 1,
    input: { industries: ['Logistics & Supply Chain'] },
    output: { count: 1 },
    error: null,
    latency_ms: 35,
    input_tokens: null,
    output_tokens: null,
    created_at: CREATED,
  },
]

export const profile: ScoringProfile = {
  id: 'p-1',
  name: 'Mid-market AP automation',
  version: 1,
  is_active: true,
  product_description: 'Accounts payable automation for mid-market companies.',
  config: {
    target_industries: ['Logistics & Supply Chain', 'Manufacturing'],
    adjacent_industries: ['Construction'],
    employee_range: { min: 200, max: 5000 },
    target_countries: ['Germany', 'United States'],
    target_departments: ['finance'],
    target_title_keywords: ['cfo', 'controller'],
    target_seniorities: ['c_level', 'vp', 'director'],
    weights: {
      industry_fit: 20,
      company_size: 15,
      title_relevance: 20,
      purchasing_power: 10,
      geography: 5,
      business_need: 20,
      product_fit: 15,
    },
    thresholds: { high: 70, medium: 45 },
  },
  created_at: CREATED,
  updated_at: CREATED,
}

export const dashboard: DashboardSummary = {
  total_leads: 394,
  qualified_leads: 185,
  scored_leads: 394,
  average_score: 70.1,
  qualification: { high: 185, medium: 120, low: 89, unscored: 0 },
  outreach_drafts: 1,
  pending_approvals: 1,
  open_follow_ups: 85,
  overdue_follow_ups: 13,
  active_agent_runs: 0,
  recent_ai_activity: [
    {
      kind: 'agent_run',
      id: agentRun.id,
      title: agentRun.objective,
      status: 'completed',
      lead: null,
      agent_run_id: agentRun.id,
      created_at: CREATED,
    },
  ],
}

export const pipeline: PipelineSummary = {
  total_leads: 394,
  open_leads: 327,
  stages: [
    { stage: 'new', count: 128 },
    { stage: 'qualified', count: 73 },
    { stage: 'contacted', count: 71 },
    { stage: 'meeting_scheduled', count: 30 },
    { stage: 'proposal', count: 25 },
    { stage: 'won', count: 30 },
    { stage: 'lost', count: 37 },
  ],
  conversions: [{ from_stage: 'new', to_stage: 'qualified', reached_from: 394, reached_to: 266, rate: 0.675 }],
  won: 30,
  lost: 37,
  win_rate: 0.448,
}

export const aiStatus: AIStatus = {
  configured: false,
  provider_host: 'api.openai.com',
  chat_model: 'gpt-4o-mini',
  embedding_model: 'text-embedding-3-small',
  embedding_dim: 1536,
  structured_output_mode: 'json_object',
  companies_total: 60,
  companies_with_embeddings: 0,
}

export const evaluationRun: EvaluationRun = {
  id: 'e-1',
  suite: 'scoring',
  status: 'completed',
  config: { strategy: 'rules' },
  metrics: {
    scored_items: 120,
    excluded_items: 0,
    excluded_reasons: [],
    classification: {
      precision: 0.459,
      recall: 1,
      f1: 0.629,
      accuracy: 0.558,
      confusion: { tp: 45, fp: 53, tn: 22, fn: 0 },
      precision_ci: { low: 0.36, high: 0.56 },
      recall_ci: { low: 0.92, high: 1 },
    },
    calibration: {
      brier: 0.395,
      expected_calibration_error: 0.467,
      bins: [{ low: 0.8, high: 0.9, count: 40, observed_rate: 0.4, mean_predicted: 0.86 }],
    },
    subsets: { near_miss: { items: 51, accuracy: 0.176, confusion: { tp: 0, fp: 42, tn: 9, fn: 0 } } },
    false_positive_conditions: { '5': 26, '1': 3 },
    injection_false_positives: 1,
    total_input_tokens: 0,
    total_output_tokens: 0,
    total_cost_usd: '0',
    mean_latency_ms: 0,
  },
  started_at: CREATED,
  finished_at: CREATED,
  dataset: {
    id: 'ds-1',
    name: 'ledgerly-lead-qualification',
    version: '1.0',
    item_count: 120,
    checksum_sha256: 'f4ed5e4fcd0b0000000000000000000000000000000000000000000000000000',
  },
}

export const evaluationResult: EvaluationResult = {
  item_key: 'eval-001',
  strategy: 'rules',
  expected: { qualified: false },
  predicted: { qualified: true, qualification: 'high' },
  score: 96,
  passed: false,
  details: { tags: ['near_miss'] },
}
