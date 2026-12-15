"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { ApiError, apiFetch } from "@/lib/api";
import type { User } from "@/lib/types";

const navigation = [
  { href: "/", label: "Overview" },
  { href: "/orders", label: "Orders" },
  { href: "/matching/review", label: "Matching Review" },
  { href: "/matching/mappings", label: "Mappings" },
  { href: "/inventory", label: "Inventory" },
  { href: "/integration", label: "Integration" },
];

export default function DashboardLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  const pathname = usePathname();
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [checking, setChecking] = useState(true);
  const [loggingOut, setLoggingOut] = useState(false);

  useEffect(() => {
    let active = true;
    apiFetch<User>("/auth/me")
      .then((profile) => {
        if (active) {
          setUser(profile);
          setChecking(false);
        }
      })
      .catch((caught) => {
        if (!active) {
          return;
        }
        if (caught instanceof ApiError && caught.status === 401) {
          router.replace("/login");
          return;
        }
        setError(
          caught instanceof ApiError
            ? caught.message
            : "The session could not be verified.",
        );
        setChecking(false);
      });
    return () => {
      active = false;
    };
  }, [router]);

  async function logout() {
    setLoggingOut(true);
    try {
      await apiFetch<void>("/auth/logout", { method: "POST" });
    } finally {
      router.replace("/login");
      router.refresh();
    }
  }

  if (checking) {
    return (
      <main className="flex min-h-screen items-center justify-center text-sm text-slate-400">
        Checking session...
      </main>
    );
  }

  if (error || !user) {
    return (
      <main className="flex min-h-screen items-center justify-center px-6">
        <div className="card max-w-md p-7 text-center">
          <p className="text-lg font-semibold text-white">Session unavailable</p>
          <p className="mt-2 text-sm text-slate-400">
            {error ?? "Sign in again to continue."}
          </p>
          <Link href="/login" className="button-primary mt-5">
            Go to sign in
          </Link>
        </div>
      </main>
    );
  }

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-20 border-b border-line/70 bg-ink/85 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-5 py-4 lg:px-8">
          <div className="flex items-center gap-5">
            <Link href="/" className="flex items-center gap-3">
              <span className="flex h-9 w-9 items-center justify-center rounded-xl border border-accent/40 bg-accent/10 text-sm font-bold text-accent">
                DV
              </span>
              <span>
                <span className="block text-sm font-semibold tracking-tight text-white">
                  Daraz Vendor Automation
                </span>
                <span className="block text-[11px] uppercase tracking-[0.18em] text-slate-500">
                  Operations console
                </span>
              </span>
            </Link>
            <nav className="hidden items-center gap-1 md:flex">
              {navigation.map((item) => {
                const active =
                  item.href === "/"
                    ? pathname === "/"
                    : pathname.startsWith(item.href);
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    className={`rounded-lg px-3 py-2 text-sm transition ${
                      active
                        ? "bg-white/10 text-white"
                        : "text-slate-400 hover:bg-white/5 hover:text-slate-200"
                    }`}
                  >
                    {item.label}
                  </Link>
                );
              })}
            </nav>
          </div>
          <div className="flex items-center gap-3">
            <span className="hidden text-right sm:block">
              <span className="block text-xs text-slate-500">Signed in as</span>
              <span className="block text-sm font-medium text-slate-200">
                {user.username}
              </span>
            </span>
            <button
              type="button"
              className="button-ghost"
              onClick={logout}
              disabled={loggingOut}
            >
              {loggingOut ? "Signing out..." : "Sign out"}
            </button>
          </div>
        </div>
        <nav className="flex gap-1 overflow-x-auto border-t border-line/50 px-5 py-2 md:hidden">
          {navigation.map((item) => {
            const active =
              item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`whitespace-nowrap rounded-lg px-3 py-1.5 text-sm ${
                  active
                    ? "bg-white/10 text-white"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                {item.label}
              </Link>
            );
          })}
        </nav>
      </header>
      <main className="mx-auto max-w-7xl px-5 py-8 lg:px-8">{children}</main>
    </div>
  );
}
