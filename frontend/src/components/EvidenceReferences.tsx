import type { RecipeEvidenceRecord } from '../types/recipe';

interface EvidenceReferencesProps {
  evidenceIds?: string[];
  evidence: RecipeEvidenceRecord[];
  mediaNames: Map<string, string>;
}

function formatTime(seconds: number | null | undefined): string | undefined {
  if (typeof seconds !== 'number' || !Number.isFinite(seconds) || seconds < 0) return undefined;
  const total = Math.floor(seconds);
  return [Math.floor(total / 3600), Math.floor((total % 3600) / 60), total % 60]
    .map((part) => String(part).padStart(2, '0')).join(':');
}

export function EvidenceReferences({ evidenceIds = [], evidence, mediaNames }: EvidenceReferencesProps) {
  const byId = new Map(evidence.map((item) => [item.evidence_id, item]));
  const references = evidenceIds.map((id) => byId.get(id)).filter((item) => item !== undefined);
  return (
    <div className="rounded-sm border border-outline bg-stone-grey/25 p-2.5 flex flex-col gap-1.5">
      <span className="font-label text-label-sm uppercase text-muted-charcoal">Source evidence</span>
      {references.length === 0 ? (
        <span className="font-body text-body-sm text-muted-charcoal italic">No source evidence is linked to this item.</span>
      ) : references.map((item) => {
        const time = formatTime(item.timestamp_seconds);
        return (
          <div key={item.evidence_id} className="font-body text-body-sm text-charcoal">
            <div className="flex flex-wrap gap-x-2 text-muted-charcoal">
              <span>{mediaNames.get(item.sample_id) || item.sample_id}</span>
              {time && <span>At {time}</span>}
              {item.confidence && <span>Evidence confidence: {item.confidence}</span>}
            </div>
            {(item.text || item.description) && <p className="whitespace-pre-wrap">{item.text || item.description}</p>}
            {item.label && <span className="text-muted-charcoal">Observation: {item.label}</span>}
          </div>
        );
      })}
    </div>
  );
}
