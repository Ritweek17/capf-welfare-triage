import { useEffect, useState } from "react";
import AlertCard from "../components/shared/AlertCard";
import { fetchAlertNotes, fetchAlerts, logIntervention } from "../api/client";
import type {
  AlertItem,
  AlertNote,
  DataLimitation,
  InterventionStatus,
} from "../types/auth";
import {
  formatLimitationReason,
  formatStatusLabel,
  formatTimestamp,
} from "../config/welfareLabels";

export default function WelfareOfficerView() {
  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  const [limitations, setLimitations] = useState<DataLimitation[]>([]);
  const [dataAsOf, setDataAsOf] = useState("");
  const [selectedAlert, setSelectedAlert] = useState<AlertItem | null>(null);
  const [notesAlert, setNotesAlert] = useState<AlertItem | null>(null);
  const [notes, setNotes] = useState<AlertNote[]>([]);
  const [notesLoading, setNotesLoading] = useState(false);
  const [notesMessage, setNotesMessage] = useState("");
  const [note, setNote] = useState("");
  const [followUpDate, setFollowUpDate] = useState("");
  const [interventionStatus, setInterventionStatus] = useState<InterventionStatus>("reviewed");
  const [loading, setLoading] = useState(true);
  const [message, setMessage] = useState("");

  useEffect(() => {
    fetchAlerts()
      .then((response) => {
        setAlerts(response.alerts);
        setLimitations(response.data_limitations);
        setDataAsOf(response.data_as_of);
      })
      .catch((reason: Error) => setMessage(reason.message))
      .finally(() => setLoading(false));
  }, []);

  async function handleLog() {
    if (!selectedAlert) return;
    try {
      const actionTaken =
        interventionStatus === "reviewed"
          ? "reviewed_alert_pattern"
          : interventionStatus === "follow_up_scheduled"
            ? "scheduled_voluntary_follow_up"
            : "closed_after_support";
      await logIntervention(
        selectedAlert.alert_id,
        actionTaken,
        note,
        interventionStatus,
        followUpDate,
      );
      const loggedAlertId = selectedAlert.alert_id;
      const loggedAt = new Date().toISOString();
      setAlerts((current) => {
        if (interventionStatus === "closed") {
          return current.filter((alert) => alert.alert_id !== loggedAlertId);
        }
        return current.map((alert) =>
          alert.alert_id === loggedAlertId
            ? {
                ...alert,
                status: interventionStatus,
                follow_up_date:
                  interventionStatus === "follow_up_scheduled"
                    ? followUpDate || null
                    : null,
                status_updated_at: loggedAt,
              }
            : alert,
        );
      });
      setSelectedAlert(null);
      setNote("");
      setFollowUpDate("");
      setInterventionStatus("reviewed");
      setMessage(
        interventionStatus === "closed"
          ? "Alert closed. History and accountability records are retained."
          : "Outcome logged. Follow-up remains human-led and confidential.",
      );
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : "Unable to log the outcome.");
    }
  }

  async function handleViewNotes(alert: AlertItem) {
    setNotesAlert(alert);
    setNotes([]);
    setNotesMessage("");
    setNotesLoading(true);
    try {
      const response = await fetchAlertNotes(alert.alert_id);
      setNotes(response.notes);
      if (response.notes.length === 0) {
        setNotesMessage("No optional check-in notes were recorded for this person.");
      }
    } catch (reason) {
      setNotesMessage(
        reason instanceof Error ? reason.message : "Unable to open check-in notes.",
      );
    } finally {
      setNotesLoading(false);
    }
  }

  function closeNotes() {
    setNotesAlert(null);
    setNotes([]);
    setNotesMessage("");
  }

  return (
    <main className="role-page welfare-page" style={pageStyle}>
      <div style={eyebrowStyle}>WELFARE OFFICER · CONFIDENTIAL QUEUE</div>
      <h2 style={headingStyle}>Who may welcome a voluntary check-in, and why?</h2>
      <p style={subheadingStyle}>
        These are explainable changes from a person’s own historical pattern and
        are framed as a pattern worth a voluntary check-in — not a diagnosis,
        discipline, or fitness-for-duty judgment.
      </p>
      {dataAsOf ? (
        <p style={metaStyle}>Synthetic data snapshot as of {dataAsOf}</p>
      ) : null}
      {message && <div style={noticeStyle}>{message}</div>}
      {limitations.length > 0 ? (
        <section className="role-panel" style={limitationStyle} aria-label="Data limitations">
          <strong>Data limitation notice as of {dataAsOf}</strong>
          <p style={{ margin: "0.4rem 0 0.75rem", color: "#536329", lineHeight: 1.5 }}>
            Some source data is stale or unavailable, so no new support signal
            was generated for those people. Their last-known state and timestamp
            are preserved below. This is a data-freshness limitation only, not a
            judgment about any person.
          </p>
          <ul style={{ margin: 0, paddingLeft: "1.1rem", color: "#536329", lineHeight: 1.7 }}>
            {limitations.map((limitation) => (
              <li key={limitation.person_id}>
                <strong>{limitation.person_id}</strong> —{" "}
                {formatLimitationReason(limitation.reason)}
                {limitation.latest_source_date
                  ? ` · latest source ${limitation.latest_source_date}`
                  : ""}
                {limitation.last_known_at
                  ? ` · last known ${formatStatusLabel(limitation.last_known_status ?? "recorded")} at ${formatTimestamp(limitation.last_known_at)}`
                  : " · no prior stored state"}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {loading ? <p style={subheadingStyle}>Refreshing authorized support signals…</p> : null}
      {!loading && alerts.length === 0 ? <div className="role-empty" style={emptyStyle}>No open welfare-support signals for this unit.</div> : null}
      <div style={{ display: "grid", gap: "1rem", marginTop: "1.5rem" }}>
        {alerts.map((alert) => (
          <AlertCard
            key={alert.alert_id}
            alert={alert}
            onLog={setSelectedAlert}
            onViewNotes={handleViewNotes}
          />
        ))}
      </div>
      {selectedAlert && (
        <div className="role-modal" style={modalBackdropStyle}>
          <section className="role-modal-card" style={modalStyle}>
            <div style={eyebrowStyle}>LOG HUMAN OUTCOME</div>
            <h3 style={{ color: "#0f172a" }}>Support follow-up for {selectedAlert.person_id}</h3>
            <p style={subheadingStyle}>Record only what is appropriate for a confidential welfare follow-up.</p>
            <textarea value={note} onChange={(event) => setNote(event.target.value)} placeholder="Optional outcome notes" style={textareaStyle} rows={4} />
            <label style={fieldLabelStyle}>
              Follow-up status
              <select value={interventionStatus} onChange={(event) => setInterventionStatus(event.target.value as InterventionStatus)} style={inputStyle}>
                <option value="reviewed">Reviewed</option>
                <option value="follow_up_scheduled">Follow-up scheduled</option>
                <option value="closed">Closed</option>
              </select>
            </label>
            {interventionStatus === "follow_up_scheduled" && (
              <label style={fieldLabelStyle}>
                Follow-up date
                <input type="date" value={followUpDate} onChange={(event) => setFollowUpDate(event.target.value)} style={inputStyle} />
              </label>
            )}
            <div style={{ display: "flex", gap: "0.75rem", justifyContent: "flex-end", marginTop: "1rem" }}>
              <button type="button" onClick={() => setSelectedAlert(null)} style={secondaryButtonStyle}>Cancel</button>
              <button type="button" onClick={handleLog} style={primaryButtonStyle}>Save outcome</button>
            </div>
          </section>
        </div>
      )}
      {notesAlert && (
        <div className="role-modal" style={modalBackdropStyle}>
          <section className="role-modal-card" style={modalStyle} aria-label="Audited check-in notes">
            <div style={eyebrowStyle}>AUDITED NOTE DETAIL</div>
            <h3 style={{ color: "#0f172a" }}>Optional check-in notes for {notesAlert.person_id}</h3>
            <p style={subheadingStyle}>
              This explicit access has been recorded for accountability. Notes are
              never used as automated scoring factors.
            </p>
            {notesLoading ? <p style={subheadingStyle}>Loading notes…</p> : null}
            {notesMessage ? <div style={noticeStyle}>{notesMessage}</div> : null}
            {!notesLoading && notes.length > 0 ? (
              <div style={{ display: "grid", gap: "0.75rem", marginTop: "1rem" }}>
                {notes.map((item) => (
                  <article key={item.checkin_id} style={{ border: "1px solid #dbe4d2", borderRadius: "10px", padding: "0.85rem", background: "#f8faf5" }}>
                    <div style={{ color: "#64748b", fontSize: "0.78rem" }}>
                      {formatTimestamp(item.timestamp)} · {item.checkin_id}
                    </div>
                    <p style={{ margin: "0.4rem 0 0", color: "#0f172a", whiteSpace: "pre-wrap" }}>{item.note}</p>
                  </article>
                ))}
              </div>
            ) : null}
            <div style={{ display: "flex", justifyContent: "flex-end", marginTop: "1rem" }}>
              <button type="button" onClick={closeNotes} style={secondaryButtonStyle}>Close</button>
            </div>
          </section>
        </div>
      )}
    </main>
  );
}

const pageStyle = { maxWidth: 1100, margin: "0 auto", padding: "2rem" };
const headingStyle = { margin: "0.4rem 0", color: "#0f172a", fontSize: "2rem" };
const subheadingStyle = { color: "#64748b", lineHeight: 1.6 };
const metaStyle = { color: "#64748b", fontSize: "0.82rem" };
const eyebrowStyle = { color: "#6b8f1a", fontSize: "0.75rem", fontWeight: 800, letterSpacing: "0.08em" };
const noticeStyle = { marginTop: "1rem", padding: "0.8rem 1rem", borderRadius: "10px", background: "#f5f9ee", color: "#536329" };
const limitationStyle = { marginTop: "1rem", padding: "1rem", borderRadius: "14px", background: "#fff8e8", border: "1px solid #eadcae", color: "#6b531a" };
const emptyStyle = { marginTop: "1.5rem", padding: "1.5rem", borderRadius: "16px", background: "#ffffff", border: "1px solid #dbe4d2", color: "#64748b" };
const modalBackdropStyle = { position: "fixed" as const, inset: 0, background: "rgba(15, 23, 42, 0.35)", display: "grid", placeItems: "center", padding: "1rem" };
const modalStyle = { width: "min(520px, 100%)", maxHeight: "85vh", overflowY: "auto" as const, background: "#ffffff", borderRadius: "16px", padding: "1.5rem" };
const textareaStyle = { width: "100%", border: "1px solid #cbd5e1", borderRadius: "10px", padding: "0.75rem", resize: "vertical" as const, boxSizing: "border-box" as const };
const fieldLabelStyle = { display: "grid", gap: "0.35rem", marginTop: "0.9rem", color: "#334155", fontWeight: 700 };
const inputStyle = { width: "100%", border: "1px solid #cbd5e1", borderRadius: "10px", padding: "0.65rem", boxSizing: "border-box" as const, background: "#ffffff" };
const primaryButtonStyle = { border: 0, borderRadius: "8px", padding: "0.7rem 1rem", background: "#0f172a", color: "#ffffff", cursor: "pointer" };
const secondaryButtonStyle = { border: "1px solid #cbd5e1", borderRadius: "8px", padding: "0.7rem 1rem", background: "#ffffff", color: "#334155", cursor: "pointer" };
