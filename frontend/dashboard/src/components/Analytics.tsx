import { useEffect, useState } from "react";
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer } from "recharts";
import { api } from "../api";

const ORDER = ["needs_contact", "needs_email", "needs_review", "drafted", "approved", "sent", "replied", "skipped", "error"];

export default function Analytics() {
  const [s, setS] = useState<any>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api.get("/analytics/summary").then(r => setS(r.data)).finally(() => setLoading(false));
  }, []);

  if (loading) return <div style={{ color: "var(--text-muted)", padding: "40px 0" }}>Loading...</div>;
  if (!s || s.total_leads === 0) {
    return (
      <div className="v-card" style={{ padding: "60px 20px", textAlign: "center" }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, marginBottom: 6 }}>No data yet</h2>
        <p style={{ fontSize: 13, color: "var(--text-secondary)" }}>Run the pipeline once and your funnel shows up here.</p>
      </div>
    );
  }

  const data = ORDER.filter(k => s.by_status[k]).map(k => ({ stage: k.replace("_", " "), count: s.by_status[k] }));
  const stat = (label: string, value: any) => (
    <div className="v-card" style={{ padding: 18 }}>
      <div style={{ fontSize: 12, color: "var(--text-muted)", textTransform: "uppercase" }}>{label}</div>
      <div style={{ fontSize: 28, fontWeight: 700 }}>{value}</div>
    </div>
  );

  return (
    <div>
      <div className="page-header">
        <h1 className="page-title">Outreach funnel</h1>
        <p className="page-desc">Where your leads are right now. Reply rate only counts leads you marked replied.</p>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 16, marginBottom: 20 }}>
        {stat("Total leads", s.total_leads)}
        {stat("To review", s.ready_to_review)}
        {stat("Sent", s.sent)}
        {stat("Reply rate", `${s.reply_rate}%`)}
      </div>
      {s.llm_usage && s.llm_usage.leads_measured > 0 && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 16, marginBottom: 20 }}>
          {stat("Tokens in", s.llm_usage.input_tokens.toLocaleString())}
          {stat("Tokens out", s.llm_usage.output_tokens.toLocaleString())}
          {stat("Model calls / lead", s.llm_usage.avg_calls_per_lead)}
          {stat("Avg time / lead", `${(s.llm_usage.avg_latency_ms_per_lead / 1000).toFixed(1)}s`)}
        </div>
      )}
      <div className="v-card" style={{ padding: 20, height: 300 }}>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data}>
            <XAxis dataKey="stage" fontSize={12} />
            <YAxis allowDecimals={false} fontSize={12} />
            <Tooltip />
            <Bar dataKey="count" fill="#000000" radius={[4, 4, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
