"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { getMe, getStrictAudit, setStrictAudit, type Me } from "@/lib/reviewApi";

const COVERED = [
  "Resolving and assigning escalations",
  "Adding and removing members",
  "Switching agents off and back on",
];
const NOT_COVERED = [
  "Policy and budget changes",
  "API key creation and revocation",
  "Alert channel changes",
  "Judge settings",
];

export default function CompliancePage() {
  const router = useRouter();
  const [me, setMe] = useState<Me | null>(null);
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  useEffect(() => {
    if (!window.localStorage.getItem("guardloop_api_key")) {
      router.push("/reviewer-login");
      return;
    }
    getMe().then(setMe).catch(() => undefined);
    getStrictAudit()
      .then((s) => setEnabled(s.enabled))
      .catch((err) => setError(err instanceof Error ? err.message : "Could not load the setting."));
  }, [router]);

  async function toggle() {
    if (enabled === null) return;
    setError("");
    setMessage("");
    try {
      const saved = await setStrictAudit(!enabled);
      setEnabled(saved.enabled);
      setMessage(saved.enabled
        ? "Strict mode is on. Covered changes now fail if their audit record can't be written."
        : "Strict mode is off.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not change the setting.");
    }
  }

  return (
    <main className="min-h-screen bg-slate-950 text-slate-100 px-8 py-8">
      <header className="mb-8">
        <Link href="/review" className="text-xs text-slate-500 hover:text-slate-300">← Review queue</Link>
        <h1 className="text-xl font-semibold text-slate-50 mt-2">Strict compliance mode</h1>
        <p className="text-sm text-slate-400 mt-1 max-w-2xl">
          When on, a covered change and its audit record are saved together. If the audit record can't be
          saved, the change is cancelled and nothing is recorded as done.
        </p>
      </header>

      {error && <div className="mb-6 text-sm text-amber-300 border border-amber-900 bg-amber-950/40 rounded-md px-4 py-3">{error}</div>}
      {message && <div className="mb-6 text-sm text-emerald-300">{message}</div>}

      <section className="border border-slate-800 rounded-lg p-5 bg-slate-900/40 max-w-2xl">
        <p className="text-sm mb-4">
          Status: <span className={enabled ? "text-emerald-400" : "text-slate-400"}>
            {enabled === null ? "Loading..." : enabled ? "On" : "Off"}
          </span>
        </p>

        {me?.role === "owner" ? (
          <button onClick={toggle} disabled={enabled === null}
                  className="text-xs bg-amber-500 hover:bg-amber-400 text-slate-950 font-medium rounded-md px-3 py-1.5 disabled:opacity-40">
            {enabled ? "Turn strict mode off" : "Turn strict mode on"}
          </button>
        ) : (
          <p className="text-xs text-slate-600">Only owners can change this setting.</p>
        )}

        <div className="grid grid-cols-2 gap-6 mt-6 text-sm">
          <div>
            <p className="text-xs text-slate-400 mb-2">Covered</p>
            <ul className="space-y-1 text-slate-300">{COVERED.map((c) => <li key={c}>• {c}</li>)}</ul>
          </div>
          <div>
            <p className="text-xs text-slate-400 mb-2">Not covered yet</p>
            <ul className="space-y-1 text-slate-500">{NOT_COVERED.map((c) => <li key={c}>• {c}</li>)}</ul>
          </div>
        </div>
      </section>
    </main>
  );
}