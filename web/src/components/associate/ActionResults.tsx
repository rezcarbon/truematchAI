'use client';

import { Card } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';

/**
 * Structured rendering of executed front-door action results (Phase B
 * completion, added by Revan 2026-12-07).
 *
 * The live POST /front-door/chat response carries full result payloads on
 * its actions; resumed transcripts carry only {type, status} summaries, so
 * this component renders nothing for history entries — by design.
 *
 * Field shapes are the real backend contracts (app/services/action_handlers.py):
 * - rank result: { scored_candidates, pool_mode, rankings: [ { candidate_id,
 *   candidate_name?, score (0-100), confidence, criterion_evaluations,
 *   disqualified?, disqualify_reason?, winner_signals?, risk_flags } ] }
 * - rescue_scan result: { scanned, shortlist_size, threshold, rescued:
 *   [ { candidate_id, candidate_name?, winner_overall (0-1),
 *   winner_family_scores, top_evidence_claims, filter_failures } ] }
 * All access is defensive: absent fields are omitted, never invented.
 */

type AnyRec = Record<string, any>;

interface ActionLike {
  type: string;
  status: string;
  result?: AnyRec;
}

const FAMILY_LABELS: Record<string, string> = {
  delivered_outcomes: 'Delivered outcomes',
  trajectory: 'Trajectory',
  ownership_under_adversity: 'Ownership under adversity',
  learning_velocity: 'Learning velocity',
  consistency: 'Consistency',
};

function familyEntries(scores: AnyRec | undefined): Array<[string, number]> {
  if (!scores) return [];
  return Object.entries(scores).filter(
    (entry): entry is [string, number] => typeof entry[1] === 'number',
  );
}

function FamilyScores({ scores }: { scores: AnyRec | undefined }) {
  const entries = familyEntries(scores);
  if (entries.length === 0) return null;
  return (
    <div className="mt-2 space-y-1">
      {entries.map(([key, value]) => {
        const pct = Math.round((value <= 1 ? value * 100 : value));
        return (
          <div key={key} className="flex items-center gap-2 text-xs">
            <span className="w-40 text-gray-600">
              {FAMILY_LABELS[key] || key}
            </span>
            <div className="flex-1 h-1.5 bg-gray-200 rounded">
              <div
                className="h-1.5 bg-emerald-600 rounded"
                style={{ width: `${Math.min(100, Math.max(0, pct))}%` }}
              />
            </div>
            <span className="w-8 text-right font-medium">{pct}</span>
          </div>
        );
      })}
    </div>
  );
}

function Claims({ claims }: { claims: any[] | undefined }) {
  if (!claims || claims.length === 0) return null;
  return (
    <ul className="mt-2 space-y-1">
      {claims.slice(0, 3).map((claim, i) => {
        const text = typeof claim === 'string' ? claim : claim?.text;
        const tier = typeof claim === 'string' ? null : claim?.tier;
        if (!text) return null;
        return (
          <li key={i} className="text-xs text-gray-700 flex items-start gap-1.5">
            <span className="flex-1">{text}</span>
            {tier && (
              <Badge variant="secondary" className="text-[10px] shrink-0">
                {tier}
              </Badge>
            )}
          </li>
        );
      })}
    </ul>
  );
}

function CriterionChips({ evaluations }: { evaluations: any[] | undefined }) {
  if (!evaluations || evaluations.length === 0) return null;
  return (
    <div className="mt-2 flex flex-wrap gap-1">
      {evaluations.map((ev, i) => {
        const name = ev?.criterion ?? ev?.name ?? 'criterion';
        const status = ev?.status ?? '';
        const bad = status === 'not_met' || status === 'failed';
        return (
          <Badge
            key={i}
            variant={bad ? 'destructive' : 'secondary'}
            className="text-[10px]"
          >
            {name}
            {status ? `: ${status}` : ''}
          </Badge>
        );
      })}
    </div>
  );
}

function displayName(entry: AnyRec): string {
  return (
    entry.candidate_name ||
    entry.name ||
    entry.candidate_title ||
    (entry.candidate_id ? String(entry.candidate_id).slice(0, 8) : 'Candidate')
  );
}

function KnockoutAudit({ knockoutAudit }: { knockoutAudit: AnyRec | undefined }) {
  if (!knockoutAudit || !knockoutAudit.knockouts || knockoutAudit.knockouts.length === 0) return null;

  return (
    <Card className="p-3 w-full max-w-2xl border-orange-300 bg-orange-50">
      <p className="text-sm font-semibold text-orange-900">Knockout Audit Warning</p>
      <div className="mt-2 space-y-2">
        {knockoutAudit.knockouts.map((ko: AnyRec, i: number) => (
          <div key={i} className="text-xs text-orange-800 border-l-2 border-orange-400 pl-2">
            <p className="font-medium">{ko.raw}</p>
            <p className="text-orange-700 mt-0.5">
              {ko.affected_count} candidates meet this functionally but fail on title
              {ko.top_affected_count ? ` (${ko.top_affected_count} are strong candidates)` : ''}
            </p>
            {ko.suggestion && (
              <p className="mt-1 text-orange-700 italic">{ko.suggestion}</p>
            )}
          </div>
        ))}
      </div>
    </Card>
  );
}

function TranslationSheet({ sheet }: { sheet: AnyRec[] | undefined }) {
  if (!sheet || sheet.length === 0) return null;

  return (
    <details className="text-xs border-t pt-1.5 mt-1.5">
      <summary className="cursor-pointer font-medium text-blue-700">Evidence in your terms</summary>
      <div className="mt-2 space-y-2 pl-2">
        {sheet.map((role: AnyRec, i: number) => (
          <div key={i} className="border-l border-gray-300 pl-2 pb-1.5">
            <p className="font-medium text-gray-900">{role.original_title}</p>
            {role.company && <p className="text-xs text-gray-600">{role.company} ({role.start_year}–{role.end_year})</p>}
            {Array.isArray(role.aligned_capabilities) && role.aligned_capabilities.length > 0 && (
              <div className="mt-1 flex flex-wrap gap-1">
                {role.aligned_capabilities.map((cap: string, j: number) => (
                  <Badge key={j} variant="secondary" className="text-[10px]">{cap}</Badge>
                ))}
              </div>
            )}
            {Array.isArray(role.evidence_claims) && role.evidence_claims.length > 0 && (
              <ul className="mt-1 space-y-0.5">
                {role.evidence_claims.map((claim: AnyRec, j: number) => (
                  <li key={j} className="text-gray-700 flex items-start gap-1.5">
                    <span className="flex-1">{claim.text}</span>
                    {claim.verification_tier && (
                      <Badge variant="secondary" className="text-[10px] shrink-0">{claim.verification_tier}</Badge>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        ))}
      </div>
    </details>
  );
}

function RankResult({ result }: { result: AnyRec }) {
  const rankings: AnyRec[] = Array.isArray(result.rankings) ? result.rankings : [];
  return (
    <div className="space-y-2 w-full">
      {result.knockout_audit && <KnockoutAudit knockoutAudit={result.knockout_audit} />}
      <Card className="p-3 w-full max-w-2xl">
        <div className="flex items-center justify-between">
          <p className="text-sm font-semibold">Shortlist</p>
          <p className="text-xs text-gray-500">
            {result.scored_candidates ?? rankings.length} scored
            {result.pool_mode
              ? ` · ${result.pool_mode === 'company_pool' ? 'your pool' : 'global pool'}`
              : ''}
          </p>
        </div>
        <div className="mt-2 space-y-3">
          {rankings.map((entry, i) => (
            <div key={i} className="border-t pt-2 first:border-t-0 first:pt-0">
              <div className="flex items-center justify-between">
                <p className="text-sm font-medium">
                  {entry.rank ?? i + 1}. {displayName(entry)}
                </p>
                <div className="flex items-center gap-1.5">
                  {entry.confidence && (
                    <Badge variant="secondary" className="text-[10px]">
                      {entry.confidence}
                    </Badge>
                  )}
                  <Badge className="text-xs">{entry.score}</Badge>
                </div>
              </div>
              {entry.disqualified && (
                <p className="mt-1 text-xs font-medium text-red-700">
                  Disqualifier flagged
                  {entry.disqualify_reason ? `: ${entry.disqualify_reason}` : ''}
                </p>
              )}
              <FamilyScores scores={entry.winner_signals?.signal_family_scores} />
              <Claims claims={entry.winner_signals?.claims} />
              <CriterionChips evaluations={entry.criterion_evaluations} />
              {Array.isArray(entry.risk_flags) && entry.risk_flags.length > 0 && (
                <p className="mt-1 text-xs text-amber-700">
                  Risk flags: {entry.risk_flags.map((f: any) => (typeof f === 'string' ? f : f?.flag || f?.type || '')).filter(Boolean).join(', ')}
                </p>
              )}
              {entry.translation_sheet && <TranslationSheet sheet={entry.translation_sheet} />}
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}

function RescueResult({ result }: { result: AnyRec }) {
  const rescued: AnyRec[] = Array.isArray(result.rescued) ? result.rescued : [];
  if (rescued.length === 0) return null;
  return (
    <Card className="p-3 w-full max-w-2xl border-amber-300">
      <div className="flex items-center justify-between">
        <p className="text-sm font-semibold">Rejected-Pile Rescue</p>
        <p className="text-xs text-gray-500">
          {result.scanned ?? rescued.length} scanned · threshold {result.threshold}
        </p>
      </div>
      <div className="mt-2 space-y-3">
        {rescued.map((entry, i) => (
          <div key={i} className="border-t pt-2 first:border-t-0 first:pt-0">
            <div className="flex items-center justify-between">
              <p className="text-sm font-medium">{displayName(entry)}</p>
              {typeof entry.winner_overall === 'number' && (
                <Badge className="text-xs">
                  winner {Math.round(entry.winner_overall * 100)}
                </Badge>
              )}
            </div>
            {Array.isArray(entry.filter_failures) && entry.filter_failures.length > 0 && (
              <div className="mt-1 space-y-0.5">
                {entry.filter_failures.map((f: any, j: number) => (
                  <p key={j} className="text-xs text-gray-600">
                    <span className="font-medium">Missed gate — {f?.criterion ?? 'filter'}:</span>{' '}
                    {f?.reason ?? ''}
                  </p>
                ))}
              </div>
            )}
            <FamilyScores scores={entry.winner_family_scores} />
            <Claims claims={entry.top_evidence_claims} />
            {entry.translation_sheet && <TranslationSheet sheet={entry.translation_sheet} />}
          </div>
        ))}
      </div>
    </Card>
  );
}

export function ActionResults({ actions }: { actions?: ActionLike[] }) {
  const renderable = (actions || []).filter(
    (a) => a.status === 'completed' && a.result && (a.type === 'rank' || a.type === 'rescue_scan'),
  );
  if (renderable.length === 0) return null;
  return (
    <div className="mt-2 space-y-2 w-full">
      {renderable.map((a, i) =>
        a.type === 'rank' ? (
          <RankResult key={i} result={a.result!} />
        ) : (
          <RescueResult key={i} result={a.result!} />
        ),
      )}
    </div>
  );
}
