import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { getApiUrl } from "@/lib/api";
type Point = { id: number; frame: number; flux: number | null };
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
  const values = data?.filter((p) => p.flux !== null) ?? [];
  const flux = values.map((p) => Number(p.flux));
  const low = Math.min(...flux),
    high = Math.max(...flux);
  const scores = metadata?.synthetic_model_scores as
    Record<string, number> | undefined;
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
        <section>
          <h3 className="mb-3">Experimental classifier</h3>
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
        </section>
      )}
    </div>
  );
}
