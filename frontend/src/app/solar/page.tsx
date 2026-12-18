"use client";
import { AppShell } from "@/components/layout/AppShell";
import { useRef, useEffect, useState } from "react";
import { build, names, type Name } from "./scene";
import data from "./vectors.json";
import { Expand, RotateCcw } from "lucide-react";
export default function Solar() {
  const mount = useRef<HTMLDivElement>(null);
  const [view, set] = useState({
    target: "Saturn" as Name,
    follow: true,
    day: 0,
    spin: true,
    reset: 0,
  });
  const [speed, rate] = useState(0);
  const [filterText, setFilterText] = useState("");
  const current = useRef(view);
  useEffect(() => {
    current.current = view;
  }, [view]);
  useEffect(() => {
    const div = mount.current!;
    if (!document.createElement("canvas").getContext("webgl2")) {
      div.innerText = "Enable WebGL2 for 3D graphics";
      return;
    }
    return build(div, current, (target) =>
      set((v) => ({ ...v, target, follow: true })),
    );
  }, []);
  useEffect(() => {
    if (!speed) return;
    const timer = setInterval(
      () => set((v) => ({ ...v, day: (v.day + speed / 100) % 73 })),
      50,
    );
    return () => clearInterval(timer);
  }, [speed]);
  const { target, follow, day } = view;
  const distances = data[target].positions.map((p, i) =>
    Math.hypot(...p.map((x, k) => x - data.Earth.positions[i][k])),
  );
  const i = Math.min(72, Math.floor(day)),
    d = distances[i] + (distances[i + 1] - distances[i]) * (day - i);
  const height = (n: number) => 90 - (80 * n) / Math.max(0.01, ...distances);
  const filteredNames = names.filter((n) =>
    n.toLowerCase().includes(filterText.trim().toLowerCase()),
  );
  return (
    <AppShell>
      <main className="space-y-5">
        <div className="flex flex-wrap gap-4 items-center justify-between">
          <h1 className="text-3xl font-semibold">Solar system</h1>
          <div className="flex flex-wrap items-center gap-4">
            <input
              type="search"
              aria-label="Search known objects"
              placeholder="Search planet / asteroid..."
              value={filterText}
              onChange={(e) => {
                const q = e.target.value;
                setFilterText(q);
                const match = names.find((n) =>
                  n.toLowerCase().startsWith(q.trim().toLowerCase()),
                );
                if (match) set((v) => ({ ...v, target: match }));
              }}
              className="w-44 text-sm px-2.5 py-1 rounded border border-white/15 bg-black/50"
            />
            <select
              aria-label="Object"
              value={target}
              onChange={(e) => set({ ...view, target: e.target.value as Name })}
            >
              {(filteredNames.length ? filteredNames : names).map((n) => (
                <option key={n}>{n}</option>
              ))}
            </select>
            <button
              className="text-cyan-300"
              onClick={() => set({ ...view, follow: !follow })}
            >
              {follow ? "Orbit overview" : "Explore " + target}
            </button>
            <button
              aria-label="Reset camera"
              onClick={() => set({ ...view, reset: view.reset + 1 })}
            >
              <RotateCcw size={17} />
            </button>
          </div>
        </div>
        <section className="relative rounded-2xl overflow-hidden border border-white/15 bg-black">
          <div
            ref={mount}
            className="h-[60vh] min-h-[360px] cursor-grab active:cursor-grabbing"
          />
          <div className="absolute top-5 left-5 pointer-events-none">
            <p className="uppercase text-[10px] text-cyan-200 tracking-[.25em]">
              {follow ? "Surface view" : "Orbit view"} / JPL Horizons
            </p>
            <h2 className="text-3xl font-medium mt-1">{target}</h2>
          </div>
          <button
            className="absolute right-5 top-5"
            aria-label="Fullscreen"
            onClick={(e) =>
              document.fullscreenElement
                ? document.exitFullscreen()
                : e.currentTarget.parentElement?.requestFullscreen()
            }
          >
            <Expand size={19} />
          </button>
          <div className="absolute bottom-4 inset-x-5 text-xs flex justify-between gap-2 text-slate-300">
            <span>Drag to orbit · Scroll or pinch to zoom</span>
            <button onClick={() => set({ ...view, spin: !view.spin })}>
              {view.spin ? "Pause spin" : "Resume spin"}
            </button>
          </div>
        </section>
        <div className="glass-card p-4 space-y-3">
          <div className="flex gap-4 items-center flex-wrap">
            <time className="font-mono">
              {new Date(Date.UTC(2026, 0, 1) + day * 432000000)
                .toISOString()
                .slice(0, 10)}{" "}
              TDB
            </time>
            <select
              aria-label="Playback"
              value={speed}
              onChange={(e) => rate(+e.target.value)}
            >
              <option value="0">Paused</option>
              <option value="1">1 day/s</option>
              <option value="10">10 days/s</option>
              <option value="30">30 days/s</option>
            </select>
            <span>
              Initial inclination {data[target].inclination.toFixed(2)}°
            </span>
            <span>Earth distance {d.toFixed(4)} AU</span>
          </div>
          <input
            className="w-full"
            type="range"
            aria-label="Epoch"
            min={0}
            max={73}
            step=".01"
            value={day}
            onChange={(e) => set({ ...view, day: +e.target.value })}
          />
          <svg
            viewBox="0 0 730 100"
            className="w-full h-20"
            role="img"
            aria-label="Earth distance over 2026"
          >
            <polyline
              fill="none"
              stroke="#35eecc"
              points={distances
                .map((v, j) => j * 10 + "," + height(v))
                .join(" ")}
            />
            <circle cx={day * 10} cy={height(d)} r="4" fill="white" />
          </svg>
        </div>
        <p className="text-xs leading-6 text-slate-400">
          Positions interpolate five-day JPL samples. Sizes and spin are
          illustrative. Asteroid surfaces use a lunar stand-in. Maps by{" "}
          <a
            className="underline"
            href="https://www.solarsystemscope.com/textures/"
          >
            Solar System Scope
          </a>{" "}
          under{" "}
          <a
            className="underline"
            href="https://creativecommons.org/licenses/by/4.0/"
          >
            CC BY 4.0
          </a>
          , rendered with custom lighting.
        </p>
      </main>
    </AppShell>
  );
}
