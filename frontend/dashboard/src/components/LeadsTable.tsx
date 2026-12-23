import { useEffect, useState } from "react";
import { api } from "../api";

const STATUS_LABEL: Record<string, string> = {
  drafted: "Ready to review",
  needs_review: "Fact-check flagged",
  needs_email: "Needs email",
  needs_contact: "Needs founder",
  approved: "Approved",
  sent: "Sent",
  replied: "Replied",
  skipped: "Skipped",
  error: "Error",
};

const badgeClass = (s: string) =>
  ["approved", "sent", "replied"].includes(s) ? "v-badge--success"
  : ["error", "needs_review", "needs_email", "needs_contact"].includes(s) ? "v-badge--error"
  : "v-badge--email";

const daysSince = (stamp: string) =>
  stamp ? (Date.now() - new Date(stamp.replace(" ", "T") + "Z").getTime()) / 86400000 : 0;
const followupDue = (l: any) => l.status === "sent" && !l.followup_sent_at && daysSince(l.sent_at) >= 4;

export default function LeadsTable() {
  const [leads, setLeads] = useState<any[]>([]);
  const [selected, setSelected] = useState<any>(null);
  const [form, setForm] = useState({ name: "", email: "", email_subject: "", email_body: "", notes: "" });
  const [loading, setLoading] = useState(true);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const [msg, setMsg] = useState("");
  const [instruction, setInstruction] = useState("");
  const [fu, setFu] = useState("");
  const [settings, setSettings] = useState<any>(null);

  const load = () => {
    setLoading(true);
    api.get("/leads").then(r => setLeads(r.data)).finally(() => setLoading(false));
    api.get("/settings/status").then(r => setSettings(r.data)).catch(() => {});
  };
  useEffect(load, []);

  const open = (lead: any) => {
    if (selected?.id === lead.id) { setSelected(null); return; }
    setSelected(lead);
    setMsg("");
    setInstruction("");
    setFu(lead.followup_body || "");
    setForm({ name: lead.name, email: lead.email, email_subject: lead.email_subject, email_body: lead.email_body, notes: lead.notes });
  };

  const applyLead = (l: any) => {
    replace(l);
    setForm({ name: l.name, email: l.email, email_subject: l.email_subject, email_body: l.email_body, notes: l.notes });
    setFu(l.followup_body || "");
  };

  const redraft = () => run(async () => {
    const r = await api.post(`/leads/${selected.id}/redraft`, { instruction });
    applyLead(r.data);
    setInstruction("");
  }, "Rewritten from the saved research. Read it again before approving.");

  const draftFollowup = () => run(async () => {
    const r = await api.post(`/leads/${selected.id}/followup/draft`);
    applyLead(r.data);
  }, "Follow-up drafted. Edit it, then send.");

  const sendFollowup = () => run(async () => {
    await api.put(`/leads/${selected.id}`, { followup_body: fu });
    const r = await api.post(`/leads/${selected.id}/followup/send`);
    if (r.data.sent) {
      const all = (await api.get("/leads")).data;
      setLeads(all);
      const fresh = all.find((l: any) => l.id === selected.id);
      if (fresh) setSelected(fresh);
      return { message: "Follow-up sent." };
    }
    return r.data;
  });

  const replace = (updated: any) => {
    setLeads(ls => ls.map(l => (l.id === updated.id ? updated : l)));
    setSelected(updated);
  };

  const save = async (extra: any = {}) => {
    const r = await api.put(`/leads/${selected.id}`, { ...form, ...extra });
    replace(r.data);
    return r.data;
  };

  const run = async (fn: () => Promise<any>, okMsg?: string) => {
    setMsg("");
    try {
      const out = await fn();
      setMsg(okMsg || out?.message || "Done.");
    } catch (e: any) {
      setMsg(e.response?.data?.detail || "Something went wrong.");
    }
  };

  const send = () => run(async () => {
    await save();
    const r = await api.post(`/leads/${selected.id}/send`);
    if (r.data.sent) {
      const fresh = (await api.get("/leads")).data.find((l: any) => l.id === selected.id);
      setLeads(await api.get("/leads").then(x => x.data));
      if (fresh) setSelected(fresh);
      return { message: "Sent." };
    }
    return r.data;
  });

  const shown = leads.filter(l => {
    const q = query.toLowerCase();
    const textOk = !q || [l.name, l.company, l.email, l.title].some((v: string) => (v || "").toLowerCase().includes(q));
    return textOk && (filter === "all" || l.status === filter);
  });

  const notes = selected?.persona_notes || {};
  const facts = notes.facts || {};
  const read = notes.read || {};
  const audit = notes.audit || {};
  const editable = selected && selected.status !== "sent" && selected.status !== "replied";
  const label = { fontSize: 11, fontWeight: 600, textTransform: "uppercase" as const, color: "var(--text-muted)", letterSpacing: "0.04em" };

  return (
    <div>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-end", marginBottom: 20, flexWrap: "wrap", gap: 16 }}>
        <div>
          <h1 className="page-title">Leads</h1>
          <p className="page-desc">
            Review each draft, edit it, approve it, then send.
            {settings && (
              <> Sending is <strong>{settings.dry_run ? "in DRY RUN (nothing leaves)" : "LIVE"}</strong>
                {" "}· {settings.sent_last_24h}/{settings.daily_cap} sent in the last 24h.</>
            )}
          </p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <select className="v-select" value={filter} onChange={e => setFilter(e.target.value)} style={{ width: 170 }}>
            <option value="all">All statuses</option>
            {Object.entries(STATUS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <input className="v-input" style={{ width: 220 }} placeholder="Search..." value={query} onChange={e => setQuery(e.target.value)} />
          <button onClick={load} className="v-btn v-btn--secondary">Refresh</button>
        </div>
      </div>

      {loading && !leads.length ? (
        <div className="v-card" style={{ padding: "60px 20px", textAlign: "center", color: "var(--text-secondary)" }}>Loading...</div>
      ) : !leads.length ? (
        <div className="v-card" style={{ padding: "60px 20px", textAlign: "center" }}>
          <div style={{ fontSize: 16, fontWeight: 600, marginBottom: 6 }}>No leads yet</div>
          <p style={{ fontSize: 13, color: "var(--text-secondary)" }}>Go to Run Pipeline and paste a few startups.</p>
        </div>
      ) : (
        <div style={{ display: "grid", gridTemplateColumns: selected ? "1fr 1.2fr" : "1fr", gap: 24, alignItems: "start" }}>
          <div className="v-table-container">
            <div style={{ overflowX: "auto" }}>
              <table className="v-table">
                <thead>
                  <tr><th>Founder</th><th>Company</th><th>Email</th><th>Status</th></tr>
                </thead>
                <tbody>
                  {shown.map(l => (
                    <tr key={l.id} onClick={() => open(l)} style={{ cursor: "pointer", background: selected?.id === l.id ? "var(--bg-muted)" : "transparent" }}>
                      <td style={{ fontWeight: 600 }}>{l.name || <em style={{ color: "var(--text-muted)" }}>unknown</em>}</td>
                      <td>
                        <div style={{ fontWeight: 500 }}>{l.company}</div>
                        <div style={{ fontSize: 12, color: "var(--text-muted)" }}>{l.title}</div>
                      </td>
                      <td style={{ fontSize: 12 }}>{l.email || <em style={{ color: "var(--text-muted)" }}>none</em>}</td>
                      <td>
                        <span className={`v-badge ${badgeClass(l.status)}`}>{STATUS_LABEL[l.status] || l.status}</span>
                        {followupDue(l) && <span className="v-badge v-badge--email" style={{ marginLeft: 6 }}>Follow-up due</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {selected && (
            <div className="preview-drawer">
              <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 12 }}>
                <div>
                  <h2 style={{ fontSize: 18, fontWeight: 700 }}>{selected.company}</h2>
                  <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                    {selected.website && <a href={selected.website.startsWith("http") ? selected.website : `https://${selected.website}`} target="_blank" rel="noreferrer">{selected.website} ↗</a>}
                    {selected.linkedin && <> · <a href={selected.linkedin} target="_blank" rel="noreferrer">LinkedIn ↗</a></>}
                  </div>
                </div>
                <button className="v-btn v-btn--secondary v-btn--sm" onClick={() => setSelected(null)}>✕</button>
              </div>

              {selected.notes && (
                <div style={{ background: "#fef2f2", border: "1px solid #fecaca", borderRadius: 8, padding: "8px 12px", fontSize: 12, marginBottom: 12 }}>
                  {selected.notes}
                </div>
              )}

              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10, marginBottom: 12 }}>
                <div><div style={label}>Founder name</div>
                  <input className="v-input" disabled={!editable} value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} /></div>
                <div><div style={label}>Email</div>
                  <input className="v-input" disabled={!editable} value={form.email} onChange={e => setForm({ ...form, email: e.target.value })} /></div>
              </div>

              <div style={label}>Subject</div>
              <input className="v-input" style={{ marginBottom: 12 }} disabled={!editable} value={form.email_subject} onChange={e => setForm({ ...form, email_subject: e.target.value })} />

              <div style={label}>Email body ({(form.email_body || "").split(/\s+/).filter(Boolean).length} words)</div>
              <textarea className="v-input" style={{ height: 190, marginBottom: 12, lineHeight: 1.5 }} disabled={!editable}
                value={form.email_body} onChange={e => setForm({ ...form, email_body: e.target.value })} />

              {editable && (
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 8 }}>
                  <button className="v-btn v-btn--secondary" onClick={() => run(() => save(), "Saved.")}>Save edits</button>
                  <button className="v-btn v-btn--secondary" onClick={() => run(() => save({ status: "approved" }), "Approved.")}>Approve</button>
                  <button className="v-btn v-btn--primary" disabled={selected.status !== "approved"} onClick={send}
                    title={selected.status !== "approved" ? "Approve it first" : ""}>
                    {settings?.dry_run ? "Send (dry run)" : "Send now"}
                  </button>
                  <button className="v-btn v-btn--secondary" onClick={() => run(() => save({ status: "skipped" }), "Skipped.")}>Skip</button>
                </div>
              )}
              {editable && (
                <div style={{ display: "flex", gap: 8, marginTop: 6 }}>
                  <input className="v-input" placeholder='Redraft instruction, e.g. "shorter, mention their pricing page"'
                    value={instruction} onChange={e => setInstruction(e.target.value)} />
                  <button className="v-btn v-btn--secondary" style={{ whiteSpace: "nowrap" }} onClick={redraft}>Redraft</button>
                </div>
              )}

              {selected.status === "sent" && (
                <div style={{ marginTop: 6, paddingTop: 12, borderTop: "1px solid var(--border)" }}>
                  <div style={{ ...label, marginBottom: 6 }}>
                    Follow-up {selected.followup_sent_at ? "(sent)" : followupDue(selected) ? "(due now)" : "(not due yet, wait about 4 days)"}
                  </div>
                  {!selected.followup_sent_at && (
                    <>
                      <textarea className="v-input" style={{ height: 100, marginBottom: 8, lineHeight: 1.5 }}
                        placeholder="Click 'Draft follow-up' to have the Writer draft a short second email."
                        value={fu} onChange={e => setFu(e.target.value)} />
                      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                        <button className="v-btn v-btn--secondary" onClick={draftFollowup}>Draft follow-up</button>
                        <button className="v-btn v-btn--primary" disabled={!fu.trim()} onClick={sendFollowup}>
                          {settings?.dry_run ? "Send follow-up (dry run)" : "Send follow-up"}
                        </button>
                      </div>
                    </>
                  )}
                  <div style={{ marginTop: 10 }}>
                    <button className="v-btn v-btn--secondary" onClick={() => run(() => api.put(`/leads/${selected.id}`, { status: "replied" }).then(r => replace(r.data)), "Marked replied. No more follow-ups.")}>
                      Mark replied
                    </button>
                  </div>
                </div>
              )}
              {msg && <div style={{ fontSize: 12, marginTop: 6, color: "var(--text-secondary)" }}>{msg}</div>}

              <div style={{ marginTop: 18, paddingTop: 14, borderTop: "1px solid var(--border)", fontSize: 12.5, color: "var(--text-secondary)" }}>
                <div style={{ ...label, marginBottom: 4 }}>Researcher found</div>
                <div style={{ marginBottom: 8 }}>{facts.what_they_do || "—"}</div>
                {(facts.specific_details || []).map((d: any, i: number) => (
                  <div key={i} style={{ marginBottom: 2 }}>• {d.fact} <span style={{ color: "var(--text-muted)" }}>"{d.evidence}"</span></div>
                ))}

                <div style={{ ...label, margin: "12px 0 4px" }}>Founder analysis ({read.confidence || "?"} confidence, a hypothesis)</div>
                <div style={{ marginBottom: 6 }}>{read.founder_read || "—"}</div>
                {read.agentic_opportunity && <div><strong>Idea to pitch:</strong> {read.agentic_opportunity}</div>}

                <div style={{ ...label, margin: "12px 0 4px" }}>Fact-check</div>
                <div>
                  {audit.pass ? "Passed." : "Did not pass."}
                  {[...(audit.problems || []), ...(audit.tone_flags || [])].map((p: string, i: number) => <div key={i}>• {p}</div>)}
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
