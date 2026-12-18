"use client";
import { AppShell } from "@/components/layout/AppShell";
import { api, getApiUrl } from "@/lib/api";
import { useMutation, useQuery } from "@tanstack/react-query";
export default function ExportPage() {
  const datasets = useQuery({
    queryKey: ["ready-datasets"],
    queryFn: () => api.datasets.list({ status: "ready" }),
  });
  const create = useMutation({
    mutationFn: (data: FormData) =>
      api.export.create({
        dataset_id: Number(data.get("dataset")),
        format: String(data.get("format")),
      }),
  });
  const id = create.data?.task_id;
  const task = useQuery({
    queryKey: ["export", id],
    queryFn: () => api.tasks.get(id!),
    enabled: !!id,
    refetchInterval: (q) =>
      ["failed", "completed"].includes(q.state.data?.status ?? "")
        ? false
        : 1000,
  });
  return (
    <AppShell>
      <main className="max-w-xl mx-auto grid gap-6">
        <h1 className="text-3xl font-bold">Export observations</h1>
        <p>
          All detections for one dataset, including repeat runs. Choose JSON for
          complete evidence and reviewer notes.
        </p>
        <form
          className="glass-card p-6 grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            create.mutate(new FormData(e.currentTarget));
          }}
        >
          <select required name="dataset" aria-label="Dataset">
            <option value="">Select dataset</option>
            {datasets.data?.datasets.map((d) => (
              <option key={d.id} value={d.id}>
                #{d.id} {d.name}
              </option>
            ))}
          </select>
          <select name="format" aria-label="Format">
            {["json", "csv", "fits", "pdf"].map((f) => (
              <option key={f} value={f}>
                {f.toUpperCase()}
              </option>
            ))}
          </select>
          <button className="text-cyan-300" disabled={create.isPending}>
            Generate file
          </button>
        </form>
        {task.data?.status === "completed" ? (
          <a
            className="text-cyan-300"
            href={getApiUrl() + "/export/" + id + "/download"}
          >
            Download {create.data?.format}
          </a>
        ) : (
          <p>
            {create.isError || task.isError || datasets.isError
              ? "Request failed"
              : task.data?.error_message || task.data?.status}
          </p>
        )}
      </main>
    </AppShell>
  );
}
