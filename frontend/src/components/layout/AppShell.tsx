"use client";

import { useState, useEffect } from "react";
import { usePathname } from "next/navigation";
import Link from "next/link";
import { Header } from "@/components/layout/Header";
import { CommandPalette } from "@/components/layout/CommandPalette";

import { FloatingAssistant } from "@/components/assistant/FloatingAssistant";

interface AppShellProps {
  children: React.ReactNode;
}

export function AppShell({ children }: AppShellProps) {
  const pathname = usePathname();
  const [commandOpen, setCommandOpen] = useState(false);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      // ⌘K or Ctrl+K for command palette
      if ((e.metaKey || e.ctrlKey) && e.key === "k") {
        e.preventDefault();
        setCommandOpen((prev) => !prev);
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  return (
    <div className="flex h-screen overflow-hidden flex-col">
      <Header onCommandOpen={() => setCommandOpen(true)} />

      <nav
        aria-label="Observatory"
        className="flex gap-6 overflow-auto whitespace-nowrap px-6 py-3 border-b border-white/10 text-sm"
      >
        {Object.entries({
          detection: "Detection",
          benchmarks: "Benchmarks",
          candidates: "Candidates",
          blink: "Blink",
          solar: "Solar system",
          export: "Export",
          "mission-control": "Mission Control",
        }).map(([url, name]) => (
          <Link
            key={url}
            aria-current={pathname === "/" + url ? "page" : undefined}
            className="hover:text-cyan-300"
            href={"/" + url}
          >
            {name}
          </Link>
        ))}
      </nav>
      <div className="flex-1 overflow-auto bg-[#000]">
        <div className="animate-fade-in max-w-7xl mx-auto p-6 md:p-12">
          {children}
        </div>
      </div>

      <CommandPalette
        open={commandOpen}
        onClose={() => setCommandOpen(false)}
      />
      <FloatingAssistant />
    </div>
  );
}
