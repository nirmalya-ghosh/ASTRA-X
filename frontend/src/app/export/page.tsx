"use client";
import { AppShell } from "@/components/layout/AppShell";
import { api, getApiUrl } from "@/lib/api";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";

export default function ExportPage() {
  const [format, setFormat] = useState("json");
  const datasets = useQuery({
    queryKey: ["ready-datasets"],
    queryFn: () => api.datasets.list({ status: "ready" }),
  });
  const create = useMutation({
    mutationFn: (data: FormData) =>
      api.export.create({
        dataset_id: Number(data.get("dataset")),
        format: String(data.get("format")),
        observatory_code: String(data.get("observatory_code") || "500"),
        observer: String(data.get("observer") || "AstraX Observer"),
        ast_cat: String(data.get("ast_cat") || "Gaia3"),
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
  const isAdes = format.startsWith("ades_");
  return (
    <AppShell>
      <main className="max-w-xl mx-auto grid gap-6">
        <h1 className="text-3xl font-bold">Export observations</h1>
        <p>
          All detections for one dataset, including repeat runs. Choose JSON for
          complete evidence or MPC ADES (PSV / XML) for schema-validated astrometry.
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
          <select
            name="format"
            aria-label="Format"
            value={format}
            onChange={(e) => setFormat(e.target.value)}
          >
            {[
              ["json", "JSON"],
              ["csv", "CSV"],
              ["fits", "FITS TABLE"],
              ["pdf", "PDF REPORT"],
              ["ades_psv", "MPC ADES (PSV)"],
              ["ades_xml", "MPC ADES (XML)"],
            ].map(([f, label]) => (
              <option key={f} value={f}>
                {label}
              </option>
            ))}
          </select>
          {isAdes && (
            <div className="grid gap-3 border-t border-white/10 pt-3 text-sm">
              <label className="flex justify-between items-center gap-3">
                MPC Observatory Code
                <input
                  name="observatory_code"
                  defaultValue="500"
                  minLength={3}
                  maxLength={3}
                  className="w-24 font-mono uppercase"
                />
              </label>
              <label className="flex justify-between items-center gap-3">
                Observer
                <input name="observer" defaultValue="AstraX Observer" className="w-48" />
              </label>
              <label className="flex justify-between items-center gap-3">
                Astrometric Catalog
                <input name="ast_cat" defaultValue="Gaia3" className="w-32" />
              </label>
            </div>
          )}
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
