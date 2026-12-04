"use client";

// Vídeos (uso interno): escolhe um imóvel com fotos, gera o ROTEIRO por IA e
// cria o job (status 'queued'). O render é feito pelo worker no seu PC.
// Protegido pela senha do painel.

import { useEffect, useState, useCallback } from "react";
import Nav from "@/components/Nav";

interface Cand { id: string; title: string | null; type: string | null; neighborhood: string | null; price: number | null; photo_count: number }
interface Shot { photo_index: number; label_kicker: string; label_text: string; trecho: string }
interface Script { hook: string; narration: string; shots: Shot[]; price_card: string; cta: string }
interface Job {
  id: string; status: string; script: Script | null; output_url: string | null;
  duration_s: number | null; error: string | null; created_at: string;
  listing: { title?: string | null; type?: string | null; neighborhood?: string | null } | null;
}

const fmtPrice = (v: number | null) => (v ? "R$ " + Number(v).toLocaleString("pt-BR") : "—");
const STATUS: Record<string, string> = {
  queued: "Na fila", scripting: "Roteirizando", rendering: "Renderizando", done: "Pronto", failed: "Falhou",
};

export default function Videos() {
  const [token, setToken] = useState("");
  const [cands, setCands] = useState<Cand[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [msg, setMsg] = useState("");

  useEffect(() => { setToken(localStorage.getItem("admin_token") ?? ""); }, []);
  function saveToken(v: string) { setToken(v); localStorage.setItem("admin_token", v); }

  const load = useCallback(async (tok: string) => {
    if (!tok) return;
    const res = await fetch("/api/videos", { headers: { "x-admin-token": tok } });
    if (!res.ok) { setMsg("Não autorizado — confira a senha do painel."); return; }
    const j = await res.json();
    setCands(j.listings ?? []); setJobs(j.jobs ?? []); setMsg("");
  }, []);
  useEffect(() => { if (token) load(token); }, [token, load]);

  async function gerarRoteiro(id: string) {
    setBusy(id); setMsg("");
    try {
      const res = await fetch("/api/videos/script", {
        method: "POST", headers: { "content-type": "application/json", "x-admin-token": token },
        body: JSON.stringify({ listing_id: id }),
      });
      const j = await res.json();
      if (!res.ok) { setMsg("Erro: " + (j.error ?? `HTTP ${res.status}`)); return; }
      setMsg("Roteiro gerado e job na fila.");
      await load(token);
    } finally { setBusy(null); }
  }

  const input: React.CSSProperties = { width: "100%", padding: "9px 11px", borderRadius: "var(--radius-sm)", border: "1px solid var(--border)", background: "var(--paper)", color: "var(--ink)", fontSize: 14 };

  return (
    <>
      <Nav />
      <main style={{ maxWidth: 900, margin: "0 auto", padding: "40px 24px 96px" }}>
        <span className="chip">Painel</span>
        <h1 style={{ fontSize: 30, margin: "12px 0 4px" }}>Vídeos</h1>
        <p style={{ color: "var(--muted)", marginTop: 0, fontSize: 15 }}>
          Escolha um imóvel com fotos, gere o roteiro por IA e o job entra na fila.
          O vídeo é renderizado pelo worker no seu computador.
        </p>

        <div className="card" style={{ padding: 16, marginTop: 16 }}>
          <label style={{ fontSize: 12, color: "var(--muted)", display: "block", marginBottom: 5 }}>Senha do painel (ADMIN_TOKEN)</label>
          <input type="password" value={token} onChange={(e) => saveToken(e.target.value)} placeholder="a mesma do servidor" style={input} />
        </div>
        {msg && <p style={{ marginTop: 12, fontSize: 14, color: msg.startsWith("Erro") || msg.startsWith("Não") ? "var(--danger)" : "var(--ok)" }}>{msg}</p>}

        {/* jobs */}
        <section style={{ marginTop: 24 }}>
          <h2 style={{ fontSize: 16, margin: "0 0 10px" }}>Vídeos / roteiros {jobs.length > 0 && <span style={{ color: "var(--muted)", fontWeight: 400 }}>({jobs.length})</span>}</h2>
          {jobs.length === 0 ? (
            <div className="card" style={{ padding: 16, color: "var(--muted)", fontSize: 14 }}>Nenhum ainda. Gere um roteiro abaixo.</div>
          ) : (
            <div style={{ display: "grid", gap: 8 }}>
              {jobs.map((j) => (
                <div key={j.id} className="card" style={{ padding: 14 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                    <span className="chip">{STATUS[j.status] ?? j.status}</span>
                    <span style={{ flex: 1, fontSize: 14, fontWeight: 600 }}>
                      {j.listing?.type ?? "Imóvel"}{j.listing?.neighborhood ? ` · ${j.listing.neighborhood}` : ""}
                    </span>
                    {j.script && <button className="btn btn-ghost" style={{ padding: "5px 10px", fontSize: 12.5 }} onClick={() => setOpen(open === j.id ? null : j.id)}>{open === j.id ? "Fechar" : "Ver roteiro"}</button>}
                    {j.output_url && <a className="btn" style={{ padding: "5px 10px", fontSize: 12.5 }} href={j.output_url} target="_blank" rel="noreferrer">Vídeo</a>}
                  </div>
                  {j.error && <div style={{ fontSize: 12.5, color: "var(--danger)", marginTop: 6 }}>{j.error}</div>}
                  {open === j.id && j.script && (
                    <div style={{ marginTop: 10, borderTop: "1px solid var(--border)", paddingTop: 10, fontSize: 13 }}>
                      <div><strong>Gancho:</strong> {j.script.hook}</div>
                      <div style={{ marginTop: 6 }}><strong>Narração:</strong> {j.script.narration}</div>
                      <div style={{ marginTop: 6 }}><strong>Preço:</strong> {j.script.price_card} · <strong>CTA:</strong> {j.script.cta}</div>
                      <div style={{ marginTop: 6 }}><strong>{j.script.shots.length} cenas:</strong></div>
                      <ol style={{ margin: "4px 0 0", paddingLeft: 18, color: "var(--muted)" }}>
                        {j.script.shots.map((s, i) => <li key={i}>foto {s.photo_index} · <strong style={{ color: "var(--ink)" }}>{s.label_kicker}</strong> — {s.label_text}</li>)}
                      </ol>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>

        {/* candidatos */}
        <section style={{ marginTop: 28 }}>
          <h2 style={{ fontSize: 16, margin: "0 0 10px" }}>Imóveis com fotos {cands.length > 0 && <span style={{ color: "var(--muted)", fontWeight: 400 }}>({cands.length})</span>}</h2>
          {cands.length === 0 ? (
            <div className="card" style={{ padding: 16, color: "var(--muted)", fontSize: 14 }}>
              Nenhum imóvel com galeria ainda. Rode o backfill em <a href="/admin/fotos">Fotos para vídeo</a>.
            </div>
          ) : (
            <div style={{ display: "grid", gap: 8 }}>
              {cands.map((c) => (
                <div key={c.id} className="card" style={{ padding: "12px 14px", display: "flex", alignItems: "center", gap: 12 }}>
                  <div style={{ flex: 1 }}>
                    <div style={{ fontWeight: 600 }}>{c.type ?? "Imóvel"}{c.neighborhood ? ` · ${c.neighborhood}` : ""} — {fmtPrice(c.price)}</div>
                    <div style={{ fontSize: 12.5, color: "var(--muted)" }}>{c.photo_count} fotos</div>
                  </div>
                  <button className="btn" style={{ padding: "7px 12px", fontSize: 13 }} disabled={busy === c.id} onClick={() => gerarRoteiro(c.id)}>
                    {busy === c.id ? "Gerando…" : "Gerar roteiro"}
                  </button>
                </div>
              ))}
            </div>
          )}
        </section>
      </main>
    </>
  );
}
