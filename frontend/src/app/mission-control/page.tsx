"use client";
import { AppShell } from "@/components/layout/AppShell";
import { api, getApiUrl, type TaskStatus } from "@/lib/api";
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";

export default function MissionControl() {
  const replay = useMutation({ mutationFn: api.detection.replay });
  const [selected, compare] = useState<number[]>([]);
  const cache = useQueryClient();
  const [live, connect] = useState(false);
  const [resources, update] = useState({ cpu: 0, ram: 0 });
  const { data: tasks = [], isError } = useQuery({
    queryKey: ["mission"],
    queryFn: () => api.tasks.list(),
    refetchInterval: live ? false : 5000,
  });
  useEffect(() => {
    const stream = new EventSource(getApiUrl() + "/tasks/events", {
      withCredentials: true,
    });
    stream.onmessage = (e) => {
      const event = JSON.parse(e.data);
      cache.setQueryData<TaskStatus[]>(["mission"], event.tasks);
      update(event.resources);
      connect(true);
    };
    stream.onerror = () => connect(false);
    return () => stream.close();
  }, [cache]);
  return (
    <AppShell>
      <main className="max-w-5xl mx-auto space-y-6">
        <h1 className="text-3xl font-bold">Mission Control</h1>
        <p>
          {live
            ? "Live · CPU " +
              resources.cpu +
              "% · System memory " +
              resources.ram +
              "%"
            : isError
              ? "API unavailable"
              : "Polling every 5 seconds"}
        </p>
        <section className="grid grid-cols-2 md:grid-cols-4 gap-4">
          {["pending", "running", "completed", "failed"].map((s) => (
            <div key={s} className="glass-card p-4 capitalize">
              {s}
              <strong className="text-2xl block">
                {tasks.filter((t) => t.status === s).length}
              </strong>
            </div>
          ))}
        </section>
        <p>
          Latest 20 tasks ·{" "}
          <Link className="text-cyan-300" href="/detection">
            Start detection
          </Link>
        </p>
        {replay.isError && <p>Replay unavailable. Check the input files.</p>}
        {replay.data && <p>Replay queued as #{replay.data.id}</p>}
        {selected.length === 2 && (
          <section className="grid md:grid-cols-2 gap-3">
            {tasks
              .filter((t) => selected.includes(t.id))
              .map((t) => (
                <pre className="overflow-auto glass-card p-3" key={t.id}>
                  {JSON.stringify(t.result_json, null, 2)}
                </pre>
              ))}
          </section>
        )}
        {tasks.map((t) => (
          <article className="glass-card p-5 space-y-2" key={t.id}>
            <h2 className="font-semibold">
              #{t.id} {t.task_type} · {t.status} ·{" "}
              {Math.round(t.progress * 100)}%
            </h2>
            <progress className="w-full" value={t.progress} max={1} />
            <p>{t.error_message || t.message}</p>
            {!!t.result_json?.manifest && (
              <div className="flex gap-6">
                <Link href={"/candidates?run=" + t.id}>Inspect results</Link>
                <button
                  disabled={replay.isPending}
                  onClick={() => replay.mutate(t.id)}
                >
                  Replay with current engine
                </button>
                <label>
                  <input
                    type="checkbox"
                    checked={selected.includes(t.id)}
                    onChange={(e) =>
                      compare(
                        e.target.checked
                          ? [...selected.slice(-1), t.id]
                          : selected.filter((id) => id !== t.id),
                      )
                    }
                  />{" "}
                  Compare two runs
                </label>
              </div>
            )}
            {t.result_json && (
              <details>
                <summary>Results and run parameters</summary>
                <pre className="overflow-auto">
                  {JSON.stringify(t.result_json, null, 2)}
                </pre>
                <a
                  download={"run-" + t.id + ".json"}
                  href={
                    "data:application/json;charset=utf-8," +
                    encodeURIComponent(JSON.stringify(t.result_json))
                  }
                >
                  Download JSON
                </a>
              </details>
            )}
          </article>
        ))}
      </main>
    </AppShell>
  );
}
