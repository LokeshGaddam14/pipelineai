import { useEffect, useRef, useState } from "react";
import { api } from "../api";

interface Props {
  onJobStarted?: () => void;
}

const CSV_PLACEHOLDER = `name,title,company,email,website,linkedin
Sam Lee,Founder,Acme,,acme.com,
,,Beta Labs,,betalabs.ai,`;

export default function RunPipeline({ onJobStarted }: Props) {
  const [source, setSource] = useState("csv");
  const [keywords, setKeywords] = useState("AI, agents, automation");
  const [csvText, setCsvText] = useState("");
  const [maxLeads, setMaxLeads] = useState(3);
  const [status, setStatus] = useState<any>(null);
  const [error, setError] = useState("");
  const [running, setRunning] = useState(false);
  const timer = useRef<any>(null);

  useEffect(() => () => clearInterval(timer.current), []);

  const start = async () => {
    setRunning(true);
    setStatus(null);
    setError("");
    try {
      const res = await api.post("/pipeline/run", {
        source,
        industry: "Pre-seed founders",
        max_leads: maxLeads,
        csv_text: csvText,
        keywords: keywords.split(",").map(k => k.trim()).filter(Boolean),
      });
      const id = res.data.job_id;
      timer.current = setInterval(async () => {
        try {
          const s = await api.get(`/pipeline/status/${id}`);
          setStatus(s.data);
          if (s.data.status === "completed" || s.data.status === "failed") {
            clearInterval(timer.current);
            setRunning(false);
          }
        } catch {
          clearInterval(timer.current);
          setRunning(false);
          setError("Lost contact with the server. Check the Leads tab; finished leads are saved.");
        }
      }, 4000);
    } catch (e: any) {
      setRunning(false);
      setError(e.response?.data?.detail || "Could not start the run.");
    }
  };

  const steps = [
    ["Discovery", "Gets companies from your CSV, Hacker News hiring posts, or Apollo. Skips companies you already have."],
    ["Hunter", "Finds the founder's name and email when you only have the company."],
    ["Researcher", "Reads their site and pulls only facts that are literally there, with quotes."],
    ["Founder Analyst", "Works out what the founder is probably worried about, and one thing an agent could do for them."],
    ["Writer", "Writes a short email using only those facts and your sender profile."],
    ["Auditor", "Checks every claim. Fails the draft if anything is unsupported. One rewrite, then it goes to you."],
  ];

  return (
    <div>
      <div className="page-header">
        <h1 className="page-title">Run the crew</h1>
        <p className="page-desc">Nothing is sent from here. Every draft lands in Leads for you to review, edit, approve.</p>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "1.1fr 1fr", gap: 24, alignItems: "start" }}>
        <div className="v-card" style={{ padding: 24 }}>
          <div className="v-input-group">
            <label className="v-label">Where do the companies come from?</label>
            <select value={source} onChange={e => setSource(e.target.value)} className="v-select">
              <option value="csv">My own list (paste CSV). Most reliable.</option>
              <option value="funding_news">Recently funded pre-seed startups (needs Hunter)</option>
              <option value="hn_hiring">Hacker News "Who is hiring" (free)</option>
              <option value="apollo">Apollo via Apify (founders, 1-20 people)</option>
            </select>
          </div>

          {source === "csv" ? (
            <div className="v-input-group">
              <label className="v-label">Paste CSV</label>
              <textarea
                className="v-input"
                style={{ height: 130, fontFamily: "monospace", fontSize: 12 }}
                value={csvText}
                onChange={e => setCsvText(e.target.value)}
                placeholder={CSV_PLACEHOLDER}
              />
              <span className="v-label-hint">Needs company and website. Name and email are optional; Hunter fills them if it can.</span>
            </div>
          ) : (
            <div className="v-input-group">
              <label className="v-label">Keywords</label>
              <input className="v-input" value={keywords} onChange={e => setKeywords(e.target.value)} />
              <span className="v-label-hint">Comma separated, e.g. AI, agents, automation</span>
            </div>
          )}

          <div className="v-input-group" style={{ marginBottom: 20 }}>
            <div style={{ display: "flex", justifyContent: "space-between" }}>
              <label className="v-label">How many leads this run</label>
              <span style={{ fontSize: 13, fontWeight: 600 }}>{maxLeads}</span>
            </div>
            <input type="range" min={1} max={10} value={maxLeads} onChange={e => setMaxLeads(Number(e.target.value))}
              style={{ width: "100%", accentColor: "#000" }} />
          </div>

          <button onClick={start} disabled={running} className="v-btn v-btn--primary" style={{ width: "100%", padding: "12px 18px" }}>
            {running ? "Crew is working..." : "Start run"}
          </button>
          {error && <div style={{ color: "#dc2626", fontSize: 13, marginTop: 10 }}>{error}</div>}
        </div>

        <div className="v-card" style={{ padding: 24 }}>
          <div style={{ fontSize: 15, fontWeight: 600, marginBottom: 14 }}>What happens to each lead</div>
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {steps.map(([t, d], i) => (
              <div className="pipeline-step" key={i}>
                <div className="pipeline-step-dot" style={{ background: running ? "#3b82f6" : "#000" }} />
                <div>
                  <div style={{ fontSize: 13, fontWeight: 600 }}>{i + 1}. {t}</div>
                  <div style={{ fontSize: 12, color: "var(--text-muted)" }}>{d}</div>
                </div>
              </div>
            ))}
          </div>

          {status && (
            <div style={{ marginTop: 18, paddingTop: 14, borderTop: "1px solid var(--border)", fontSize: 13 }}>
              <div style={{ marginBottom: 6 }}>
                Status: <strong>{status.status}</strong>
                {status.error && <span style={{ color: "#dc2626" }}> ({status.error})</span>}
              </div>
              <div>Leads: <strong>{status.total}</strong> · Drafted or in review: <strong>{status.successful}</strong> · Failed: <strong>{status.failed}</strong></div>
              {status.status === "completed" && onJobStarted && (
                <button className="v-btn v-btn--secondary v-btn--sm" style={{ marginTop: 10 }} onClick={onJobStarted}>
                  Review drafts
                </button>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
