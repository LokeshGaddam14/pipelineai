import { useEffect, useState } from "react";
import LeadsTable from "./components/LeadsTable";
import Analytics from "./components/Analytics";
import RunPipeline from "./components/RunPipeline";
import { api, clearKey, getKey, setKey } from "./api";
import "./App.css";

type Tab = "analytics" | "leads" | "run";

function Gate({ onDone }: { onDone: () => void }) {
  const [value, setValue] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    setBusy(true);
    setError("");
    setKey(value.trim());
    try {
      await api.get("/settings/status");
      onDone();
    } catch (e: any) {
      clearKey();
      setError(
        e.response?.status === 401
          ? "Wrong key."
          : e.response?.status === 503
          ? "The server has no APP_API_KEY set. Add it in Render's environment settings."
          : "Could not reach the server. On Render's free tier it sleeps and takes up to a minute to wake up. Wait and try again."
      );
    }
    setBusy(false);
  };

  return (
    <div className="app-root" style={{ display: "grid", placeItems: "center", minHeight: "100vh" }}>
      <div className="v-card" style={{ padding: 28, width: 360 }}>
        <div style={{ fontSize: 16, fontWeight: 700, marginBottom: 4 }}>PipelineAI</div>
        <div style={{ fontSize: 13, color: "var(--text-secondary)", marginBottom: 16 }}>
          Enter your dashboard key (the APP_API_KEY you set on the server).
        </div>
        <input
          type="password"
          className="v-input"
          value={value}
          onChange={e => setValue(e.target.value)}
          onKeyDown={e => e.key === "Enter" && value && submit()}
          placeholder="Dashboard key"
        />
        {error && <div style={{ fontSize: 12, color: "#dc2626", marginTop: 8 }}>{error}</div>}
        <button
          onClick={submit}
          disabled={!value || busy}
          className="v-btn v-btn--primary"
          style={{ width: "100%", marginTop: 14, padding: "10px 16px" }}
        >
          {busy ? "Checking..." : "Unlock"}
        </button>
      </div>
    </div>
  );
}

export default function App() {
  const [activeTab, setActiveTab] = useState<Tab>("leads");
  const [authed, setAuthed] = useState(!!getKey());

  useEffect(() => {
    const out = () => setAuthed(false);
    window.addEventListener("pipelineai-logout", out);
    return () => window.removeEventListener("pipelineai-logout", out);
  }, []);

  if (!authed) return <Gate onDone={() => setAuthed(true)} />;

  return (
    <div className="app-root">
      <header className="app-header">
        <div className="header-inner">
          <div className="brand">
            <div className="brand-icon-wrapper">▲</div>
            <div>
              <div className="brand-title">PipelineAI</div>
              <div className="brand-sub">Founder outreach crew</div>
            </div>
          </div>

          <nav className="tab-nav">
            {(["leads", "run", "analytics"] as Tab[]).map(t => (
              <button
                key={t}
                onClick={() => setActiveTab(t)}
                className={`tab-btn ${activeTab === t ? "tab-btn--active" : ""}`}
              >
                {t === "leads" ? "Leads" : t === "run" ? "Run Pipeline" : "Analytics"}
              </button>
            ))}
            <button className="tab-btn" onClick={() => { clearKey(); setAuthed(false); }}>
              Lock
            </button>
          </nav>
        </div>
      </header>

      <main className="app-main">
        <div className="content-wrapper">
          {activeTab === "leads" && <LeadsTable />}
          {activeTab === "run" && <RunPipeline onJobStarted={() => setActiveTab("leads")} />}
          {activeTab === "analytics" && <Analytics />}
        </div>
      </main>
    </div>
  );
}
