import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { api, getApiUrl } from "@/lib/api";

type Point = { id: number; frame: number; flux: number | null };

type OrbitResponse = {
  status: string;
  solver?: string;
  time_span_hours?: number;
  observations_count?: number;
  rms_arcsec?: number;
  note?: string;
  estimated_elements?: {
    a: number | null;
    e: number | null;
    i: number | null;
    q?: number | null;
    period_years?: number | null;
  };
  uncertainties?: {
    sigma_a: number | null;
    sigma_e: number | null;
    sigma_i: number | null;
  };
  prediction_24h?: {
    time_utc: string;
    ra_deg: number;
    dec_deg: number;
  };
};

export function TrackEvidence({
  id,
  metadata,
}: {
  id: number;
  metadata?: Record<string, unknown>;
}) {
  const track = metadata?.track_id;
  const { data } = useQuery<Point[]>({
    queryKey: ["track", id],
    enabled: !!track,
    queryFn: async () => {
      const r = await fetch(getApiUrl() + "/candidates/" + id + "/track", {
        credentials: "include",
      });
      if (!r.ok) throw Error("Track unavailable");
      return r.json();
    },
  });
  const orbit = useQuery<OrbitResponse>({
    queryKey: ["orbit", id],
    queryFn: () => api.candidates.orbit(id) as Promise<OrbitResponse>,
  });
  const gradcam = useQuery({
    queryKey: ["gradcam", id],
    queryFn: () => api.ml.gradcam(id),
  });

  const values = data?.filter((p) => p.flux !== null) ?? [];
  const flux = values.map((p) => Number(p.flux));
  const low = Math.min(...flux),
    high = Math.max(...flux);
  const scores = metadata?.synthetic_model_scores as
    | Record<string, number>
    | undefined;
  const breakdown = metadata?.score_breakdown as
    | Record<string, number | null>
    | undefined;

  return (
    <div className="grid gap-5 md:grid-cols-2">
      {values.length > 1 && (
        <section>
          <h3>Track {String(track)} · Aperture flux</h3>
          <p className="text-sm">
            Range {low.toFixed(2)} to {high.toFixed(2)} · Linear fit RMS{" "}
            {Number(metadata?.linear_rms_px).toFixed(2)} px
          </p>
          <svg
            viewBox="0 0 420 116"
            className="w-full"
            aria-label="Flux by frame index"
          >
            {values.map((p) => {
              const x =
                  10 +
                  (400 * (p.frame - values[0].frame)) /
                    Math.max(
                      1,
                      values[values.length - 1].frame - values[0].frame,
                    ),
                y = 98 - (80 * (Number(p.flux) - low)) / (high - low || 1);
              return (
                <circle
                  key={p.id}
                  cx={x}
                  cy={y}
                  r={p.id === id ? 6 : 4}
                  fill={p.id === id ? "white" : "#2dd4bf"}
                >
                  <title>
                    Frame {p.frame} · {p.flux}
                  </title>
                </circle>
              );
            })}
          </svg>
          <div className="flex flex-wrap gap-3">
            Frames{" "}
            {data?.map((p) => (
              <Link
                className={p.id === id ? "underline" : "text-cyan-300"}
                href={"/inspector/" + p.id}
                key={p.id}
              >
                {p.frame}
              </Link>
            ))}
          </div>
        </section>
      )}
      {scores && (
        <section className="space-y-3">
          <h3>Experimental classifier</h3>
          {Object.entries(scores)
            .sort((a, b) => b[1] - a[1])
            .map(([name, value]) => (
              <div
                className="flex justify-between items-center text-sm gap-2"
                key={name}
              >
                <span className="w-24">{name.replace("_", " ")}</span>
                <progress className="flex-1 min-w-0" value={value} max={1} />
                <span>{(value * 100).toFixed(1)}%</span>
              </div>
            ))}
          {gradcam.data?.heatmap && (
            <div className="pt-2">
              <p className="text-xs text-slate-400 mb-1">
                {gradcam.data.method} ({gradcam.data.heatmap.length}×
                {gradcam.data.heatmap[0]?.length})
              </p>
              <div
                className="inline-grid gap-px bg-black p-1 rounded border border-white/10"
                style={{
                  gridTemplateColumns: `repeat(${gradcam.data.heatmap[0]?.length || 8}, 10px)`,
                }}
              >
                {gradcam.data.heatmap.flat().map((v, idx) => (
                  <span
                    key={idx}
                    style={{
                      width: 10,
                      height: 10,
                      backgroundColor: `rgba(45, 212, 191, ${Math.max(0.08, Number(v))})`,
                    }}
                  />
                ))}
              </div>
            </div>
          )}
        </section>
      )}
      {breakdown && (
        <section className="space-y-2">
          <h3>Explainable evidence breakdown</h3>
          {Object.entries(breakdown)
            .filter(([, v]) => typeof v === "number")
            .map(([k, v]) => (
              <div key={k} className="flex justify-between items-center text-xs gap-2">
                <span className="w-36 capitalize">{k.replaceAll("_", " ")}</span>
                <progress className="flex-1 min-w-0" value={Number(v)} max={1} />
                <span className="font-mono">{(Number(v) * 100).toFixed(0)}%</span>
              </div>
            ))}
        </section>
      )}
      {orbit.data && (
        <section className="space-y-2 text-sm">
          <h3>Preliminary orbit determination</h3>
          <p className="font-mono text-xs text-cyan-300">
            Status: {orbit.data.status}
            {orbit.data.rms_arcsec != null ? ` · RMS ${orbit.data.rms_arcsec}"` : ""}
          </p>
          {orbit.data.estimated_elements?.a != null ? (
            <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs font-mono">
              <dt>a (AU)</dt>
              <dd>
                {orbit.data.estimated_elements.a.toFixed(4)}
                {orbit.data.uncertainties?.sigma_a != null
                  ? ` ± ${orbit.data.uncertainties.sigma_a.toFixed(4)}`
                  : ""}
              </dd>
              <dt>e</dt>
              <dd>
                {orbit.data.estimated_elements.e?.toFixed(4)}
                {orbit.data.uncertainties?.sigma_e != null
                  ? ` ± ${orbit.data.uncertainties.sigma_e.toFixed(4)}`
                  : ""}
              </dd>
              <dt>i (deg)</dt>
              <dd>
                {orbit.data.estimated_elements.i?.toFixed(3)}
                {orbit.data.uncertainties?.sigma_i != null
                  ? ` ± ${orbit.data.uncertainties.sigma_i.toFixed(3)}`
                  : ""}
              </dd>
              {orbit.data.prediction_24h && (
                <>
                  <dt>+24h RA/Dec</dt>
                  <dd>
                    {orbit.data.prediction_24h.ra_deg.toFixed(4)}°,{" "}
                    {orbit.data.prediction_24h.dec_deg.toFixed(4)}°
                  </dd>
                </>
              )}
            </dl>
          ) : (
            <p className="text-xs text-slate-400">
              {orbit.data.note || "Orbit determination unavailable for this arc."}
            </p>
          )}
        </section>
      )}
    </div>
  );
}
