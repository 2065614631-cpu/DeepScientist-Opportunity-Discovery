# Experimental opportunity-discovery pipeline

This branch adds one integrated research opportunity workflow to the existing DeepScientist Web UI:

`profile -> arXiv monitor -> opportunity analysis (direction/sample) -> deep literature & feasibility assessment -> final recommendation -> user decision -> next cycle`

The feature is experimental. It lives beside quests rather than turning every opportunity into a full DeepScientist quest automatically. Data is kept in `$DEEPSCIENTIST_HOME/opportunity/`; by default analysis uses the local Codex CLI login. An optional OpenAI-compatible Chat API backend can be enabled through local environment variables (see "Optional OpenAI-compatible analysis API" below); the feature never writes API keys into opportunity data.

## UI and API

Open `/opportunity` from the landing page navigation ("机会发现" / "Discover"). The page has tabs for the profile, monitored papers, opportunity leads and final recommendations. The monitored-paper library supports keyword search across title, summary, authors, tags and methods (normalizing superscript/subscript forms such as UTe₂ ↔ UTe2), article-type/tag filters, date-descending order, and collapsible per-day groups. Opportunity leads and final recommendations also have keyword search plus type/assessment or status/type filters; they are ordered by latest update and grouped by day. Pagination is preserved. The page also shows the current cycle stage and supports:

- saving the profile, lab capabilities, constraints, sources, thresholds and the fixed schedule switch;
- running one cycle now;
- enabling/disabling the fixed arXiv announcement schedule;
- accepting, watching or rejecting an assessed lead.

The API is deliberately small:

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/opportunity` | Full UI snapshot |
| PUT | `/api/opportunity/profile` | Validate and save profile + loop settings |
| POST | `/api/opportunity/run` | Request one cycle |
| POST | `/api/opportunity/loop/start` | Enable the fixed arXiv announcement schedule |
| POST | `/api/opportunity/loop/stop` | Disable scheduling; a running cycle may finish |
| POST | `/api/opportunity/leads/{lead_id}/decision` | Save a decision; accepting creates and starts a research quest |

## Code layout

- `src/deepscientist/opportunity/profile.py` — editable research profile and validation.
- `src/deepscientist/opportunity/store.py` — atomic JSON files under `opportunity/`.
- `src/deepscientist/opportunity/arxiv.py` — polite recent-page enumeration and abstract-page metadata fetching.
- `src/deepscientist/opportunity/scoring.py` — confidence-calibrated paper score and recommendation score.
- `src/deepscientist/opportunity/ai.py` — read-only Codex CLI / OpenAI-compatible Chat API structured-output adapters.
- `src/deepscientist/opportunity/prompts.py` — schemas and prompts for screening, scoring, opportunities and deep assessment.
- `src/deepscientist/opportunity/pipeline.py` — monitor, opportunity, deep-scout and recommendation stages.
- `src/deepscientist/opportunity/service.py` — daemon-owned persistent loop, scheduling, snapshots and decisions.
- `src/deepscientist/opportunity/quest_export.py` — accepted-lead to DeepScientist quest brief builder.
- `src/deepscientist/daemon/api/router.py`, `handlers.py`, `app.py` — the narrow API/lifecycle integration.
- `src/ui/src/pages/OpportunityPage.tsx` and `src/ui/src/lib/api/opportunity.ts` — the new page and its client.
- `tests/test_opportunity.py` — scoring, profile, parser and store tests.

## Monitor and scoring contract

Monitoring enumerates only configured `/list/<category>/recent` pages. It verifies listing totals and page counts; an incomplete listing raises instead of silently advancing the cursor. Canonical arXiv abstract pages are then fetched only for entries discovered on those listings. New or changed versions go through two structured-output stages (Codex CLI by default, or the optional API backend):

1. screening into `experimental`, `theoretical`, `computational`, `review` or `uncertain`;
2. structured scoring for experimental candidates (or all candidates when `experimental_only` is off).

The default profile uses the three condensed-matter recent pages from the academic-assistant example. The `experimental` gate requires actual measurements on a physical sample or device. Paper scores use the v2 weights (relevance 40%, confidence-adjusted quality 45%, actionability 15%), with abstract-only evidence at 0.6 confidence and a 60 quality prior. Scores are preliminary evidence, not a reading of the full paper.

## Opportunity and recommendation

Opportunity analysis receives the recent eligible paper pool, profile/lab context and previous decisions. It produces concrete `direction` or `sample` leads with supporting arXiv IDs, provisional scores, risks and suggested measurements.

With the Codex backend, deep scouting can use Codex web search to assess literature overlap, novelty, feasibility, sample requirements, risks and a proposed real experiment. With the Chat API backend, which has no web-search tool, the prompt instead restricts the assessment to the injected deterministic arXiv candidates and supplied abstracts, and does not claim external web coverage. Source URLs are stored with the assessment. The final 1–5 score is transparent: feasibility 30%, novelty 25%, impact 25%, fit 20%. Leads are filtered to `recommended`, `watch` or `not_recommended`, always marked as preliminary until reviewed by a human. User decisions are persisted and shown in later cycles.

Before the deep-scout model call, the pipeline asks the model for several broad arXiv API queries, executes them deterministically, deduplicates the hits, and injects them into the prompt as mandatory prior-work candidates. The response must list `closest_prior_work` and explain coverage/limits in `novelty_audit`; a close hit caps novelty unless a real difference is stated. This guardrail was added after an external review found arXiv:2601.01643, a relevant pressure O K-edge RIXS study the first LSCO audit had missed. Coverage is still limited to arXiv API recall and generated queries, so “no hit” is not a novelty or priority claim.

### Accepted leads become research quests

`Accept and create research task` is the one decision with a side effect: it creates a normal DeepScientist quest (autonomous workspace, user-gated decisions, 24-hour budget) whose brief contains the lead, supporting papers, deep assessment, sources, profile and cautions, then starts it through the normal quest chat path. The link to `/projects/{quest_id}` appears on the recommendation card. Creating the quest is idempotent: accepting the same lead again returns the existing task instead of making a duplicate. `Watch` and `Reject` only save the decision. If quest creation fails, the accepted decision and the error are kept so the user can retry. Changing the decision later does not stop an already-created quest.

## Optional OpenAI-compatible analysis API

The default backend is the local Codex CLI. To use an existing OpenAI-compatible Chat Completions API instead, set these environment variables and restart the daemon:

| Variable | Meaning |
| --- | --- |
| `DEEPSCIENTIST_OPPORTUNITY_API_BASE_URL` | Required to enable the API backend; e.g. `https://your-gateway.example/v1`. |
| `DEEPSCIENTIST_OPPORTUNITY_API_MODEL` | Required model id; a profile `analysis_model` overrides it for a call. |
| `DEEPSCIENTIST_OPPORTUNITY_API_KEY` | Bearer key (or use the next variable). |
| `DEEPSCIENTIST_OPPORTUNITY_API_KEY_ENV` | Optional name of an existing environment variable that holds the key. |
| `DEEPSCIENTIST_OPPORTUNITY_API_MAX_TOKENS` | Optional, default 32768. |

All opportunity calls (screening, scoring, opportunity generation, arXiv query generation and deep-scout) go to `{base_url}/chat/completions` with strict `json_schema` response formatting and the original schemas. Without the base URL the Codex CLI remains the backend.

**Boundary:** the Chat API backend has no web-search tool. The deep-scout prompt removes the web-search instruction and limits evidence to the injected arXiv API candidates, trigger-paper abstracts and supplied material; sources must not be invented. Use a web-search-capable Codex backend when an actual web search is required. Keep API keys in local environment or a chmod-600 local env file; never commit them.

## Fixed arXiv announcement schedule

`OpportunityService` owns one daemon thread. Automatic runs are scheduled at **20:10 US Eastern, Sunday through Thursday** — ten minutes after arXiv’s new-submission announcement; there are no Friday or Saturday runs. The timezone conversion follows US daylight saving time (09:10 Beijing in winter, 08:10 in summer). Next run time, current stage, last error and cycle count are persisted in `opportunity/state.json`; re-enabling or restarting resumes the saved schedule. The thread sleeps until the scheduled time and wakes only for a schedule/manual-run/start/stop request. Cycles are single-flight and manual runs are queued on the same thread. If an automatic cycle fails, retry after 5, 15, then 45 minutes; after those quick retries it falls back to the next fixed announcement slot. A successful cycle resets the failure counter.

## Running from this checkout

```bash
cd ~/deepscientist-dev
npm --prefix src/ui install
npm --prefix src/ui run build

export PYTHONPATH="$HOME/deepscientist-dev/src"
export DEEPSCIENTIST_REPO_ROOT="$HOME/deepscientist-dev"
"$HOME/DeepScientist/runtime/python-env/bin/python" -m deepscientist.cli \
  --home "$HOME/DeepScientist" daemon --host 0.0.0.0 --port 20999 --auth false
```

The daemon needs the same proxy environment and Codex login it normally uses. If Codex is not on `PATH`, set `DEEPSCIENTIST_OPPORTUNITY_CODEX` to its executable. Build the UI before starting the daemon so it serves the new bundle.

Tests:

```bash
PYTHONPATH="$HOME/deepscientist-dev/src" \
"$HOME/DeepScientist/runtime/python-env/bin/python" -m pytest -q tests/test_opportunity.py
```

## Known limits

- This is a prototype, not a peer-reviewed novelty service. Deep-scout sources and conclusions need human checking.
- Monitor evidence is abstract-only; full text, figure checks and independent sample availability are not automated.
- The monitor uses recent pages, not every arXiv category or arbitrary searches. New sources can be added in the profile but must be arXiv recent listing URLs.
- Accepting a lead creates an autonomous, user-gated research quest; it does not itself perform an experiment. A later decision change does not cancel that quest; manage it from the quest page.
- Model cost, latency and availability follow the configured Codex account. A failed stage keeps earlier state and is retried on a later cycle.
