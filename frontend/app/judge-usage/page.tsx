"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { getJudgeUsage, getMe, setJudgeDailyLimit, type JudgeUsage, type Me } from "@/lib/reviewApi";

function tokens(value: number) {
  return value.toLocaleString();
}

export default function JudgeUsagePage() {
  const router = useRouter();
  const [me, setMe] = useState<Me | null>(null);
  const [usage, setUsage] = useState<JudgeUsage | null>(null);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  async function load() {
    try {
      setUsage(await getJudgeUsage());
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load judge usage.");
    }
  }

  useEffect(() => {
    if (!window.localStorage.getItem("guardloop_api_key")) {
      router.push("/reviewer-login");
      return;
    }
    getMe().then(setMe).catch(() => undefined);
    load();
  }, [router]);

  async function save(limit: number | null) {
    setError("");
    setMessage("");
    try {
      await setJudgeDailyLimit(limit);
      setDraft("");
      setMessage(limit === null ? "Limit removed." : `Limit set to ${tokens(limit)} tokens a day.`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the limit.");
    }
  }

  function saveDraft() {
    const value = Number(draft.trim());
    if (!Number.isInteger(value) || value < 1) {
      setError("Enter a whole number of tokens, 1 or more.");
      return;
    }
    save(value);
  }

  const used = usage ? usage.total_tokens : 0;
  const limit = usage?.daily_token_limit ?? null;
  const percent = limit ? Math.min(100, Math.round((used / limit) * 100)) : 0;
  const capReached = limit !== null && used >= limit;

  return (
    <main className="min-h-screen bg-slate-950 text-slate-100 px-8 py-8">
      <header className="mb-8">
        <Link href="/review" className="text-xs text-slate-500 hover:text-slate-300">← Review queue</Link>
        <h1 className="text-xl font-semibold text-slate-50 mt-2">Judge usage and daily limit</h1>
        <p className="text-sm text-slate-400 mt-1 max-w-2xl">
          When today's limit is reached, the judge stops and its events wait until midnight UTC. Nothing is lost.
        </p>
      </header>

      {error && <div className="mb-6 text-sm text-amber-300 border border-amber-900 bg-amber-950/40 rounded-md px-4 py-3">{error}</div>}
      {message && <div className="mb-6 text-sm text-emerald-300">{message}</div>}

      {usage && (
        <section className="border border-slate-800 rounded-lg p-5 bg-slate-900/40 max-w-2xl">
          {!usage.judge_configured && (
            <p className="text-sm text-amber-300 mb-4">The judge has no model key on this server, so nothing is being judged.</p>
          )}
          <div className="grid grid-cols-3 gap-4 mb-5">
            <div>
              <p className="text-xs text-slate-400">Used today</p>
              <p className="text-2xl font-semibold text-slate-50 mt-1">{tokens(used)}</p>
              <p className="text-xs text-slate-500">tokens in {usage.calls} calls</p>
            </div>
            <div>
              <p className="text-xs text-slate-400">Daily limit</p>
              <p className="text-2xl font-semibold text-slate-50 mt-1">{limit === null ? "None" : tokens(limit)}</p>
            </div>
            <div>
              <p className="text-xs text-slate-400">Estimated cost today</p>
              <p className="text-2xl font-semibold text-slate-50 mt-1">
                {usage.estimated_cost_usd === null ? "Not set" : `$${usage.estimated_cost_usd.toFixed(4)}`}
              </p>
              {usage.estimated_cost_usd === null && (
                <p className="text-xs text-slate-500">Set the price variables on the server to see this</p>
              )}
            </div>
          </div>

          {limit !== null && (
            <div className="mb-5">
              <div className="h-2 rounded bg-slate-800">
                <div className={`h-2 rounded ${capReached ? "bg-red-500" : "bg-amber-400"}`} style={{ width: `${percent}%` }} />
              </div>
              <p className={`text-xs mt-2 ${capReached ? "text-red-400" : "text-slate-500"}`}>
                {capReached ? "Limit reached. The judge is paused until midnight UTC." : `${percent}% used`}
              </p>
            </div>
          )}

          {me?.role === "owner" ? (
            <div className="border-t border-slate-800 pt-5">
              <label className="block text-xs text-slate-400 mb-1.5">Change the daily limit (tokens)</label>
              <div className="flex gap-2">
                <input type="number" min={1} step={10000} placeholder="e.g. 1000000" value={draft}
                       onChange={(e) => setDraft(e.target.value)}
                       className="rounded-md bg-slate-950 border border-slate-700 px-3 py-1.5 text-sm text-slate-100 w-48 focus:outline-none focus:ring-2 focus:ring-amber-500" />
                <button onClick={saveDraft}
                        className="text-xs bg-amber-500 hover:bg-amber-400 text-slate-950 font-medium rounded-md px-3">
                  Save
                </button>
                <button onClick={() => save(null)}
                        className="text-xs border border-slate-700 hover:border-slate-500 rounded-md px-3">
                  Remove limit
                </button>
              </div>
            </div>
          ) : (
            <p className="text-xs text-slate-600 border-t border-slate-800 pt-5">Only owners can change the limit.</p>
          )}
        </section>
      )}
    </main>
  );
}