import type { AlertItem } from "../../types/auth";
import {
  formatFactorLabel,
  formatStatusLabel,
  formatTierLabel,
  formatTimestamp,
} from "../../config/welfareLabels";

interface AlertCardProps {
  alert: AlertItem;
  onLog: (alert: AlertItem) => void;
  onViewNotes: (alert: AlertItem) => void;
}

export default function AlertCard({ alert, onLog, onViewNotes }: AlertCardProps) {
  return (
    <article
      className="role-panel alert-card"
      style={{
        border: "1px solid #dbe4d2",
        borderRadius: "16px",
        padding: "1.25rem",
        background: "#ffffff",
        boxShadow: "0 8px 24px rgba(15, 23, 42, 0.06)",
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", gap: "1rem" }}>
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
            <span style={{ color: "#6b8f1a", fontSize: "0.75rem", fontWeight: 700 }}>
              WELFARE-SUPPORT PATTERN
            </span>
            <span style={statusPillStyle}>{formatStatusLabel(alert.status)}</span>
          </div>
          <h3 style={{ margin: "0.4rem 0", color: "#0f172a" }}>{alert.person_id}</h3>
          <div style={{ color: "#64748b", fontSize: "0.85rem" }}>
            Flagged {formatTimestamp(alert.flagged_at)} · Pattern worth a voluntary check-in
          </div>
        </div>
        <div style={{ textAlign: "right" }}>
          <div style={{ color: "#0f172a", fontSize: "1.6rem", fontWeight: 800 }}>
            {alert.display_score}
          </div>
          <div style={{ color: "#64748b", fontSize: "0.75rem" }}>support indicator</div>
        </div>
      </div>

      <div style={{ marginTop: "1rem", display: "grid", gap: "0.5rem" }}>
        {alert.factors.map((factor) => (
          <div
            key={`${factor.factor}-${factor.deviation}`}
            className="alert-factor"
            style={{ padding: "0.65rem 0.75rem", borderRadius: "10px", background: "#f5f9ee" }}
          >
            <strong style={{ color: "#334155" }}>{formatFactorLabel(factor.factor)}</strong>
            <span style={{ color: "#64748b" }}> — {factor.deviation}</span>
          </div>
        ))}
      </div>

      {alert.follow_up_date ? (
        <div style={{ marginTop: "0.85rem", color: "#536329", fontSize: "0.85rem" }}>
          Voluntary follow-up scheduled for {alert.follow_up_date}
        </div>
      ) : null}

      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.75rem", flexWrap: "wrap", marginTop: "1rem" }}>
        <span style={{ color: "#536329", fontSize: "0.85rem" }}>
          Suggested support prompt: {formatTierLabel(alert.suggested_tier)}
        </span>
        <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
          {alert.has_checkin_notes ? (
            <button
              type="button"
              onClick={() => onViewNotes(alert)}
              style={secondaryButtonStyle}
            >
              View check-in notes (audited)
            </button>
          ) : null}
          <button
            type="button"
            onClick={() => onLog(alert)}
            style={primaryButtonStyle}
          >
            Log outcome
          </button>
        </div>
      </div>
    </article>
  );
}

const statusPillStyle = {
  display: "inline-flex",
  alignItems: "center",
  padding: "0.2rem 0.5rem",
  borderRadius: "999px",
  background: "#edf4df",
  color: "#536329",
  fontSize: "0.7rem",
  fontWeight: 700,
};

const primaryButtonStyle = {
  border: 0,
  borderRadius: "8px",
  padding: "0.65rem 0.9rem",
  background: "#0f172a",
  color: "#ffffff",
  cursor: "pointer",
};

const secondaryButtonStyle = {
  border: "1px solid #cbd5e1",
  borderRadius: "8px",
  padding: "0.65rem 0.9rem",
  background: "#ffffff",
  color: "#334155",
  cursor: "pointer",
};
