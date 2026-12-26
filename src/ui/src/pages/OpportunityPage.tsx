import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import {
  Activity,
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  ChevronRight,
  Clock,
  Eye,
  FlaskConical,
  Lightbulb,
  Loader2,
  Play,
  RefreshCw,
  Save,
  Search,
  Square,
  Telescope,
  XCircle,
} from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import {
  decideOpportunityLead,
  fetchOpportunitySnapshot,
  requestOpportunityCycle,
  saveOpportunityProfile,
  startOpportunityLoop,
  stopOpportunityLoop,
  type OpportunityLead,
  type OpportunityPaper,
  type OpportunityProfile,
  type OpportunityRecommendation,
  type OpportunitySnapshot,
} from '@/lib/api/opportunity'
import { cn } from '@/lib/utils'

type TabKey = 'overview' | 'profile' | 'monitor' | 'leads' | 'recommendations'
type ChipTone = 'neutral' | 'green' | 'amber' | 'red' | 'blue' | 'violet'

const TABS: { key: TabKey; label: string }[] = [
  { key: 'overview', label: '概览' },
  { key: 'profile', label: '研究画像' },
  { key: 'monitor', label: '论文监测' },
  { key: 'leads', label: '机会分析' },
  { key: 'recommendations', label: '最终推荐' },
]

const MONITOR_PAGE_SIZE = 10
const LEAD_PAGE_SIZE = 6
const RECOMMENDATION_PAGE_SIZE = 5

const STEPS = [
  { key: 'profile', label: '画像' },
  { key: 'monitor', label: '监测' },
  { key: 'opportunity', label: '机会分析' },
  { key: 'deep_scout', label: '深度调研' },
  { key: 'recommend', label: '最终推荐' },
]

const STAGE_LABELS: Record<string, string> = {
  idle: '空闲',
  starting: '准备中',
  monitor: '监测 arXiv 与筛选实验论文',
  opportunity: '从近期论文中生成机会线索',
  deep_scout: '文献调研、创新性与可行性评估',
  recommend: '汇总最终推荐',
}

const STATUS_LABELS: Record<string, string> = {
  new: '待分析',
  screened: '待评分',
  scored: '已评分',
  excluded: '已排除',
}

const TYPE_LABELS: Record<string, string> = {
  experimental: '实验',
  theoretical: '理论',
  computational: '计算',
  review: '综述',
  uncertain: '不确定',
}

const KIND_LABELS: Record<string, string> = {
  direction: '方向',
  sample: '样品',
}

const DECISION_LABELS: Record<string, string> = {
  accepted: '已接受',
  rejected: '已拒绝',
  watch: '继续观察',
}

const EVENT_KIND_LABELS: Record<string, string> = {
  stage: '阶段',
  cycle: '轮次',
  opportunity: '机会',
  deep_scout: '深度调研',
  decision: '决定',
  research_quest: '研究任务',
}

const CHIP_TONES: Record<ChipTone, string> = {
  neutral: 'border-border bg-muted text-muted-foreground',
  green: 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300',
  amber: 'border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300',
  red: 'border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300',
  blue: 'border-sky-200 bg-sky-50 text-sky-700 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-300',
  violet: 'border-violet-200 bg-violet-50 text-violet-700 dark:border-violet-900 dark:bg-violet-950/40 dark:text-violet-300',
}

function formatTime(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

const SEARCH_TRANSLITERATION: Record<string, string> = {
  '₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4',
  '₅': '5', '₆': '6', '₇': '7', '₈': '8', '₉': '9',
  '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4',
  '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9',
  'ₓ': 'x', '₋': '-', '₊': '+', '⁻': '-', '⁺': '+',
  '−': '-', '–': '-', '—': '-', '／': '/',
}

function collectSearchText(value: unknown): string {
  if (value === null || value === undefined) return ''
  if (typeof value === 'string') return value
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  if (Array.isArray(value)) return value.map(collectSearchText).join(' ')
  if (typeof value === 'object') {
    return Object.values(value as Record<string, unknown>).map(collectSearchText).join(' ')
  }
  return ''
}

function normalizedSearchText(value: unknown): string {
  return Array.from(collectSearchText(value).toLowerCase())
    .map((char) => SEARCH_TRANSLITERATION[char] ?? char)
    .join('')
    .replace(/[\s_${}^\\]+/g, '')
}

function matchesKeywordSearch(query: string, values: unknown[]): boolean {
  const terms = query
    .trim()
    .split(/\s+/)
    .map((term) => normalizedSearchText(term))
    .filter(Boolean)
  if (!terms.length) return true
  const haystack = normalizedSearchText(values)
  return terms.every((term) => haystack.includes(term))
}

function timestampMs(value?: string | null): number {
  if (!value) return 0
  const parsed = Date.parse(value)
  return Number.isNaN(parsed) ? 0 : parsed
}

type DayGroupData<T> = { key: string; label: string; items: T[] }

function groupByLocalDay<T>(
  items: T[],
  getTimestamp: (item: T) => string | null | undefined
): DayGroupData<T>[] {
  const groups = new Map<string, DayGroupData<T>>()
  for (const item of items) {
    const raw = getTimestamp(item)
    const date = raw ? new Date(raw) : null
    let key = 'unknown'
    let label = '日期未知'
    if (date && !Number.isNaN(date.getTime())) {
      key = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
      label = date.toLocaleDateString('zh-CN', {
        year: 'numeric',
        month: 'long',
        day: 'numeric',
        weekday: 'short',
      })
    }
    let group = groups.get(key)
    if (!group) {
      group = { key, label, items: [] }
      groups.set(key, group)
    }
    group.items.push(item)
  }
  return [...groups.values()]
}

function formatNumber(value?: number | null, digits = 1): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  return value.toFixed(digits)
}

function errorText(error: unknown): string {
  if (error && typeof error === 'object' && 'response' in error) {
    const data = (error as { response?: { data?: unknown } }).response?.data
    if (data && typeof data === 'object' && 'message' in data) {
      const message = (data as { message?: unknown }).message
      if (typeof message === 'string' && message) return message
    }
  }
  if (error instanceof Error) return error.message
  return '请求失败，请检查 DeepScientist daemon 是否仍在运行。'
}

function Chip({ children, tone = 'neutral', className }: { children: ReactNode; tone?: ChipTone; className?: string }) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium leading-5',
        CHIP_TONES[tone],
        className
      )}
    >
      {children}
    </span>
  )
}

function SectionHeading({
  title,
  description,
  action,
}: {
  title: string
  description?: string
  action?: ReactNode
}) {
  return (
    <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h2 className="text-[16px] font-semibold tracking-tight text-foreground">{title}</h2>
        {description ? <p className="mt-1 max-w-3xl text-xs leading-5 text-muted-foreground">{description}</p> : null}
      </div>
      {action}
    </div>
  )
}

function Pager({
  page,
  pageCount,
  total,
  onPageChange,
}: {
  page: number
  pageCount: number
  total: number
  onPageChange: (page: number) => void
}) {
  if (pageCount <= 1) return null
  return (
    <div className="flex shrink-0 items-center gap-2 text-[11px] text-muted-foreground">
      <Button
        variant="outline"
        size="sm"
        className="h-7 rounded-full px-3 text-[11px]"
        disabled={page <= 1}
        onClick={() => onPageChange(page - 1)}
      >
        上一页
      </Button>
      <span className="whitespace-nowrap">第 {page} / {pageCount} 页 · 共 {total} 条</span>
      <Button
        variant="outline"
        size="sm"
        className="h-7 rounded-full px-3 text-[11px]"
        disabled={page >= pageCount}
        onClick={() => onPageChange(page + 1)}
      >
        下一页
      </Button>
    </div>
  )
}

function NumberField({
  label,
  value,
  onChange,
  min,
  max,
  step = 1,
}: {
  label: string
  value: number
  onChange: (value: number) => void
  min?: number
  max?: number
  step?: number
}) {
  return (
    <label className="space-y-1.5 text-xs text-muted-foreground">
      <span>{label}</span>
      <Input
        type="number"
        value={Number.isFinite(value) ? value : 0}
        min={min}
        max={max}
        step={step}
        onChange={(event) => onChange(Number(event.target.value))}
        className="h-9 rounded-md text-sm"
      />
    </label>
  )
}

function CheckboxField({
  checked,
  onChange,
  title,
  description,
}: {
  checked: boolean
  onChange: (checked: boolean) => void
  title: string
  description: string
}) {
  return (
    <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-border p-3">
      <input
        type="checkbox"
        checked={checked}
        onChange={(event) => onChange(event.target.checked)}
        className="mt-0.5 h-4 w-4 accent-[#8c6b52]"
      />
      <span>
        <span className="block text-sm font-medium text-foreground">{title}</span>
        <span className="mt-0.5 block text-xs leading-5 text-muted-foreground">{description}</span>
      </span>
    </label>
  )
}

function MetricBar({ label, value }: { label: string; value?: number }) {
  const pct = value === undefined ? 0 : Math.max(0, Math.min(100, (value / 5) * 100))
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between text-[11px] text-muted-foreground">
        <span>{label}</span>
        <span className="font-medium text-foreground">{formatNumber(value)} / 5</span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-muted">
        <div className="h-full rounded-full bg-[#b89b80]" style={{ width: `${pct}%` }} />
      </div>
    </div>
  )
}


function KeywordSearchInput({
  value,
  onChange,
  placeholder,
  ariaLabel,
  className,
}: {
  value: string
  onChange: (value: string) => void
  placeholder: string
  ariaLabel: string
  className?: string
}) {
  return (
    <div className={cn('relative', className)}>
      <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
      <Input
        type="search"
        aria-label={ariaLabel}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        placeholder={placeholder}
        className="h-8 w-full pl-8 text-xs"
      />
    </div>
  )
}

function DayGroup({ label, count, children }: { label: string; count: number; children: ReactNode }) {
  const [open, setOpen] = useState(true)
  return (
    <section className="space-y-3">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className="flex w-full items-center gap-2 rounded-lg border border-border bg-muted/30 px-3 py-2 text-left text-xs text-muted-foreground transition-colors hover:bg-muted/60"
      >
        <ChevronRight className={cn('h-3.5 w-3.5 shrink-0 transition-transform', open ? 'rotate-90' : '')} />
        <span className="font-medium text-foreground/80">{label}</span>
        <span>· 本页 {count} 条</span>
      </button>
      {open ? <div className="space-y-3">{children}</div> : null}
    </section>
  )
}

function PaperCard({ paper }: { paper: OpportunityPaper }) {
  const score = paper.overall_score_100
  const scored = paper.status === 'scored'
  const typeTone: ChipTone =
    paper.article_type === 'experimental'
      ? 'green'
      : paper.article_type === 'uncertain'
        ? 'amber'
        : 'neutral'
  return (
    <article className="rounded-xl border border-border bg-card p-4">
      <div className="flex flex-wrap items-center gap-1.5">
        <Chip tone={typeTone}>{TYPE_LABELS[paper.article_type ?? ''] ?? paper.article_type ?? '未分类'}</Chip>
        <Chip tone={scored ? 'blue' : paper.status === 'excluded' ? 'neutral' : 'amber'}>
          {STATUS_LABELS[paper.status ?? ''] ?? paper.status ?? '未知'}
        </Chip>
        {paper.eligible ? <Chip tone="green">通过筛选</Chip> : null}
        {paper.replay ? <Chip tone="violet">{paper.replay.label || '历史回放'}</Chip> : null}
        {scored ? (
          <span className="ml-auto text-sm font-semibold tabular-nums text-foreground">
            {formatNumber(score)}<span className="ml-0.5 text-[11px] font-normal text-muted-foreground">/100</span>
          </span>
        ) : null}
      </div>
      <a
        href={paper.canonical_url || `https://arxiv.org/abs/${paper.arxiv_id}`}
        target="_blank"
        rel="noreferrer"
        className="mt-3 block text-[15px] font-semibold leading-6 text-foreground underline decoration-transparent underline-offset-4 transition-colors hover:decoration-current"
      >
        {paper.title_zh || paper.title}
      </a>
      {paper.title_zh ? <p className="mt-0.5 text-xs text-muted-foreground">{paper.title}</p> : null}
      <div className="mt-1.5 flex flex-wrap gap-x-2 gap-y-1 text-[11px] text-muted-foreground">
        <span>arXiv:{paper.arxiv_id}</span>
        <span>· {formatTime(paper.listed_at)}</span>
        <span>· {paper.source_category ?? '—'}</span>
        {paper.authors?.length ? <span>· {paper.authors.slice(0, 3).join(', ')}{paper.authors.length > 3 ? ' et al.' : ''}</span> : null}
      </div>
      {paper.summary_zh ? <p className="mt-3 text-sm leading-6 text-foreground/90">{paper.summary_zh}</p> : null}
      {paper.experimental_basis ? (
        <p className="mt-2 text-xs leading-5 text-muted-foreground">
          <span className="font-medium text-foreground/80">实验依据：</span>
          {paper.experimental_basis}
        </p>
      ) : null}
      {paper.evidence_caveat ? (
        <p className="mt-1 text-xs leading-5 text-amber-700 dark:text-amber-300">
          <span className="font-medium">证据限制：</span>
          {paper.evidence_caveat}
        </p>
      ) : null}
      <div className="mt-3 flex flex-wrap items-center gap-1.5">
        {(paper.tags ?? []).slice(0, 8).map((tag) => (
          <Chip key={tag}>{tag}</Chip>
        ))}
        {paper.follow_up_question ? (
          <span className="text-[11px] text-muted-foreground">下一步问题：{paper.follow_up_question}</span>
        ) : null}
      </div>
      {paper.screen_error || paper.detail_error ? (
        <p className="mt-2 rounded-md bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-800 dark:bg-amber-950/30 dark:text-amber-200">
          {paper.screen_error || paper.detail_error}
        </p>
      ) : null}
    </article>
  )
}

function LeadCard({ lead }: { lead: OpportunityLead }) {
  const assessed = Boolean(lead.assessment)
  const decision = lead.decision?.status
  return (
    <article className="rounded-xl border border-border bg-card p-4">
      <div className="flex flex-wrap items-center gap-1.5">
        <Chip tone={lead.kind === 'sample' ? 'violet' : 'blue'}>
          {lead.kind === 'sample' ? <FlaskConical className="h-3 w-3" /> : <Lightbulb className="h-3 w-3" />}
          {KIND_LABELS[lead.kind] ?? lead.kind}
        </Chip>
        {lead.replay ? <Chip tone="violet">{lead.replay.label || '历史回放'}</Chip> : null}
        <Chip tone="amber">初筛 {formatNumber(lead.provisional_score)} / 5</Chip>
        <Chip tone={assessed ? 'green' : 'neutral'}>{assessed ? '已深度评估' : '待深度评估'}</Chip>
        {decision ? <Chip tone={decision === 'accepted' ? 'green' : decision === 'rejected' ? 'red' : 'amber'}>{DECISION_LABELS[decision] ?? decision}</Chip> : null}
        <span className="ml-auto text-[11px] text-muted-foreground">更新 {formatTime(lead.updated_at)}</span>
      </div>
      <h3 className="mt-3 text-[15px] font-semibold leading-6 text-foreground">{lead.title}</h3>
      {lead.summary ? <p className="mt-1.5 text-sm leading-6 text-foreground/90">{lead.summary}</p> : null}
      {lead.why_now ? (
        <p className="mt-2 text-xs leading-5 text-muted-foreground">
          <span className="font-medium text-foreground/80">为什么是现在：</span>
          {lead.why_now}
        </p>
      ) : null}
      <div className="mt-3 grid gap-3 text-xs leading-5 sm:grid-cols-2">
        {lead.materials?.length ? (
          <div>
            <div className="font-medium text-foreground/80">材料 / 体系</div>
            <div className="mt-0.5 text-muted-foreground">{lead.materials.join(' · ')}</div>
          </div>
        ) : null}
        {lead.phenomena?.length ? (
          <div>
            <div className="font-medium text-foreground/80">现象 / 问题</div>
            <div className="mt-0.5 text-muted-foreground">{lead.phenomena.join(' · ')}</div>
          </div>
        ) : null}
        {lead.suggested_measurements?.length ? (
          <div>
            <div className="font-medium text-foreground/80">建议测量</div>
            <div className="mt-0.5 text-muted-foreground">{lead.suggested_measurements.join(' · ')}</div>
          </div>
        ) : null}
        {lead.required_capabilities?.length ? (
          <div>
            <div className="font-medium text-foreground/80">所需能力</div>
            <div className="mt-0.5 text-muted-foreground">{lead.required_capabilities.join(' · ')}</div>
          </div>
        ) : null}
      </div>
      {lead.preliminary_novelty ? (
        <p className="mt-3 text-xs leading-5 text-muted-foreground">
          <span className="font-medium text-foreground/80">初步创新性（尚未做完整查新）：</span>
          {lead.preliminary_novelty}
        </p>
      ) : null}
      {lead.risks?.length ? (
        <p className="mt-2 text-xs leading-5 text-amber-700 dark:text-amber-300">
          <span className="font-medium">风险：</span>
          {lead.risks.join(' · ')}
        </p>
      ) : null}
      {lead.supporting_arxiv_ids?.length ? (
        <div className="mt-3 flex flex-wrap items-center gap-1.5 text-[11px]">
          <span className="text-muted-foreground">支持论文：</span>
          {lead.supporting_arxiv_ids.map((arxivId) => (
            <a
              key={arxivId}
              href={`https://arxiv.org/abs/${arxivId}`}
              target="_blank"
              rel="noreferrer"
              className="rounded-full border border-border px-2 py-0.5 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
            >
              arXiv:{arxivId}
            </a>
          ))}
        </div>
      ) : null}
      {lead.assessment_error ? (
        <p className="mt-2 rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:bg-amber-950/30 dark:text-amber-200">
          深度评估失败：{lead.assessment_error}
        </p>
      ) : null}
    </article>
  )
}

function RecommendationCard({
  recommendation,
  lead,
  busyKey,
  running,
  onDecide,
}: {
  recommendation: OpportunityRecommendation
  lead?: OpportunityLead
  busyKey: string | null
  running: boolean
  onDecide: (leadId: string, status: 'accepted' | 'rejected' | 'watch') => void
}) {
  const assessment = lead?.assessment
  const tone: ChipTone = recommendation.status === 'recommended' ? 'green' : recommendation.status === 'watch' ? 'amber' : 'red'
  const decision = recommendation.decision
  const deciding = busyKey === `decision-${recommendation.lead_id}`
  return (
    <article className="rounded-xl border border-border bg-card p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <Chip tone={tone}>
              {recommendation.status === 'recommended' ? <CheckCircle2 className="h-3 w-3" /> : recommendation.status === 'watch' ? <Eye className="h-3 w-3" /> : <XCircle className="h-3 w-3" />}
              {recommendation.label || recommendation.status}
            </Chip>
            <Chip tone="blue">{KIND_LABELS[recommendation.kind ?? ''] ?? recommendation.kind ?? '机会'}</Chip>
            {lead?.replay ? <Chip tone="violet">{lead.replay.label || '历史回放'}</Chip> : null}
            {decision ? <Chip tone={decision === 'accepted' ? 'green' : decision === 'rejected' ? 'red' : 'amber'}>{DECISION_LABELS[decision] ?? decision}</Chip> : null}
          </div>
          <h3 className="mt-2 text-[15px] font-semibold leading-6 text-foreground">{recommendation.title || lead?.title}</h3>
          <p className="mt-1 text-sm leading-6 text-muted-foreground">{recommendation.summary || lead?.summary}</p>
        </div>
        <div className="shrink-0 rounded-xl border border-border bg-muted/40 px-4 py-3 text-center">
          <div className="text-2xl font-semibold tabular-nums text-foreground">{formatNumber(recommendation.final_score, 2)}</div>
          <div className="mt-0.5 text-[10px] text-muted-foreground">综合分 / 5</div>
        </div>
      </div>
      <div className="mt-4 grid gap-2.5 sm:grid-cols-4">
        <MetricBar label="可行性" value={recommendation.feasibility_score} />
        <MetricBar label="创新性" value={recommendation.novelty_score} />
        <MetricBar label="影响" value={recommendation.impact_score} />
        <MetricBar label="画像契合" value={recommendation.fit_score} />
      </div>
      {assessment?.rationale ? (
        <p className="mt-3 text-sm leading-6 text-foreground/90">{assessment.rationale}</p>
      ) : null}
      {assessment ? (
        <details className="group mt-3 rounded-lg border border-border bg-background/50">
          <summary className="flex cursor-pointer list-none items-center gap-1.5 px-3 py-2 text-xs font-medium text-muted-foreground hover:text-foreground">
            <ChevronRight className="h-3.5 w-3.5 transition-transform group-open:rotate-90" />
            查看文献调研、可行性与下一步实验
          </summary>
          <div className="space-y-3 border-t border-border px-3 py-3 text-xs leading-5">
            {assessment.literature_assessment ? (
              <div><div className="font-medium text-foreground">文献调研</div><p className="text-muted-foreground">{assessment.literature_assessment}</p></div>
            ) : null}
            {lead?.literature_search && ((lead.literature_search.queries?.length ?? 0) > 0 || (lead.literature_search.hits?.length ?? 0) > 0) ? (
              <div>
                <div className="font-medium text-foreground">自动 arXiv 查新</div>
                <p className="text-muted-foreground">
                  执行 {lead.literature_search.queries?.length ?? 0} 条查询，返回 {lead.literature_search.hits?.length ?? 0} 条候选。
                  {(lead.literature_search.errors?.length ?? 0) > 0 ? ` 有 ${lead.literature_search.errors?.length} 个查询失败，查新不完整。` : ''}
                </p>
                {(lead.literature_search.queries?.length ?? 0) > 0 ? <p className="mt-1 break-words text-[11px] text-muted-foreground">查询：{lead.literature_search.queries?.join('；')}</p> : null}
              </div>
            ) : null}
            {assessment.closest_prior_work?.length ? (
              <div>
                <div className="font-medium text-foreground">自动查新：最接近的先例</div>
                <ul className="mt-1 list-disc space-y-1 pl-4 text-muted-foreground">
                  {assessment.closest_prior_work.map((item, index) => (
                    <li key={`${item.url}-${index}`}>
                      <a href={item.url} target="_blank" rel="noreferrer" className="text-sky-700 underline underline-offset-2 hover:text-sky-900 dark:text-sky-300">{item.title}</a>
                      {item.relation ? ` — ${item.relation}` : ''}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
            {assessment.novelty_audit ? (
              <div><div className="font-medium text-foreground">查新覆盖与限制</div><p className="text-muted-foreground">{assessment.novelty_audit}</p></div>
            ) : null}
            {assessment.novelty_assessment ? (
              <div><div className="font-medium text-foreground">创新性</div><p className="text-muted-foreground">{assessment.novelty_assessment}</p></div>
            ) : null}
            {assessment.feasibility_assessment ? (
              <div><div className="font-medium text-foreground">可行性</div><p className="text-muted-foreground">{assessment.feasibility_assessment}</p></div>
            ) : null}
            {assessment.sample_requirements ? (
              <div><div className="font-medium text-foreground">样品 / 器件要求</div><p className="text-muted-foreground">{assessment.sample_requirements}</p></div>
            ) : null}
            {assessment.recommended_experiment ? (
              <div><div className="font-medium text-foreground">建议的真实实验</div><p className="text-muted-foreground">{assessment.recommended_experiment}</p></div>
            ) : null}
            {assessment.risks?.length ? (
              <div><div className="font-medium text-foreground">风险</div><p className="text-amber-700 dark:text-amber-300">{assessment.risks.join(' · ')}</p></div>
            ) : null}
            {assessment.open_questions?.length ? (
              <div><div className="font-medium text-foreground">待确认问题</div><p className="text-muted-foreground">{assessment.open_questions.join(' · ')}</p></div>
            ) : null}
            {assessment.sources?.length ? (
              <div>
                <div className="font-medium text-foreground">来源</div>
                <ul className="mt-1 space-y-1">
                  {assessment.sources.map((source, index) => (
                    <li key={`${source.url}-${index}`}>
                      <a href={source.url} target="_blank" rel="noreferrer" className="text-sky-700 underline underline-offset-2 hover:text-sky-900 dark:text-sky-300">
                        {source.title || source.url}
                      </a>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
            <p className="text-[11px] text-muted-foreground">
              以上为模型基于摘要、公开文献和 web 搜索的初步分析，不是已独立核验的实验结论；任何真实实验都需要人工复核。
            </p>
          </div>
        </details>
      ) : (
        <p className="mt-3 text-xs text-muted-foreground">尚未完成深度评估，下一轮定时监测会自动处理排名靠前的候选。</p>
      )}
      {recommendation.decision_note ? (
        <p className="mt-2 text-xs text-muted-foreground">备注：{recommendation.decision_note}</p>
      ) : null}
      <p className="mt-3 text-[11px] text-muted-foreground">
        接受会在 DeepScientist 中创建并启动一个研究任务；继续观察和暂不采用只记录选择。
      </p>
      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        <Button
          size="sm"
          variant={decision === 'accepted' ? 'default' : 'outline'}
          disabled={deciding || running || Boolean(lead?.research_quest)}
          onClick={() => onDecide(recommendation.lead_id, 'accepted')}
        >
          {lead?.research_quest ? '研究任务已创建' : '接受并创建研究任务'}
        </Button>
        <Button
          size="sm"
          variant={decision === 'watch' ? 'default' : 'outline'}
          disabled={deciding || running}
          onClick={() => onDecide(recommendation.lead_id, 'watch')}
        >
          继续观察
        </Button>
        <Button
          size="sm"
          variant={decision === 'rejected' ? 'destructive' : 'outline'}
          disabled={deciding || running}
          onClick={() => onDecide(recommendation.lead_id, 'rejected')}
        >
          暂不采用
        </Button>
        {deciding ? <Loader2 className="ml-1 h-4 w-4 animate-spin text-muted-foreground" /> : null}
      </div>
      {lead?.research_quest ? (
        <div className="mt-3 flex flex-wrap items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50/60 px-3 py-2 text-xs text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-200">
          <span>研究任务 {lead.research_quest.quest_id} 已创建并提交给 DeepScientist。</span>
          <Button variant="outline" size="sm" className="h-7 rounded-full px-3 text-[11px]" asChild>
            <Link to={`/projects/${lead.research_quest.quest_id}`}>打开研究任务</Link>
          </Button>
        </div>
      ) : null}
      {lead?.research_quest_error ? (
        <p className="mt-2 rounded-md bg-rose-50 px-3 py-2 text-xs leading-5 text-rose-700 dark:bg-rose-950/30 dark:text-rose-200">
          研究任务创建失败：{lead.research_quest_error}
        </p>
      ) : null}
    </article>
  )
}

export function OpportunityPage() {
  const [snapshot, setSnapshot] = useState<OpportunitySnapshot | null>(null)
  const [form, setForm] = useState<OpportunityProfile | null>(null)
  const [directionsText, setDirectionsText] = useState('')
  const [sourcesText, setSourcesText] = useState('')
  const [dirty, setDirty] = useState(false)
  const [tab, setTab] = useState<TabKey>('overview')
  const [busyKey, setBusyKey] = useState<string | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [feedback, setFeedback] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null)
  const [loading, setLoading] = useState(true)
  const [paperPage, setPaperPage] = useState(1)
  const [paperTypeFilter, setPaperTypeFilter] = useState('all')
  const [paperTagFilter, setPaperTagFilter] = useState('all')
  const [paperSearchQuery, setPaperSearchQuery] = useState('')
  const [leadPage, setLeadPage] = useState(1)
  const [leadKindFilter, setLeadKindFilter] = useState('all')
  const [leadAssessmentFilter, setLeadAssessmentFilter] = useState('all')
  const [leadSearchQuery, setLeadSearchQuery] = useState('')
  const [recommendationPage, setRecommendationPage] = useState(1)
  const [recommendationStatusFilter, setRecommendationStatusFilter] = useState('all')
  const [recommendationKindFilter, setRecommendationKindFilter] = useState('all')
  const [recommendationSearchQuery, setRecommendationSearchQuery] = useState('')
  const pageScrollRef = useRef<HTMLDivElement>(null)

  const refresh = useCallback(async () => {
    try {
      const data = await fetchOpportunitySnapshot()
      setSnapshot(data)
      setLoadError(null)
    } catch (error) {
      setLoadError(errorText(error))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
    const timer = window.setInterval(() => {
      void refresh()
    }, 4500)
    return () => window.clearInterval(timer)
  }, [refresh])

  useEffect(() => {
    if (!snapshot || dirty) return
    setForm(snapshot.profile)
    setDirectionsText(snapshot.profile.research_directions.join('\n'))
    setSourcesText(snapshot.profile.sources.join('\n'))
  }, [snapshot, dirty])

  const runAction = async (key: string, action: () => Promise<unknown>, successMessage: string) => {
    setBusyKey(key)
    setFeedback(null)
    try {
      await action()
      setFeedback({ kind: 'ok', text: successMessage })
      await refresh()
    } catch (error) {
      setFeedback({ kind: 'error', text: errorText(error) })
    } finally {
      setBusyKey(null)
    }
  }

  const updateForm = <K extends keyof OpportunityProfile>(key: K, value: OpportunityProfile[K]) => {
    setForm((previous) => (previous ? { ...previous, [key]: value } : previous))
    setDirty(true)
  }

  const saveProfile = async () => {
    if (!form) return
    const payload: OpportunityProfile = {
      ...form,
      research_directions: directionsText
        .split(/\r?\n/)
        .map((line) => line.trim())
        .filter(Boolean),
      sources: sourcesText
        .split(/\r?\n/)
        .map((line) => line.trim())
        .filter(Boolean),
    }
    setBusyKey('save-profile')
    setFeedback(null)
    try {
      const result = await saveOpportunityProfile(payload)
      setForm(result.profile)
      setDirectionsText(result.profile.research_directions.join('\n'))
      setSourcesText(result.profile.sources.join('\n'))
      setDirty(false)
      setSnapshot((previous) => (previous ? { ...previous, profile: result.profile } : previous))
      setFeedback({ kind: 'ok', text: '画像与定时设置已保存。' })
      await refresh()
    } catch (error) {
      setFeedback({ kind: 'error', text: errorText(error) })
    } finally {
      setBusyKey(null)
    }
  }

  const decide = async (leadId: string, status: 'accepted' | 'rejected' | 'watch') => {
    setBusyKey(`decision-${leadId}`)
    setFeedback(null)
    try {
      const result = await decideOpportunityLead(leadId, status)
      if (status === 'accepted') {
        if (result.quest_error) {
          setFeedback({ kind: 'error', text: `已标记为接受，但研究任务创建失败：${result.quest_error}` })
        } else if (result.quest_id) {
          setFeedback({ kind: 'ok', text: `已接受，并创建研究任务 ${result.quest_id}。` })
        } else {
          setFeedback({ kind: 'ok', text: '已标记为「已接受」。' })
        }
      } else {
        setFeedback({ kind: 'ok', text: `已标记为「${DECISION_LABELS[status]}」。` })
      }
      await refresh()
    } catch (error) {
      setFeedback({ kind: 'error', text: errorText(error) })
    } finally {
      setBusyKey(null)
    }
  }

  const changePage = (setter: (page: number) => void) => (page: number) => {
    setter(page)
    pageScrollRef.current?.scrollTo({ top: 0, behavior: 'smooth' })
  }

  useEffect(() => {
    setPaperPage(1)
  }, [paperTypeFilter, paperTagFilter, paperSearchQuery])

  useEffect(() => {
    setLeadPage(1)
  }, [leadKindFilter, leadAssessmentFilter, leadSearchQuery])

  useEffect(() => {
    setRecommendationPage(1)
  }, [recommendationStatusFilter, recommendationKindFilter, recommendationSearchQuery])

  const leadById = useMemo(() => {
    const result = new Map<string, OpportunityLead>()
    for (const lead of snapshot?.leads ?? []) result.set(lead.id, lead)
    return result
  }, [snapshot?.leads])

  const papers = snapshot?.papers ?? []
  const leads = snapshot?.leads ?? []
  const recommendations = snapshot?.recommendations ?? []

  const paperTypeOptions = useMemo(() => {
    const present = new Set(papers.map((paper) => paper.article_type).filter(Boolean))
    return Object.keys(TYPE_LABELS).filter((type) => present.has(type))
  }, [papers])
  const paperTagOptions = useMemo(() => {
    const counts = new Map<string, number>()
    for (const paper of papers) {
      for (const tag of paper.tags ?? []) counts.set(tag, (counts.get(tag) ?? 0) + 1)
    }
    return [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'zh-CN'))
  }, [papers])
  const filteredPapers = useMemo(() => {
    return papers.filter((paper) => {
      const typeMatches = paperTypeFilter === 'all' || paper.article_type === paperTypeFilter
      const tagMatches = paperTagFilter === 'all' || (paper.tags ?? []).includes(paperTagFilter)
      const keywordMatches = matchesKeywordSearch(paperSearchQuery, [
        paper.arxiv_id,
        paper.title,
        paper.title_zh,
        paper.authors,
        paper.summary_zh,
        paper.tags,
        paper.materials,
        paper.methods,
        paper.experimental_basis,
        paper.group_relevance,
        paper.evidence_caveat,
        paper.follow_up_question,
      ])
      return typeMatches && tagMatches && keywordMatches
    })
  }, [papers, paperTypeFilter, paperTagFilter, paperSearchQuery])
  const sortedPapers = useMemo(() => {
    return [...filteredPapers].sort(
      (a, b) =>
        timestampMs(b.listed_at) - timestampMs(a.listed_at) ||
        Number(b.overall_score_100 ?? 0) - Number(a.overall_score_100 ?? 0) ||
        a.arxiv_id.localeCompare(b.arxiv_id)
    )
  }, [filteredPapers])
  const paperPageCount = Math.max(1, Math.ceil(sortedPapers.length / MONITOR_PAGE_SIZE))
  const safePaperPage = Math.min(paperPage, paperPageCount)
  const pagedPapers = sortedPapers.slice(
    (safePaperPage - 1) * MONITOR_PAGE_SIZE,
    safePaperPage * MONITOR_PAGE_SIZE
  )
  const paperGroups = groupByLocalDay(pagedPapers, (paper) => paper.listed_at)

  const filteredLeads = useMemo(() => {
    return leads.filter((lead) => {
      const kindMatches = leadKindFilter === 'all' || lead.kind === leadKindFilter
      const assessed = Boolean(lead.assessment)
      const assessmentMatches =
        leadAssessmentFilter === 'all' ||
        (leadAssessmentFilter === 'assessed' ? assessed : !assessed)
      return kindMatches && assessmentMatches && matchesKeywordSearch(leadSearchQuery, [lead])
    })
  }, [leads, leadKindFilter, leadAssessmentFilter, leadSearchQuery])
  const sortedLeads = useMemo(() => {
    return [...filteredLeads].sort(
      (a, b) =>
        timestampMs(b.updated_at) - timestampMs(a.updated_at) ||
        Number(b.provisional_score ?? 0) - Number(a.provisional_score ?? 0)
    )
  }, [filteredLeads])
  const leadPageCount = Math.max(1, Math.ceil(sortedLeads.length / LEAD_PAGE_SIZE))
  const safeLeadPage = Math.min(leadPage, leadPageCount)
  const pagedLeads = sortedLeads.slice(
    (safeLeadPage - 1) * LEAD_PAGE_SIZE,
    safeLeadPage * LEAD_PAGE_SIZE
  )
  const leadGroups = groupByLocalDay(pagedLeads, (lead) => lead.updated_at)

  const recommendationStatusOptions = useMemo(() => {
    const seen = new Map<string, string>()
    for (const rec of recommendations) {
      if (rec.status && !seen.has(rec.status)) seen.set(rec.status, rec.label || rec.status)
    }
    return [...seen.entries()]
  }, [recommendations])
  const recommendationKindOptions = useMemo(() => {
    return [...new Set(recommendations.map((rec) => rec.kind).filter(Boolean))] as string[]
  }, [recommendations])
  const filteredRecommendations = useMemo(() => {
    return recommendations.filter((rec) => {
      const statusMatches = recommendationStatusFilter === 'all' || rec.status === recommendationStatusFilter
      const kindMatches = recommendationKindFilter === 'all' || rec.kind === recommendationKindFilter
      return (
        statusMatches &&
        kindMatches &&
        matchesKeywordSearch(recommendationSearchQuery, [rec, leadById.get(rec.lead_id)])
      )
    })
  }, [
    recommendations,
    recommendationStatusFilter,
    recommendationKindFilter,
    recommendationSearchQuery,
    leadById,
  ])
  const sortedRecommendations = useMemo(() => {
    return [...filteredRecommendations].sort((a, b) => {
      const aUpdated = timestampMs(leadById.get(a.lead_id)?.updated_at ?? a.updated_at)
      const bUpdated = timestampMs(leadById.get(b.lead_id)?.updated_at ?? b.updated_at)
      return bUpdated - aUpdated || Number(b.final_score ?? 0) - Number(a.final_score ?? 0)
    })
  }, [filteredRecommendations, leadById])
  const recommendationPageCount = Math.max(
    1,
    Math.ceil(sortedRecommendations.length / RECOMMENDATION_PAGE_SIZE)
  )
  const safeRecommendationPage = Math.min(recommendationPage, recommendationPageCount)
  const pagedRecommendations = sortedRecommendations.slice(
    (safeRecommendationPage - 1) * RECOMMENDATION_PAGE_SIZE,
    safeRecommendationPage * RECOMMENDATION_PAGE_SIZE
  )
  const recommendationGroups = groupByLocalDay(pagedRecommendations, (rec) => {
    return leadById.get(rec.lead_id)?.updated_at ?? rec.updated_at
  })

  if (!snapshot && loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background text-sm text-muted-foreground">
        <Loader2 className="mr-2 h-4 w-4 animate-spin" /> 正在载入机会发现工作台…
      </div>
    )
  }

  if (!snapshot) {
    return (
      <div className="mx-auto max-w-xl px-6 py-20">
        <Card>
          <CardHeader>
            <CardTitle className="text-lg">无法连接机会发现服务</CardTitle>
            <CardDescription>{loadError || '请确认 DeepScientist daemon 正在运行。'}</CardDescription>
          </CardHeader>
          <CardContent>
            <Button onClick={() => void refresh()}>
              <RefreshCw className="mr-2 h-4 w-4" /> 重试
            </Button>
          </CardContent>
        </Card>
      </div>
    )
  }

  const loop = snapshot.loop
  const stage = loop.current_stage || 'idle'
  const activeStage = loop.running
    ? Math.max(0, STEPS.findIndex((step) => step.key === (stage === 'starting' ? 'profile' : stage)))
    : -1
  const allDone = !loop.running && Boolean(loop.last_cycle_at) && !loop.last_error
  const running = loop.running
  const tabCounts: Partial<Record<TabKey, string>> = {
    monitor: String(snapshot.counts.papers),
    leads: String(snapshot.counts.leads),
    recommendations: String(snapshot.counts.recommendations),
  }

  return (
    <div ref={pageScrollRef} className="h-screen overflow-y-auto overscroll-contain bg-background text-foreground">
      <header className="sticky top-0 z-20 border-b border-border bg-background/95">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-3 px-4 py-4 sm:px-6">
          <Button variant="ghost" size="sm" asChild className="h-8 rounded-full px-2 text-muted-foreground">
            <Link to="/">
              <ArrowLeft className="mr-1 h-4 w-4" /> DeepScientist
            </Link>
          </Button>
          <div className="flex min-w-0 items-center gap-2">
            <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[#e6d6c6] text-[#5c4636]">
              <Telescope className="h-4 w-4" />
            </span>
            <div>
              <h1 className="text-[16px] font-semibold leading-5 tracking-tight">机会发现</h1>
              <p className="text-[11px] text-muted-foreground">研究画像 → 监测 → 机会 → 深度调研 → 推荐</p>
            </div>
          </div>
          <Chip tone="amber" className="ml-auto">试验性功能</Chip>
        </div>
      </header>

      <main className="mx-auto max-w-6xl space-y-4 px-4 py-5 sm:px-6 sm:py-7">
        {loadError ? (
          <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" /> <span>{loadError}</span>
          </div>
        ) : null}
        {feedback ? (
          <div
            className={cn(
              'flex items-start gap-2 rounded-lg border px-3 py-2 text-xs',
              feedback.kind === 'ok'
                ? 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-200'
                : 'border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-900 dark:bg-rose-950/30 dark:text-rose-200'
            )}
          >
            {feedback.kind === 'ok' ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" /> : <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />}
            <span>{feedback.text}</span>
            <button type="button" onClick={() => setFeedback(null)} className="ml-auto text-[11px] underline underline-offset-2">关闭</button>
          </div>
        ) : null}
        {snapshot.ai && !snapshot.ai.ready ? (
          <div className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:border-rose-900 dark:bg-rose-950/30 dark:text-rose-200">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" /> <span>Codex 分析暂不可用：{snapshot.ai.error || '未知错误'}</span>
          </div>
        ) : null}

        <Card>
          <CardContent className="p-4 sm:p-5">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <Chip tone={loop.enabled ? 'green' : 'neutral'}>{loop.enabled ? '定时监测已开启' : '定时监测未开启'}</Chip>
                  <Chip tone={running ? 'blue' : 'neutral'}>
                    {running ? <Loader2 className="h-3 w-3 animate-spin" /> : <Clock className="h-3 w-3" />}
                    {running ? STAGE_LABELS[stage] || stage : '空闲'}
                  </Chip>
                  {loop.last_error ? <Chip tone="red">上一轮有错误</Chip> : null}
                </div>
                <p className="mt-2 text-xs text-muted-foreground">
                  最近成功：{formatTime(loop.last_success_at)}
                  <span className="mx-1.5">·</span>
                  下一轮：{loop.enabled ? formatTime(loop.next_run_at) : '—'}
                  <span className="mx-1.5">·</span>
                  已运行 {loop.cycle_count} 轮
                </p>
                {loop.current_detail ? <p className="mt-1 text-xs text-muted-foreground">{loop.current_detail}</p> : null}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  disabled={Boolean(busyKey)}
                  onClick={() =>
                    void runAction(
                      'run',
                      requestOpportunityCycle,
                      '已请求一轮。可在“概览”中查看各阶段进度，完成后会出现在监测、机会与推荐页。'
                    )
                  }
                >
                  {running || busyKey === 'run' ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Play className="mr-2 h-4 w-4" />}
                  立即运行一轮
                </Button>
                {loop.enabled ? (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={Boolean(busyKey)}
                    onClick={() => void runAction('loop-stop', stopOpportunityLoop, '已关闭定时监测。正在进行的这一轮会继续完成。')}
                  >
                    <Square className="mr-2 h-4 w-4" /> 关闭定时监测
                  </Button>
                ) : (
                  <Button
                    size="sm"
                    disabled={Boolean(busyKey)}
                    onClick={() => void runAction('loop-start', startOpportunityLoop, '已开启定时监测，下一次 arXiv 公告后会运行。')}
                  >
                    <Activity className="mr-2 h-4 w-4" /> 开启定时监测
                  </Button>
                )}
              </div>
            </div>
            <div className="mt-4 flex items-center gap-1 overflow-x-auto border-t border-border pt-4 sm:gap-2">
              {STEPS.map((step, index) => {
                const complete = allDone || (running && index < activeStage)
                const active = running && index === activeStage
                return (
                  <div key={step.key} className="flex shrink-0 items-center gap-1 sm:gap-2">
                    <div
                      className={cn(
                        'flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px]',
                        complete
                          ? 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-300'
                          : active
                            ? 'border-[#b89b80] bg-[#f2e9df] text-[#5c4636] dark:bg-[#3b2f25] dark:text-[#ecd7c3]'
                            : 'border-border text-muted-foreground'
                      )}
                    >
                      {complete ? <CheckCircle2 className="h-3 w-3" /> : <span className="flex h-4 w-4 items-center justify-center rounded-full border border-current text-[9px]">{index + 1}</span>}
                      {step.label}
                    </div>
                    {index < STEPS.length - 1 ? <ChevronRight className="h-3 w-3 shrink-0 text-muted-foreground/50" /> : null}
                  </div>
                )
              })}
            </div>
          </CardContent>
        </Card>

        <div className="flex gap-1 overflow-x-auto rounded-lg border border-border bg-card p-1">
          {TABS.map((item) => (
            <button
              key={item.key}
              type="button"
              onClick={() => {
                setTab(item.key)
                if (item.key === 'monitor') setPaperPage(1)
                if (item.key === 'leads') setLeadPage(1)
                if (item.key === 'recommendations') setRecommendationPage(1)
              }}
              className={cn(
                'flex shrink-0 items-center gap-1 rounded-md px-3 py-1.5 text-xs font-medium transition-colors',
                tab === item.key ? 'bg-muted text-foreground' : 'text-muted-foreground hover:bg-muted/60 hover:text-foreground'
              )}
            >
              {item.label}
              {tabCounts[item.key] ? <span className="text-[10px] opacity-70">{tabCounts[item.key]}</span> : null}
            </button>
          ))}
        </div>

        {tab === 'overview' ? (
          <div className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {[
                { label: '已监测论文', value: snapshot.counts.papers, hint: '已进入本地论文库' },
                { label: '实验并通过筛选', value: snapshot.counts.eligible, hint: `已评分 ${snapshot.counts.scored} 篇` },
                { label: '机会线索', value: snapshot.counts.leads, hint: '方向或样品候选' },
                { label: '进入最终推荐', value: snapshot.counts.assessed, hint: '已完成深度评估' },
              ].map((item) => (
                <Card key={item.label}>
                  <CardContent className="p-4">
                    <div className="text-xs text-muted-foreground">{item.label}</div>
                    <div className="mt-1 text-2xl font-semibold tabular-nums text-foreground">{item.value}</div>
                    <div className="mt-1 text-[11px] text-muted-foreground">{item.hint}</div>
                  </CardContent>
                </Card>
              ))}
            </div>
            <div className="grid gap-4 lg:grid-cols-[1.25fr_0.75fr]">
              <Card>
                <CardHeader className="pb-3">
                  <CardTitle className="text-[16px] text-foreground">定时说明</CardTitle>
                  <CardDescription className="text-xs leading-5">
                    每一轮从配置的 arXiv recent 页面发现新论文，先经过实验门槛与相关性评分，再产生方向或样品机会；
                    排名靠前的机会会做初步文献调研、创新性与可行性评估，最后形成一份初步推荐；具体查新工具取决于当前分析后端。
                    定时运行固定在 arXiv 公告后 10 分钟：美东周日–周四 20:10（北京时间次日 09:10，夏令时 08:10）。画像与实验室约束可在“研究画像”中修改，状态会落盘并在 daemon 重启后恢复。
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-2 text-xs leading-5 text-muted-foreground">
                  <p><span className="font-medium text-foreground/80">证据边界：</span>监测阶段的分数来自摘要，不等于全文或实验复现；深度调研中的新颖性判断也只是初步查新。</p>
                  <p><span className="font-medium text-foreground/80">人工决定：</span>在“最终推荐”页可以接受、继续观察或暂不采用；决定会保留在后续轮次中。</p>
                  {snapshot.monitor.last_error ? <p className="text-amber-700 dark:text-amber-300">监测提示：{snapshot.monitor.last_error}</p> : null}
                  {loop.last_error ? <p className="text-rose-700 dark:text-rose-300">上一轮错误：{loop.last_error}</p> : null}
                </CardContent>
              </Card>
              <Card>
                <CardHeader className="pb-3">
                  <CardTitle className="text-[16px] text-foreground">最近事件</CardTitle>
                  <CardDescription className="text-xs">监测、机会、评估与定时的状态记录</CardDescription>
                </CardHeader>
                <CardContent className="max-h-80 space-y-2 overflow-y-auto pr-1">
                  {snapshot.events.length ? (
                    snapshot.events.slice().reverse().map((event, index) => (
                      <div key={`${event.time}-${index}`} className="border-b border-border/60 pb-2 last:border-0 last:pb-0">
                        <div className="flex items-center justify-between gap-2 text-[10px] text-muted-foreground">
                          <span>{EVENT_KIND_LABELS[event.kind] ?? event.kind}</span>
                          <span>{formatTime(event.time)}</span>
                        </div>
                        <p className="mt-0.5 text-xs leading-5 text-foreground/85">{event.message}</p>
                      </div>
                    ))
                  ) : (
                    <p className="text-xs text-muted-foreground">还没有事件。点击“立即运行一轮”开始。</p>
                  )}
                </CardContent>
              </Card>
            </div>
          </div>
        ) : null}

        {tab === 'profile' && form ? (
          <Card>
            <CardHeader>
              <SectionHeading
                title="研究画像与定时设置"
                description="画像会同时用于论文筛选、机会生成和深度评估。实验室能力与约束是判断“值得做真实实验”的必要条件，建议按实际情况修改。"
                action={dirty ? <Chip tone="amber">有未保存修改</Chip> : null}
              />
            </CardHeader>
            <CardContent className="space-y-5">
              <label className="block space-y-1.5 text-xs text-muted-foreground">
                <span>名称</span>
                <Input
                  value={form.name}
                  onChange={(event) => updateForm('name', event.target.value)}
                  className="h-9 rounded-md text-sm"
                />
              </label>
              <Textarea
                label="研究画像"
                value={form.research_profile}
                onChange={(event) => {
                  updateForm('research_profile', event.target.value)
                }}
                rows={8}
                className="min-h-[180px] text-sm leading-6"
              />
              <Textarea
                label="研究重点（每行一条）"
                value={directionsText}
                onChange={(event) => {
                  setDirectionsText(event.target.value)
                  setDirty(true)
                }}
                rows={5}
                className="min-h-[120px] text-sm leading-6"
              />
              <div className="grid gap-4 lg:grid-cols-2">
                <Textarea
                  label="实验室可用能力 / 设备 / 样品来源"
                  value={form.lab_capabilities}
                  onChange={(event) => updateForm('lab_capabilities', event.target.value)}
                  rows={4}
                  className="min-h-[100px] text-sm leading-6"
                />
                <Textarea
                  label="约束与偏好"
                  value={form.constraints}
                  onChange={(event) => updateForm('constraints', event.target.value)}
                  rows={4}
                  className="min-h-[100px] text-sm leading-6"
                />
              </div>
              <Textarea
                label="arXiv recent 来源（每行一个 URL）"
                value={sourcesText}
                onChange={(event) => {
                  setSourcesText(event.target.value)
                  setDirty(true)
                }}
                rows={4}
                className="min-h-[96px] font-mono text-xs leading-5"
                hint="监测只枚举这些固定 recent 页面；新增来源不会从搜索 API 补论文。"
              />
              <div className="grid gap-3 sm:grid-cols-2">
                <CheckboxField
                  checked={form.experimental_only}
                  onChange={(checked) => updateForm('experimental_only', checked)}
                  title="只保留实验论文"
                  description="要求论文对真实样品/器件进行了测量；纯理论、计算、综述不进入机会分析。"
                />
                <CheckboxField
                  checked={form.auto_loop}
                  onChange={(checked) => updateForm('auto_loop', checked)}
                  title="保存后开启定时监测"
                  description="固定在 arXiv 每日公告后 10 分钟运行（美东周日–周四 20:10）；也可以保存后在顶部按钮中开启。"
                />
              </div>
              <div>
                <div className="mb-2 text-xs font-medium text-foreground">监测与分析规模</div>
                <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-4">
                  <NumberField label="首次回看（小时）" value={form.lookback_hours} min={1} max={168} onChange={(value) => updateForm('lookback_hours', value)} />
                  <NumberField label="机会分析窗口（小时）" value={form.opportunity_window_hours} min={1} max={720} onChange={(value) => updateForm('opportunity_window_hours', value)} />
                  <NumberField label="每轮分析论文池" value={form.opportunity_pool_size} min={5} max={60} onChange={(value) => updateForm('opportunity_pool_size', value)} />
                  <NumberField label="每轮生成 lead 上限" value={form.top_leads} min={1} max={12} onChange={(value) => updateForm('top_leads', value)} />
                  <NumberField label="每轮深度调研上限" value={form.deep_scout_limit} min={0} max={5} onChange={(value) => updateForm('deep_scout_limit', value)} />
                  <NumberField label="最低画像契合度" value={form.minimum_research_fit} min={1} max={5} step={0.1} onChange={(value) => updateForm('minimum_research_fit', value)} />
                  <NumberField label="最低证据质量" value={form.minimum_evidence_quality} min={1} max={5} step={0.1} onChange={(value) => updateForm('minimum_evidence_quality', value)} />
                </div>
              </div>
              <details className="rounded-lg border border-border p-3">
                <summary className="cursor-pointer text-xs font-medium text-muted-foreground">高级选项</summary>
                <div className="mt-3 grid gap-3 sm:grid-cols-3">
                  <NumberField label="多样性权重 λ" value={form.diversity_lambda} min={0} max={1} step={0.05} onChange={(value) => updateForm('diversity_lambda', value)} />
                  <NumberField label="arXiv 请求间隔（秒）" value={form.request_delay_seconds} min={0} max={5} step={0.1} onChange={(value) => updateForm('request_delay_seconds', value)} />
                  <label className="space-y-1.5 text-xs text-muted-foreground">
                    <span>Codex 模型（留空用默认）</span>
                    <Input
                      value={form.analysis_model}
                      onChange={(event) => updateForm('analysis_model', event.target.value)}
                      placeholder="例如 gpt-6-luna"
                      className="h-9 rounded-md text-sm"
                    />
                  </label>
                </div>
              </details>
              <div className="flex flex-wrap items-center gap-2 border-t border-border pt-4">
                <Button onClick={() => void saveProfile()} disabled={Boolean(busyKey) || !dirty}>
                  {busyKey === 'save-profile' ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Save className="mr-2 h-4 w-4" />}
                  保存画像与设置
                </Button>
                <span className="text-[11px] text-muted-foreground">
                  保存后会立即应用；若开启定时监测，下一轮按 arXiv 公告时间表计算。
                </span>
              </div>
            </CardContent>
          </Card>
        ) : null}

        {tab === 'monitor' ? (
          <div className="space-y-3">
            <SectionHeading
              title={`论文监测（${snapshot.counts.papers}）`}
              description={`窗口内发现并已进入本地库的论文，按 arXiv 日期倒序排列。最近列表发现：${formatTime(snapshot.monitor.last_attempt_at)}；等待元数据重试：${snapshot.monitor.pending_entries} 篇。`}
              action={<Pager page={safePaperPage} pageCount={paperPageCount} total={filteredPapers.length} onPageChange={changePage(setPaperPage)} />}
            />
            {snapshot.papers.length ? (
              <div className="flex flex-wrap items-center gap-2 rounded-xl border border-border bg-card px-3 py-2.5">
                <span className="text-xs font-medium text-foreground/80">筛选</span>
                <KeywordSearchInput
                  ariaLabel="按关键词搜索论文"
                  value={paperSearchQuery}
                  onChange={setPaperSearchQuery}
                  placeholder="搜索标题、摘要、作者、标签…（如 UTe2）"
                  className="w-full sm:w-[260px]"
                />
                <select
                  aria-label="按论文分类筛选"
                  value={paperTypeFilter}
                  onChange={(event) => setPaperTypeFilter(event.target.value)}
                  className="h-8 max-w-[220px] rounded-md border border-border bg-background px-2 text-xs text-foreground outline-none focus:border-sky-400"
                >
                  <option value="all">全部分类</option>
                  {paperTypeOptions.map((type) => (
                    <option key={type} value={type}>{TYPE_LABELS[type] ?? type}</option>
                  ))}
                </select>
                <select
                  aria-label="按论文标签筛选"
                  value={paperTagFilter}
                  onChange={(event) => setPaperTagFilter(event.target.value)}
                  className="h-8 max-w-[220px] rounded-md border border-border bg-background px-2 text-xs text-foreground outline-none focus:border-sky-400"
                >
                  <option value="all">全部标签</option>
                  {paperTagOptions.map(([tag, count]) => (
                    <option key={tag} value={tag}>{tag}（{count}）</option>
                  ))}
                </select>
                {(paperTypeFilter !== 'all' || paperTagFilter !== 'all' || paperSearchQuery.trim()) ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-8 rounded-full px-3 text-xs"
                    onClick={() => {
                      setPaperTypeFilter('all')
                      setPaperTagFilter('all')
                      setPaperSearchQuery('')
                    }}
                  >
                    清除筛选
                  </Button>
                ) : null}
                <span className="ml-auto text-xs text-muted-foreground">
                  筛选结果 {filteredPapers.length} / {snapshot.papers.length} 篇 · 按 arXiv 日期倒序
                </span>
              </div>
            ) : null}
            {snapshot.papers.length ? (
              filteredPapers.length ? paperGroups.map((group) => (
                <DayGroup key={group.key} label={group.label} count={group.items.length}>
                  {group.items.map((paper) => <PaperCard key={paper.arxiv_id} paper={paper} />)}
                </DayGroup>
              )) : (
                <Card><CardContent className="p-6 text-sm text-muted-foreground">没有符合当前关键词、分类或标签条件的论文。</CardContent></Card>
              )
            ) : (
              <Card><CardContent className="p-6 text-sm text-muted-foreground">还没有论文。点击“立即运行一轮”开始监测。</CardContent></Card>
            )}
            {filteredPapers.length ? (
              <div className="flex justify-end pt-1">
                <Pager page={safePaperPage} pageCount={paperPageCount} total={filteredPapers.length} onPageChange={changePage(setPaperPage)} />
              </div>
            ) : null}
          </div>
        ) : null}

        {tab === 'leads' ? (
          <div className="space-y-3">
            <SectionHeading
              title={`机会分析（${snapshot.counts.leads}）`}
              description="这一层从通过实验门槛的近期论文里提炼方向和样品候选，按最近更新时间倒序排列。初步评分与新颖性判断都是 provisional；只有经过深度调研的 lead 才会进入最终推荐。"
              action={<Pager page={safeLeadPage} pageCount={leadPageCount} total={filteredLeads.length} onPageChange={changePage(setLeadPage)} />}
            />
            {snapshot.leads.length ? (
              <div className="flex flex-wrap items-center gap-2 rounded-xl border border-border bg-card px-3 py-2.5">
                <span className="text-xs font-medium text-foreground/80">筛选</span>
                <KeywordSearchInput
                  ariaLabel="按关键词搜索机会线索"
                  value={leadSearchQuery}
                  onChange={setLeadSearchQuery}
                  placeholder="搜索标题、摘要、材料、评估依据…"
                  className="w-full sm:w-[260px]"
                />
                <select
                  aria-label="按机会类型筛选"
                  value={leadKindFilter}
                  onChange={(event) => setLeadKindFilter(event.target.value)}
                  className="h-8 max-w-[220px] rounded-md border border-border bg-background px-2 text-xs text-foreground outline-none focus:border-sky-400"
                >
                  <option value="all">全部类型</option>
                  {Object.entries(KIND_LABELS).map(([value, label]) => (
                    <option key={value} value={value}>{label}</option>
                  ))}
                </select>
                <select
                  aria-label="按深度评估状态筛选"
                  value={leadAssessmentFilter}
                  onChange={(event) => setLeadAssessmentFilter(event.target.value)}
                  className="h-8 max-w-[220px] rounded-md border border-border bg-background px-2 text-xs text-foreground outline-none focus:border-sky-400"
                >
                  <option value="all">全部评估状态</option>
                  <option value="assessed">已深度评估</option>
                  <option value="unassessed">待深度评估</option>
                </select>
                {(leadKindFilter !== 'all' || leadAssessmentFilter !== 'all' || leadSearchQuery.trim()) ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-8 rounded-full px-3 text-xs"
                    onClick={() => {
                      setLeadKindFilter('all')
                      setLeadAssessmentFilter('all')
                      setLeadSearchQuery('')
                    }}
                  >
                    清除筛选
                  </Button>
                ) : null}
                <span className="ml-auto text-xs text-muted-foreground">
                  筛选结果 {filteredLeads.length} / {leads.length} 条 · 按更新时间倒序
                </span>
              </div>
            ) : null}
            {snapshot.leads.length ? (
              filteredLeads.length ? leadGroups.map((group) => (
                <DayGroup key={group.key} label={group.label} count={group.items.length}>
                  {group.items.map((lead) => <LeadCard key={lead.id} lead={lead} />)}
                </DayGroup>
              )) : (
                <Card><CardContent className="p-6 text-sm text-muted-foreground">没有符合当前关键词、类型或评估状态的线索。</CardContent></Card>
              )
            ) : (
              <Card><CardContent className="p-6 text-sm text-muted-foreground">还没有机会线索。先运行一轮监测与机会分析。</CardContent></Card>
            )}
            {filteredLeads.length ? (
              <div className="flex justify-end pt-1">
                <Pager page={safeLeadPage} pageCount={leadPageCount} total={filteredLeads.length} onPageChange={changePage(setLeadPage)} />
              </div>
            ) : null}
          </div>
        ) : null}

        {tab === 'recommendations' ? (
          <div className="space-y-3">
            <SectionHeading
              title={`最终推荐（${snapshot.recommendations.length}）`}
              description="综合可行性、创新性、影响与画像契合度后的初步排序，当前按最近更新时间倒序排列。推荐不等于已经验证；请根据实验室实际能力阅读依据后决定。"
              action={<Pager page={safeRecommendationPage} pageCount={recommendationPageCount} total={filteredRecommendations.length} onPageChange={changePage(setRecommendationPage)} />}
            />
            {snapshot.recommendations.length ? (
              <div className="flex flex-wrap items-center gap-2 rounded-xl border border-border bg-card px-3 py-2.5">
                <span className="text-xs font-medium text-foreground/80">筛选</span>
                <KeywordSearchInput
                  ariaLabel="按关键词搜索最终推荐"
                  value={recommendationSearchQuery}
                  onChange={setRecommendationSearchQuery}
                  placeholder="搜索标题、理由、先例、实验建议…"
                  className="w-full sm:w-[260px]"
                />
                <select
                  aria-label="按推荐结论筛选"
                  value={recommendationStatusFilter}
                  onChange={(event) => setRecommendationStatusFilter(event.target.value)}
                  className="h-8 max-w-[220px] rounded-md border border-border bg-background px-2 text-xs text-foreground outline-none focus:border-sky-400"
                >
                  <option value="all">全部结论</option>
                  {recommendationStatusOptions.map(([value, label]) => (
                    <option key={value} value={value}>{label}</option>
                  ))}
                </select>
                <select
                  aria-label="按推荐类型筛选"
                  value={recommendationKindFilter}
                  onChange={(event) => setRecommendationKindFilter(event.target.value)}
                  className="h-8 max-w-[220px] rounded-md border border-border bg-background px-2 text-xs text-foreground outline-none focus:border-sky-400"
                >
                  <option value="all">全部类型</option>
                  {recommendationKindOptions.map((kind) => (
                    <option key={kind} value={kind}>{KIND_LABELS[kind] ?? kind}</option>
                  ))}
                </select>
                {(recommendationStatusFilter !== 'all' || recommendationKindFilter !== 'all' || recommendationSearchQuery.trim()) ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-8 rounded-full px-3 text-xs"
                    onClick={() => {
                      setRecommendationStatusFilter('all')
                      setRecommendationKindFilter('all')
                      setRecommendationSearchQuery('')
                    }}
                  >
                    清除筛选
                  </Button>
                ) : null}
                <span className="ml-auto text-xs text-muted-foreground">
                  筛选结果 {filteredRecommendations.length} / {recommendations.length} 条 · 按更新时间倒序
                </span>
              </div>
            ) : null}
            {snapshot.recommendations.length ? (
              filteredRecommendations.length ? recommendationGroups.map((group) => (
                <DayGroup key={group.key} label={group.label} count={group.items.length}>
                  {group.items.map((recommendation) => (
                    <RecommendationCard
                      key={recommendation.lead_id}
                      recommendation={recommendation}
                      lead={leadById.get(recommendation.lead_id)}
                      busyKey={busyKey}
                      running={running}
                      onDecide={(leadId, status) => void decide(leadId, status)}
                    />
                  ))}
                </DayGroup>
              )) : (
                <Card><CardContent className="p-6 text-sm text-muted-foreground">没有符合当前关键词、结论或类型的推荐。</CardContent></Card>
              )
            ) : (
              <Card>
                <CardContent className="flex flex-col items-start gap-3 p-6 text-sm text-muted-foreground">
                  <p>还没有完成深度评估的推荐。运行一轮后，候选项会自动经过文献调研与可行性评估。</p>
                  <Button variant="outline" size="sm" onClick={() => setTab('leads')}>
                    <Lightbulb className="mr-2 h-4 w-4" /> 查看机会线索
                  </Button>
                </CardContent>
              </Card>
            )}
            {filteredRecommendations.length ? (
              <div className="flex justify-end pt-1">
                <Pager page={safeRecommendationPage} pageCount={recommendationPageCount} total={filteredRecommendations.length} onPageChange={changePage(setRecommendationPage)} />
              </div>
            ) : null}
          </div>
        ) : null}

      </main>
    </div>
  )
}
