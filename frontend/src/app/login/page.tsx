"use client";
import { useState } from "react";
import { api, getApiUrl } from "@/lib/api";

export default function Login() {
  const [mode, setMode] = useState<"user" | "register" | "workspace">("user");
  const [message, setMessage] = useState("");

  return (
    <main className="max-w-sm mx-auto py-24 space-y-6">
      <h1 className="text-2xl font-bold">Observatory access</h1>
      <div className="flex gap-3 text-sm">
        {(
          [
            ["user", "Sign in"],
            ["register", "Create account"],
            ["workspace", "Workspace key"],
          ] as const
        ).map(([k, label]) => (
          <button
            key={k}
            type="button"
            className={mode === k ? "text-cyan-300 underline" : "text-slate-400"}
            onClick={() => {
              setMode(k);
              setMessage("");
            }}
          >
            {label}
          </button>
        ))}
      </div>

      {mode === "workspace" ? (
        <form
          className="grid gap-4"
          onSubmit={async (e) => {
            e.preventDefault();
            const form = new FormData(e.currentTarget);
            try {
              const response = await fetch(getApiUrl() + "/session", {
                credentials: "include",
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ key: form.get("key") }),
              });
              if (response.ok) location.assign("/detection");
              else setMessage("Access denied");
            } catch {
              setMessage("API unavailable");
            }
          }}
        >
          <input
            name="key"
            type="password"
            aria-label="Workspace key"
            required
            placeholder="Workspace key"
          />
          <button className="text-cyan-300">Sign in</button>
          <output>{message}</output>
        </form>
      ) : (
        <form
          className="grid gap-4"
          onSubmit={async (e) => {
            e.preventDefault();
            const form = new FormData(e.currentTarget);
            const username = String(form.get("username") || "");
            const password = String(form.get("password") || "");
            const email = String(form.get("email") || "") || undefined;
            try {
              if (mode === "register") {
                await api.auth.register({ username, password, email });
              } else {
                await api.auth.login({ username, password });
              }
              location.assign("/detection");
            } catch (err) {
              setMessage(err instanceof Error ? err.message : "Authentication failed");
            }
          }}
        >
          <input
            name="username"
            aria-label="Username"
            required
            minLength={3}
            placeholder="Username"
          />
          {mode === "register" && (
            <input
              name="email"
              type="email"
              aria-label="Email"
              placeholder="Email (optional)"
            />
          )}
          <input
            name="password"
            type="password"
            aria-label="Password"
            required
            minLength={8}
            placeholder="Password (min 8 chars)"
          />
          <button className="text-cyan-300">
            {mode === "register" ? "Register & sign in" : "Sign in"}
          </button>
          <output>{message}</output>
        </form>
      )}
    </main>
  );
}
