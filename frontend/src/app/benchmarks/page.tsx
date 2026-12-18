import { AppShell } from "@/components/layout/AppShell";
import report from "./results.json";
import Link from "next/link";

export default function Benchmarks() {
  const fusion = report.results.find((r) => r.method === "Fusion")!;
  const multiField = (report as { multi_field?: Array<Record<string, unknown>> }).multi_field ?? [];
  return (
    <AppShell>
      <main className="max-w-7xl mx-auto space-y-7">
        <p className="text-cyan-300 tracking-widest text-xs">
          EXPERIMENT 822 / INJECTION RECOVERY
        </p>
        <h1 className="text-4xl font-semibold">Detection benchmarks</h1>
        <p className="max-w-3xl">
          Four simulated moving sources on one fixed STScI DSS sky image.{" "}
          {report.frames} generated frames include 62 visible injections and 80
          transient pixel artifacts. This measures injection recovery on a
          single field alongside disjoint DSS sky regions.
        </p>
        <section className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          {Object.entries({
            "Fusion precision": fusion.precision,
            "Fusion recall": fusion.recall,
            "Fusion F1": fusion.f1,
            "Fusion FP / frame": fusion.fp_frame,
          }).map(([k, v]) => (
            <article key={k} className="glass-card p-5">
              <p className="text-sm">{k}</p>
              <strong className="block mt-2 text-3xl font-mono">
                {v.toFixed(3)}
              </strong>
            </article>
          ))}
        </section>
        <div className="glass-card overflow-x-auto p-5">
          <table className="w-full text-sm text-right whitespace-nowrap">
            <thead>
              <tr>
                {[
                  "Method",
                  "Precision",
                  "Recall",
                  "F1",
                  "Jaccard",
                  "FP/frame",
                  "Median error (″)",
                  "P50 ms",
                  "P95 ms",
                  "ID switches",
                ].map((h) => (
                  <th key={h} className="p-3">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {report.results.map((r) => (
                <tr
                  className="border-t border-white/10 last:text-cyan-300"
                  key={r.method}
                >
                  <th className="p-3 text-left">{r.method}</th>
                  {[
                    r.precision,
                    r.recall,
                    r.f1,
                    r.jaccard,
                    r.fp_frame,
                    r.median_arcsec,
                    r.p50_ms,
                    r.p95_ms,
                  ].map((n, i) => (
                    <td className="p-3 font-mono" key={i}>
                      {n?.toFixed(3) ?? "—"}
                    </td>
                  ))}
                  <td>{r.switches}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {multiField.length > 0 && (
          <section className="glass-card overflow-x-auto p-5 space-y-3">
            <h2 className="text-lg font-semibold">Disjoint DSS field generalization (Fusion)</h2>
            <table className="w-full text-sm text-right whitespace-nowrap">
              <thead>
                <tr>
                  {["Sky region", "Precision", "Recall", "F1", "FP/frame", "P50 ms", "ID switches"].map(
                    (h) => (
                      <th key={h} className="p-3">
                        {h}
                      </th>
                    ),
                  )}
                </tr>
              </thead>
              <tbody>
                {multiField.map((f) => (
                  <tr className="border-t border-white/10" key={String(f.field)}>
                    <th className="p-3 text-left">{String(f.field)}</th>
                    <td className="p-3 font-mono">{Number(f.precision).toFixed(3)}</td>
                    <td className="p-3 font-mono">{Number(f.recall).toFixed(3)}</td>
                    <td className="p-3 font-mono">{Number(f.f1).toFixed(3)}</td>
                    <td className="p-3 font-mono">{Number(f.fp_frame).toFixed(3)}</td>
                    <td className="p-3 font-mono">{Number(f.p50_ms).toFixed(2)}</td>
                    <td className="p-3 font-mono">{String(f.switches)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        )}
        <p>
          Targets · Precision ≥ 0.95 · Recall ≥ 0.90 · F1 ≥ 0.92 · Fewer than
          one false positive per frame.
        </p>
        <p>
          One-to-one matches within {report.match_px} pixels. Latencies include
          tracking. Peak process memory across all methods was{" "}
          {report.peak_mib.toFixed(1)} MiB.
        </p>
        <details>
          <summary>Hardware, data hashes and raw counts</summary>
          <pre className="overflow-auto py-4">
            {JSON.stringify(report, null, 2)}
          </pre>
        </details>
        <Link className="text-cyan-300" href="/detection">
          Run a separate synthetic demonstration →
        </Link>
      </main>
    </AppShell>
  );
}
