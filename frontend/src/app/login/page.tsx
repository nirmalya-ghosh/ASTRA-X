"use client";
import { useState } from "react";
import { getApiUrl } from "@/lib/api";
export default function Login() {
  const [message, set] = useState("");
  return (
    <main className="max-w-sm mx-auto py-24">
      <h1 className="text-2xl font-bold">Private observatory</h1>
      <form
        className="grid gap-4 mt-6"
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
            else set("Access denied");
          } catch {
            set("API unavailable");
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
    </main>
  );
}
