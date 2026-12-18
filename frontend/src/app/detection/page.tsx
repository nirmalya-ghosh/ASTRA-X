"use client";
import Link from "next/link";
import { useQuery, useMutation } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { AppShell } from "@/components/layout/AppShell";

export default function Detection() {
  const datasets = useQuery({
    queryKey: ["ready-datasets"],
    queryFn: () => api.datasets.list({ status: "ready" }),
  });
  const launch = useMutation({
    mutationFn: async (form: FormData | null) => {
      if (!form) return api.detection.demo();
      return api.detection.run({
        dataset_id: Number(form.get("dataset")),
        fwhm: Number(form.get("fwhm")),
        threshold_sigma: Number(form.get("sigma")),
        motion_threshold: Number(form.get("speed")),
        min_persistence: Number(form.get("persistence")),
        enable_motion_detection: form.has("motion"),
        enable_false_positive_filter: form.has("filter"),
      });
    },
  });
  const id = launch.data?.id;
  const task = useQuery({
    queryKey: ["detection-task", id],
    enabled: !!id,
    queryFn: () => api.tasks.get(id!),
    refetchInterval: (q) =>
      ["completed", "failed"].includes(q.state.data?.status ?? "")
        ? false
        : 1200,
  });
  const current = task.data;
  const busy =
    launch.isPending ||
    (!!id &&
      !task.isError &&
      !["completed", "failed"].includes(current?.status ?? ""));
  return (
    <AppShell>
      <main className="max-w-4xl mx-auto space-y-6">
        <h1 className="text-3xl font-semibold">Source detection</h1>
        <section className="glass-card p-6 space-y-4">
          <h2 className="text-xl">Follow a simulated moving source</h2>
          <p>
            Generate six registered FITS frames and run the detector. No upload
            required.
          </p>
          <button
            className="rounded-lg bg-cyan-300 px-5 py-3 text-black"
            disabled={busy}
            onClick={() => launch.mutate(null)}
          >
            Try sample observation
          </button>
          <Link className="text-cyan-300 ml-5" href="/benchmarks">
            View benchmarks →
          </Link>
        </section>
        {(launch.isError || task.isError || datasets.isError) && (
          <p role="alert">Request failed. Check the backend and dataset.</p>
        )}
        {current && (
          <section className="glass-card p-5 space-y-3" aria-live="polite">
            <h2>
              Run {id} · {current.status}
            </h2>
            <progress className="w-full" value={current.progress} max={1} />
            <p>{current.error_message || current.message}</p>
            {current.status === "completed" && (
              <Link className="text-cyan-300" href={"/candidates?run=" + id}>
                Review this run →
              </Link>
            )}
          </section>
        )}
        <form
          className="glass-card grid gap-5 p-6"
          onSubmit={(e) => {
            e.preventDefault();
            launch.mutate(new FormData(e.currentTarget));
          }}
        >
          <h2 className="text-xl">Analyze your own dataset</h2>
          <Link className="text-cyan-300" href="/datasets">
            Import a dataset
          </Link>
          <select required name="dataset" aria-label="Dataset">
            <option value="">Choose an indexed dataset</option>
            {datasets.data?.datasets.map((d) => (
              <option value={d.id} key={d.id}>
                {d.name}
              </option>
            ))}
          </select>
          {(
            [
              ["fwhm", "FWHM (px)", 3],
              ["sigma", "Detection threshold (σ)", 5],
              ["speed", "Minimum speed (px/frame)", 2],
              ["persistence", "Minimum observations", 2],
            ] as const
          ).map(([name, label, v]) => (
            <label className="flex justify-between" key={name}>
              {label}
              <input
                className="w-24"
                name={name}
                type="number"
                required
                min={name === "persistence" ? 2 : name === "speed" ? 0 : 0.1}
                step={name === "persistence" ? 1 : 0.1}
                defaultValue={v}
              />
            </label>
          ))}
          <label>
            <input type="checkbox" name="motion" defaultChecked /> Link moving
            sources across registered FITS frames in file order
          </label>
          <label>
            <input type="checkbox" name="filter" defaultChecked /> Reject
            artifacts
          </label>
          <button disabled={busy} className="text-cyan-300">
            Start detection
          </button>
        </form>
      </main>
    </AppShell>
  );
}
