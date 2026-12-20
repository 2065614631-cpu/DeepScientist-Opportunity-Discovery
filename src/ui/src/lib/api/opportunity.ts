import { apiClient } from './client'

export type OpportunityProfile = {
  name: string
  research_profile: string
  research_directions: string[]
  lab_capabilities: string
  constraints: string
  sources: string[]
  experimental_only: boolean
  lookback_hours: number
  opportunity_window_hours: number
  opportunity_pool_size: number
  top_leads: number
  deep_scout_limit: number
  interval_minutes: number
  auto_loop: boolean
  minimum_research_fit: number
  minimum_evidence_quality: number
  diversity_lambda: number
  analysis_model: string
  request_delay_seconds: number
  updated_at?: string
}

export type OpportunityLoop = {
  enabled: boolean
  running: boolean
  current_stage: string
  current_detail: string
  next_run_at: string | null
  last_cycle_at: string | null
  last_success_at: string | null
  last_error: string | null
  cycle_count: number
  interval_minutes?: number
}

export type OpportunityMonitor = {
  last_successful_run_at: string | null
  last_attempt_at: string | null
  last_error: string | null
  last_discovered: number | null
  last_new_scored: number | null
  pending_entries: number
}

export type PaperScores = {
  research_fit?: number
  novelty?: number
  technicality?: number
  implication?: number
  evidence_quality?: number
  actionability?: number
  presentation?: number
  language_quality?: number
  communication?: number
}

export type OpportunityReplay = {
  label?: string
  date?: string
  source?: string
  kind?: string
  source_report?: string
  note?: string
  imported_at?: string
}

export type OpportunityPaper = {
  arxiv_id: string
  title: string
  title_zh?: string | null
  authors?: string[]
  listed_at?: string | null
  submitted_at?: string | null
  canonical_url?: string | null
  source_category?: string | null
  source_categories?: string[]
  source_list_url?: string | null
  status?: string | null
  article_type?: string | null
  screen_confidence?: string | null
  experimental_basis?: string | null
  tags?: string[]
  materials?: string[]
  methods?: string[]
  summary_zh?: string | null
  group_relevance?: string | null
  evidence_caveat?: string | null
  follow_up_question?: string | null
  scores?: PaperScores
  overall_score_100?: number | null
  eligible?: boolean
  flags?: string[]
  evidence_level?: string | null
  screen_error?: string | null
  detail_error?: string | null
  fetched_at?: string | null
  scored_at?: string | null
  replay?: OpportunityReplay | null
}

export type OpportunitySource = { title: string; url: string }

export type OpportunityPriorWork = {
  title: string
  url: string
  relation: string
}

export type OpportunityLiteratureHit = {
  arxiv_id?: string
  title?: string
  abstract?: string
  published?: string
  url?: string
  query?: string
}

export type OpportunityLiteratureSearch = {
  queries?: string[]
  hits?: OpportunityLiteratureHit[]
  errors?: string[]
  coverage?: unknown[]
  raw_hit_count?: number
  unique_hit_count?: number
  started_at?: string
  finished_at?: string
}

export type OpportunityAssessment = {
  feasibility_score?: number
  novelty_score?: number
  impact_score?: number
  fit_score?: number
  verdict?: string
  confidence?: string
  rationale?: string
  literature_assessment?: string
  novelty_assessment?: string
  feasibility_assessment?: string
  sample_requirements?: string
  recommended_experiment?: string
  risks?: string[]
  open_questions?: string[]
  sources?: OpportunitySource[]
  closest_prior_work?: OpportunityPriorWork[]
  novelty_audit?: string
  assessed_at?: string
}

export type OpportunityDecision = {
  status: 'accepted' | 'rejected' | 'watch' | string
  note?: string
  decided_at?: string
}

export type OpportunityResearchQuest = {
  quest_id: string
  title?: string
  created_at?: string
  auto_started?: boolean
}

export type OpportunityLead = {
  id: string
  kind: 'direction' | 'sample' | string
  title: string
  summary: string
  why_now?: string
  materials?: string[]
  phenomena?: string[]
  supporting_arxiv_ids?: string[]
  suggested_measurements?: string[]
  required_capabilities?: string[]
  preliminary_novelty?: string
  risks?: string[]
  confidence?: string
  provisional_score?: number
  created_at?: string
  updated_at?: string
  assessment?: OpportunityAssessment | null
  assessment_error?: string | null
  decision?: OpportunityDecision | null
  research_quest?: OpportunityResearchQuest | null
  research_quest_error?: string | null
  literature_search?: OpportunityLiteratureSearch | null
  literature_search_error?: string | null
  replay?: OpportunityReplay | null
}

export type OpportunityRecommendation = {
  lead_id: string
  kind?: string
  title?: string
  summary?: string
  final_score: number
  status: string
  verdict?: string
  label?: string
  feasibility_score?: number
  novelty_score?: number
  impact_score?: number
  fit_score?: number
  decision?: string | null
  decision_note?: string | null
  updated_at?: string
}

export type OpportunityEvent = {
  time: string
  kind: string
  message: string
  [key: string]: unknown
}

export type OpportunitySnapshot = {
  ok: boolean
  generated_at: string
  profile: OpportunityProfile
  loop: OpportunityLoop
  monitor: OpportunityMonitor
  counts: {
    papers: number
    scored: number
    eligible: number
    experimental: number
    leads: number
    assessed: number
    recommendations: number
  }
  papers: OpportunityPaper[]
  leads: OpportunityLead[]
  recommendations: OpportunityRecommendation[]
  events: OpportunityEvent[]
  ai?: { ready: boolean; error?: string | null }
}

const SKIP_POLL_TOAST = { headers: { 'x-skip-error-toast': '1' } }

export async function fetchOpportunitySnapshot(): Promise<OpportunitySnapshot> {
  const response = await apiClient.get<OpportunitySnapshot>('/api/opportunity', {
    timeout: 20000,
    ...SKIP_POLL_TOAST,
  })
  return response.data
}

export async function saveOpportunityProfile(
  profile: OpportunityProfile
): Promise<{ ok: boolean; profile: OpportunityProfile }> {
  const response = await apiClient.put<{ ok: boolean; profile: OpportunityProfile }>(
    '/api/opportunity/profile',
    profile
  )
  return response.data
}

export async function requestOpportunityCycle(): Promise<{ ok: boolean; scheduled: boolean }> {
  const response = await apiClient.post<{ ok: boolean; scheduled: boolean }>('/api/opportunity/run', {})
  return response.data
}

export async function startOpportunityLoop(): Promise<{ ok: boolean }> {
  const response = await apiClient.post<{ ok: boolean }>('/api/opportunity/loop/start', {})
  return response.data
}

export async function stopOpportunityLoop(): Promise<{ ok: boolean }> {
  const response = await apiClient.post<{ ok: boolean }>('/api/opportunity/loop/stop', {})
  return response.data
}

export async function decideOpportunityLead(
  leadId: string,
  status: 'accepted' | 'rejected' | 'watch'
): Promise<{
  ok: boolean
  recommendations: OpportunityRecommendation[]
  quest_id?: string | null
  quest_error?: string | null
}> {
  const response = await apiClient.post<{
    ok: boolean
    recommendations: OpportunityRecommendation[]
    quest_id?: string | null
    quest_error?: string | null
  }>(`/api/opportunity/leads/${encodeURIComponent(leadId)}/decision`, { status })
  return response.data
}
