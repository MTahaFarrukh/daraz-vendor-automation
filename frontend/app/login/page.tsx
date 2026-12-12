"use client";

import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";

import { ApiError, apiFetch } from "@/lib/api";
import type { User } from "@/lib/types";

export default function LoginPage() {
  const router = useRouter();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    apiFetch<User>("/auth/me")
      .then(() => {
        if (active) {
          router.replace("/");
        }
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [router]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await apiFetch<User>("/auth/login", {
        method: "POST",
        body: JSON.stringify({ username, password }),
      });
      router.replace("/");
      router.refresh();
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? caught.message
          : "The sign-in request could not be completed.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="grid min-h-screen lg:grid-cols-[1.1fr_0.9fr]">
      <section className="relative hidden overflow-hidden border-r border-line/70 px-12 py-14 lg:flex lg:flex-col lg:justify-between">
        <div>
          <p className="eyebrow">Daraz Vendor Automation</p>
          <h1 className="mt-6 max-w-xl text-5xl font-semibold leading-[1.05] tracking-tight text-white">
            One calm view of vendor inventory, rates, and stock ownership.
          </h1>
          <p className="mt-6 max-w-lg text-base leading-7 text-slate-400">
            A read-only operational shell for SARLZ, EVO, and personal MTF
            inventory. Google Sheets remains the source of truth.
          </p>
        </div>
        <div className="grid gap-3 text-sm text-slate-300">
          {[
            "Strict read-only Google Sheets scope",
            "Per-owner stock columns preserved",
            "Duplicate and quantity warnings surfaced",
            "Fixture and production adapters kept separate",
          ].map((item) => (
            <div
              key={item}
              className="flex items-center gap-3 rounded-xl border border-line/60 bg-panel/50 px-4 py-3"
            >
              <span className="h-1.5 w-1.5 rounded-full bg-accent" />
              {item}
            </div>
          ))}
        </div>
      </section>

      <section className="flex items-center justify-center px-5 py-12">
        <div className="w-full max-w-md">
          <div className="lg:hidden">
            <p className="eyebrow">Daraz Vendor Automation</p>
            <h1 className="mt-3 text-3xl font-semibold tracking-tight text-white">
              Inventory control room
            </h1>
          </div>
          <div className="card mt-8 p-7 lg:mt-0">
            <h2 className="text-2xl font-semibold tracking-tight text-white">
              Sign in
            </h2>
            <p className="mt-2 text-sm text-slate-400">
              Use the admin account provisioned for this deployment.
            </p>
            <form className="mt-7 space-y-5" onSubmit={submit}>
              <label className="block">
                <span className="mb-2 block text-xs font-semibold uppercase tracking-[0.16em] text-slate-500">
                  Username
                </span>
                <input
                  className="field"
                  name="username"
                  autoComplete="username"
                  value={username}
                  onChange={(event) => setUsername(event.target.value)}
                  required
                />
              </label>
              <label className="block">
                <span className="mb-2 block text-xs font-semibold uppercase tracking-[0.16em] text-slate-500">
                  Password
                </span>
                <input
                  className="field"
                  name="password"
                  type="password"
                  autoComplete="current-password"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  required
                />
              </label>
              {error ? (
                <p className="rounded-xl border border-rose-400/30 bg-rose-400/10 px-3 py-2 text-sm text-rose-200">
                  {error}
                </p>
              ) : null}
              <button type="submit" className="button-primary w-full" disabled={busy}>
                {busy ? "Signing in..." : "Sign in"}
              </button>
            </form>
          </div>
          <p className="mt-5 text-center text-xs leading-5 text-slate-500">
            Credentials are never stored in this interface. Sessions use an
            HTTP-only cookie.
          </p>
        </div>
      </section>
    </main>
  );
}
