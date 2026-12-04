"use client";

// Preenche a galeria de fotos dos imóveis já coletados (para gerar vídeo).
// Chama /api/admin/backfill-photos em lotes até terminar. Protegido pela senha.

import { useEffect, useState } from "react";
import Nav from "@/components/Nav";

export default function Fotos() {
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [processed, setProcessed] = useState(0);
  const [filled, setFilled] = useState(0);
  const [msg, setMsg] = useState("");

  useEffect(() => { setToken(localStorage.getItem("admin_token") ?? ""); }, []);
  function saveToken(v: string) { setToken(v); localStorage.setItem("admin_token", v); }

  async function run() {
    setBusy(true); setDone(false); setProcessed(0); setFilled(0); setMsg("");
    let offset = 0;
    try {
      // percorre a base em lotes até o fim
      // (cada lote processa até 25 imóveis sem foto de galeria ainda)
      // eslint-disable-next-line no-constant-condition
      while (true) {
        const res = await fetch("/api/admin/backfill-photos", {
          method: "POST",
          headers: { "content-type": "application/json", "x-admin-token": token },
          body: JSON.stringify({ offset, batch: 25 }),
        });
        const j = await res.json();
        if (!res.ok) { setMsg("Erro: " + (j.error ?? `HTTP ${res.status}`)); break; }
        setProcessed((p) => p + (j.processed ?? 0));
        setFilled((f) => f + (j.filled ?? 0));
        if (j.done) { setDone(true); break; }
        offset = j.next;
      }
    } catch (e) {
      setMsg("Erro: " + (e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Nav />
      <main style={{ maxWidth: 640, margin: "0 auto", padding: "40px 24px 96px" }}>
        <span className="chip">Painel</span>
        <h1 style={{ fontSize: 30, margin: "12px 0 4px" }}>Fotos para vídeo</h1>
        <p style={{ color: "var(--muted)", marginTop: 0, fontSize: 15 }}>
          Coleta a galeria completa de fotos de cada imóvel (6–15 imagens) a partir
          do anúncio. É o que alimenta o gerador de vídeo. Imóveis novos já vêm com
          as fotos; aqui você preenche os que já estavam na base.
        </p>

        <div className="card" style={{ padding: 16, marginTop: 16, display: "grid", gap: 12 }}>
          <div>
            <label style={{ fontSize: 12, color: "var(--muted)", display: "block", marginBottom: 5 }}>Senha do painel (ADMIN_TOKEN)</label>
            <input type="password" value={token} onChange={(e) => saveToken(e.target.value)} placeholder="a mesma do servidor"
              style={{ width: "100%", padding: "9px 11px", borderRadius: "var(--radius-sm)", border: "1px solid var(--border)", background: "var(--paper)", color: "var(--ink)", fontSize: 14 }} />
          </div>
          <button className="btn" disabled={busy || !token} onClick={run}>
            {busy ? "Preenchendo…" : "Preencher fotos dos imóveis"}
          </button>
        </div>

        {(busy || processed > 0) && (
          <div className="card" style={{ padding: 16, marginTop: 16 }}>
            <div style={{ display: "flex", gap: 24 }}>
              <div><div style={{ fontSize: 24, fontWeight: 800 }}>{processed}</div><div style={{ fontSize: 12, color: "var(--muted)" }}>imóveis verificados</div></div>
              <div><div style={{ fontSize: 24, fontWeight: 800, color: "var(--accent)" }}>{filled}</div><div style={{ fontSize: 12, color: "var(--muted)" }}>com fotos preenchidas</div></div>
            </div>
            {done && <p style={{ fontSize: 13, color: "var(--ok)", marginTop: 10 }}>Concluído.</p>}
          </div>
        )}

        {msg && <p style={{ marginTop: 12, fontSize: 14, color: "var(--danger)" }}>{msg}</p>}
      </main>
    </>
  );
}
