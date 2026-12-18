"use client";
import { useParams } from "next/navigation";
import { AppShell } from "@/components/layout/AppShell";
import { WebGLFitsViewer } from "@/components/visualization/WebGLFitsViewer";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { TrackEvidence } from "@/components/visualization/TrackEvidence";
import Link from "next/link";
export default function Inspector() {
  const id = Number(useParams().candidateId);
  const cache = useQueryClient();
  const candidate = useQuery({
    queryKey: ["candidate", id],
    queryFn: () => api.candidates.get(id),
  });
  const c = candidate.data;
  const frames = useQuery({
    queryKey: ["frames", c?.dataset_id],
    enabled: !!c,
    queryFn: () => api.datasets.frames(c!.dataset_id),
  });
  const frame = frames.data?.find((f) => f.id === c?.frame_id);
  const verify = useMutation({
    mutationFn: () => api.candidates.verify(id),
    onSuccess: (updated) => cache.setQueryData(["candidate", id], updated),
  });
  const save = useMutation({
    mutationFn: (form: FormData) =>
      api.candidates.review(id, {
        classification: String(form.get("classification")),
        notes: String(form.get("notes")),
        object_type: String(form.get("object_type")),
      }),
    onSuccess: (updated) => {
      cache.setQueryData(["candidate", id], updated);
      cache.invalidateQueries({ queryKey: ["candidates"] });
    },
  });
  return (
    <AppShell>
      <main className="max-w-6xl mx-auto space-y-5">
        <Link href="/candidates">Back to candidate review</Link>
        {!c ? (
          candidate.isError ? (
            "Observation unavailable"
          ) : (
            "Loading..."
          )
        ) : (
          <>
            <h1 className="text-3xl font-bold">
              AX-{id} / {c.classification}
            </h1>
            <div className="grid lg:grid-cols-3 gap-5">
              <div className="lg:col-span-2 glass-card h-[520px]">
                {frame ? (
                  <WebGLFitsViewer
                    x={c.x_centroid}
                    y={c.y_centroid}
                    imageUrl={api.datasets.framePreviewUrl(
                      c.dataset_id,
                      frame.frame_index,
                    )}
                    className="h-full w-full"
                  />
                ) : frames.isLoading ? (
                  "Loading frame..."
                ) : (
                  "Frame unavailable"
                )}
              </div>
              <dl className="glass-card p-5">
                {Object.entries({
                  Frame: frame?.frame_index,
                  UTC: frame?.date_obs,
                  "X (px)": c.x_centroid,
                  "Y (px)": c.y_centroid,
                  "RA (deg)": c.ra,
                  "Dec (deg)": c.dec,
                  SNR: c.snr,
                  Flux: c.flux,
                  "Instrumental mag": c.magnitude,
                  "FWHM (px)": c.fwhm,
                  "Motion (px/frame)": c.motion_speed,
                  Observations: c.detection_count,
                  Persistence: c.persistence_score,
                  "Heuristic score": c.confidence_score,
                  Method: c.detection_method,
                }).map(([k, v]) => (
                  <div
                    key={k}
                    className="flex justify-between gap-2 py-1 text-sm"
                  >
                    <dt>{k}</dt>
                    <dd className="font-mono">
                      {typeof v === "number"
                        ? Number(v.toFixed(k.includes("deg") ? 6 : 4))
                        : (v ?? "n/a")}
                    </dd>
                  </div>
                ))}
              </dl>
            </div>
            <section className="glass-card p-5 space-y-3">
              <h2>Detection evidence</h2>
              <p>
                Classifier scores use simulated training data. They are
                experimental and do not confirm identity.
              </p>
              <TrackEvidence id={id} metadata={c.metadata_json} />
              <details>
                <summary>Measurement metadata</summary>
                <pre className="overflow-auto text-xs">
                  {JSON.stringify(c.metadata_json, null, 2)}
                </pre>
              </details>
              {c.ra != null && c.dec != null && frame?.date_obs ? (
                <button
                  className="text-cyan-300"
                  disabled={verify.isPending}
                  onClick={() => verify.mutate()}
                >
                  Send position and observation time to SkyBoT for matching
                </button>
              ) : (
                <p>
                  Matching requires sky coordinates and an observation time.
                </p>
              )}
              {verify.isError && <p>Verification failed</p>}
            </section>
            <form
              key={id}
              className="glass-card p-5 grid gap-4"
              onSubmit={(e) => {
                e.preventDefault();
                save.mutate(new FormData(e.currentTarget));
              }}
            >
              <select
                aria-label="Review"
                name="classification"
                defaultValue={c.classification}
              >
                {["unreviewed", "confirmed", "rejected", "flagged"].map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
              <input
                name="object_type"
                aria-label="Object type"
                defaultValue={c.object_type ?? ""}
                placeholder="Object type"
              />
              <textarea
                name="notes"
                aria-label="Notes"
                defaultValue={c.notes ?? ""}
              />
              <button disabled={save.isPending} className="text-cyan-300">
                Save review
              </button>
              <output>
                {save.isError
                  ? "Save failed"
                  : save.isSuccess
                    ? "Review saved"
                    : ""}
              </output>
            </form>
          </>
        )}
      </main>
    </AppShell>
  );
}
