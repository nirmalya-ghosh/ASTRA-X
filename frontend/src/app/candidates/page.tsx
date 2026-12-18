"use client";
import Link from "next/link";
import { AppShell } from "@/components/layout/AppShell";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { api } from "@/lib/api";

export default function Candidates() {
  return (
    <Suspense>
      <List />
    </Suspense>
  );
}
function List() {
  const run_id = Number(useSearchParams().get("run")) || undefined;
  const [status, filter] = useState("");
  const [page, change] = useState(1);
  const { data, isError, isLoading } = useQuery({
    queryKey: ["candidates", status, page, run_id],
    queryFn: () =>
      api.candidates.list({
        run_id,
        classification: status || undefined,
        page,
        page_size: 24,
      }),
  });
  return (
    <AppShell>
      <main className="max-w-6xl mx-auto space-y-6">
        <h1 className="text-3xl font-bold">Candidate review</h1>
        <div className="flex flex-wrap gap-4">
          {["", "unreviewed", "flagged", "confirmed", "rejected"].map((s) => (
            <button
              key={s}
              aria-pressed={status === s}
              className={
                status === s ? "text-cyan-300 underline" : "capitalize"
              }
              onClick={() => {
                change(1);
                filter(s);
              }}
            >
              {s || "All"}
            </button>
          ))}
        </div>
        {isLoading
          ? "Loading observations..."
          : isError
            ? "Could not load candidates. Check the API connection."
            : !data?.total
              ? "No candidates in this view."
              : null}
        <section className="grid gap-4 md:grid-cols-3">
          {data?.candidates.map((c) => (
            <Link
              href={"/inspector/" + c.id}
              key={c.id}
              className="glass-card p-5 space-y-3 hover:ring-1 hover:ring-cyan-400"
            >
              <div className="flex justify-between">
                <strong>AX-{c.id}</strong>
                <span className="text-cyan-300">{c.classification}</span>
              </div>
              <p>
                {c.object_type || "Unclassified"} / Dataset {c.dataset_id}
              </p>
              <p className="font-mono text-sm">
                Score {c.confidence_score.toFixed(3)} / SNR{" "}
                {c.snr?.toFixed(2) ?? "n/a"}
              </p>
              <p>{c.detection_count} observations</p>
            </Link>
          ))}
        </section>
        <div className="flex gap-5">
          <button disabled={page === 1} onClick={() => change(page - 1)}>
            Previous
          </button>
          Page {page} / {data?.total ?? 0} results
          <button
            disabled={page * 24 >= (data?.total ?? 0)}
            onClick={() => change(page + 1)}
          >
            Next
          </button>
        </div>
      </main>
    </AppShell>
  );
}
