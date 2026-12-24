const FACTOR_LABELS: Record<string, string> = {
  duty_hours: "Duty hours",
  deployment_pressure: "Deployment intensity",
  leave_frequency: "Leave activity",
  mood_score: "Voluntary check-in mood",
  checkin_gap_days: "Check-in gap",
  resting_heart_rate: "Simulated resting heart rate",
};

const TIER_LABELS: Record<string, string> = {
  informal_checkin: "Optional informal check-in conversation",
  structured_conversation: "Voluntary structured support conversation",
  referral: "Optional welfare referral",
};

const STATUS_LABELS: Record<string, string> = {
  open: "Open",
  reviewed: "Reviewed by officer",
  follow_up_scheduled: "Follow-up scheduled",
  closed: "Closed",
};

const LIMITATION_REASON_LABELS: Record<string, string> = {
  stale_source_data: "Source data is outside the freshness window",
  missing_source_data: "No dated source records are available",
  computation_unavailable: "Computation is temporarily unavailable",
};

export function formatFactorLabel(factor: string): string {
  return FACTOR_LABELS[factor] ?? factor.replace(/_/g, " ");
}

export function formatTierLabel(tier?: string | null): string {
  if (!tier) return "Welfare Officer review";
  return TIER_LABELS[tier] ?? tier.replace(/_/g, " ");
}

export function formatStatusLabel(status: string): string {
  return STATUS_LABELS[status] ?? status.replace(/_/g, " ");
}

export function formatLimitationReason(reason: string): string {
  return LIMITATION_REASON_LABELS[reason] ?? "Data limitation reported";
}

export function formatTimestamp(value?: string | null): string {
  if (!value) return "Not recorded";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}
