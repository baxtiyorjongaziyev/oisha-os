"use client";

import React, { useEffect, useState } from "react";

interface CrmManagerRow {
  user_id: number;
  name: string;
  won_count: number;
  won_amount: number;
  open_tasks: number;
  overdue_tasks: number;
}

interface CrmMetrics {
  new_leads: number;
  won_count: number;
  won_amount: number;
  lost_count: number;
  active_count: number;
  incoming_calls: number;
  tasks_created: number;
  tasks_completed: number;
  tasks_open: number;
  tasks_overdue: number;
  managers: CrmManagerRow[];
}

interface CrmReport {
  available: boolean;
  period: "daily" | "weekly" | "monthly";
  period_start?: string;
  period_end?: string;
  metrics?: CrmMetrics;
  telegram_text?: string;
  message?: string;
}

interface SalesQualityManager {
  name: string;
  avatar?: string;
  total_calls: number;
  average_score: number;
  risk_level: string;
}

interface SalesQualityResponse {
  real_data?: boolean;
  overview?: { total_calls: number; average_score: number };
  managers?: SalesQualityManager[];
}

interface WeakStage {
  stage_key: string;
  label: string;
  rate: number;
  count: number;
}

interface TrainingAdvice {
  manager_id: number;
  manager_name: string;
  advice_text: string;
  generated_at: string;
}

function initials(name: string): string {
  return name
    .trim()
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() ?? "")
    .join("") || "?";
}

export default function DailySummaryPage() {
  const [period, setPeriod] = useState<"daily" | "weekly" | "monthly">("daily");
  const [crmReport, setCrmReport] = useState<CrmReport | null>(null);
  const [salesQuality, setSalesQuality] = useState<SalesQualityResponse | null>(null);
  const [weakStagesCount, setWeakStagesCount] = useState<number | null>(null);
  const [adviceList, setAdviceList] = useState<TrainingAdvice[]>([]);
  const [loading, setLoading] = useState(true);
  const [expandedManager, setExpandedManager] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      fetch(`/api/oisha/crm-reports?period=${period}`).then((r) => r.json()).catch(() => ({ available: false, period })),
      fetch("/api/oisha/sales-quality").then((r) => (r.ok ? r.json() : null)).catch(() => null),
      fetch("/api/oisha/weak-stages").then((r) => (r.ok ? r.json() : null)).catch(() => null),
      fetch("/api/oisha/training-advice").then((r) => (r.ok ? r.json() : null)).catch(() => null),
    ]).then(([crm, sq, ws, adv]) => {
      if (cancelled) return;
      setCrmReport(crm);
      setSalesQuality(sq);
      setWeakStagesCount(ws?.available && Array.isArray(ws.stages) ? ws.stages.length : null);
      setAdviceList(adv?.available && Array.isArray(adv.advice) ? adv.advice : []);
      const firstMgr = crm?.metrics?.managers?.[0]?.name ?? sq?.managers?.[0]?.name ?? null;
      setExpandedManager((prev) => prev ?? firstMgr);
      setLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, [period]);

  const m = crmReport?.available ? crmReport.metrics : undefined;
  const sqOverview = salesQuality?.overview;
  const periodLabel = period === "daily" ? "Kunlik" : period === "weekly" ? "Haftalik" : "Oylik";
  const dateLabel = crmReport?.period_start
    ? crmReport.period_end && crmReport.period_end !== crmReport.period_start
      ? `${crmReport.period_start} — ${crmReport.period_end}`
      : crmReport.period_start
    : new Date().toISOString().slice(0, 10);

  const sqByName = new Map((salesQuality?.managers ?? []).map((mgr) => [mgr.name.toLowerCase(), mgr]));
  const combinedManagers = (m?.managers ?? []).map((crmMgr) => {
    const sqMatch = sqByName.get(crmMgr.name.toLowerCase());
    return {
      key: String(crmMgr.user_id),
      name: crmMgr.name,
      wonCount: crmMgr.won_count,
      wonAmount: crmMgr.won_amount,
      openTasks: crmMgr.open_tasks,
      overdueTasks: crmMgr.overdue_tasks,
      totalCalls: sqMatch?.total_calls ?? null,
      avgScore: sqMatch ? Math.round(sqMatch.average_score) : null,
      advice: adviceList.find((a) => a.manager_id === crmMgr.user_id || a.manager_name === crmMgr.name)?.advice_text,
    };
  });

  if (combinedManagers.length === 0 && (salesQuality?.managers?.length ?? 0) > 0) {
    for (const sqMgr of salesQuality!.managers!) {
      combinedManagers.push({
        key: sqMgr.name,
        name: sqMgr.name,
        wonCount: 0,
        wonAmount: 0,
        openTasks: 0,
        overdueTasks: 0,
        totalCalls: sqMgr.total_calls,
        avgScore: Math.round(sqMgr.average_score),
        advice: adviceList.find((a) => a.manager_name === sqMgr.name)?.advice_text,
      });
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-text">{periodLabel} hisobot</h1>
          <p className="text-xs text-text-muted mt-1">
            AmoCRM va SalesCoach (call_analyses) bazasidan olingan real ko&apos;rsatkichlar.
          </p>
        </div>

        <div className="flex gap-2">
          {(["daily", "weekly", "monthly"] as const).map((p) => (
            <button
              key={p}
              onClick={() => {
                setLoading(true);
                setPeriod(p);
              }}
              className={`rounded-xl px-3.5 py-2 text-xs font-semibold transition-colors ${
                period === p
                  ? "bg-brand text-white"
                  : "border border-border bg-bg-card text-text-muted hover:text-brand"
              }`}
            >
              {p === "daily" ? "Bugun" : p === "weekly" ? "Hafta" : "Oy"}
            </button>
          ))}
        </div>
      </div>

      <div className="rounded-3xl border border-border bg-bg-card p-6 shadow-sm space-y-6">
        <div className="border-b border-border pb-4 flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-base font-bold text-text">
            Jon Branding agency: {dateLabel} ({periodLabel.toLowerCase()})
          </h2>
          <span className="rounded bg-brand-light px-2.5 py-0.5 text-[10px] font-bold text-brand uppercase">
            {loading ? "Yuklanmoqda..." : crmReport?.available ? "AmoCRM + DB" : "Qisman / Ulanmagan"}
          </span>
        </div>

        {loading ? (
          <p className="text-xs text-text-muted">Real hisobot ma&apos;lumotlari yuklanmoqda...</p>
        ) : (
          <div className="grid md:grid-cols-3 gap-6">
            <div className="space-y-3">
              <h3 className="text-xs font-bold text-brand uppercase tracking-wider">Qo&apos;ng&apos;iroqlar sifati</h3>
              <div className="space-y-2 text-xs text-text-muted">
                <div className="flex justify-between">
                  <span>Tahlil qilingan (Scored):</span>
                  <span className="font-bold text-text">{sqOverview ? `${sqOverview.total_calls} ta` : "—"}</span>
                </div>
                <div className="flex justify-between">
                  <span>O&apos;rtacha ball:</span>
                  <span className="font-bold text-text">{sqOverview && sqOverview.total_calls > 0 ? `${sqOverview.average_score}%` : "—"}</span>
                </div>
                <div className="flex justify-between">
                  <span>Zaif bosqichlar:</span>
                  <span className="font-bold text-text">{weakStagesCount !== null ? `${weakStagesCount} ta` : "—"}</span>
                </div>
                <div className="flex justify-between">
                  <span>CRM kiruvchi qo&apos;ng&apos;iroq:</span>
                  <span className="font-bold text-text">{m ? `${m.incoming_calls} ta` : "—"}</span>
                </div>
              </div>
            </div>

            <div className="space-y-3">
              <h3 className="text-xs font-bold text-brand uppercase tracking-wider">Lidlar va Vazifalar</h3>
              {m ? (
                <div className="space-y-2 text-xs text-text-muted">
                  <div className="flex justify-between"><span>Yangi bitimlar:</span> <span className="font-bold text-text">{m.new_leads} ta</span></div>
                  <div className="flex justify-between"><span>Yutilganlar (Won):</span> <span className="font-bold text-text">{m.won_count} ta</span></div>
                  <div className="flex justify-between"><span>Yo&apos;qotilganlar (Lost):</span> <span className="font-bold text-text">{m.lost_count} ta</span></div>
                  <div className="flex justify-between"><span>Bajarilgan / Ochiq vazifa:</span> <span className="font-bold text-text">{m.tasks_completed} / {m.tasks_open}</span></div>
                </div>
              ) : (
                <p className="text-xs text-text-muted">AmoCRM ulanmagan — jonli bitimlar statistikasi mavjud emas.</p>
              )}
            </div>

            <div className="space-y-3">
              <h3 className="text-xs font-bold text-brand uppercase tracking-wider">AI Tavsiyalar</h3>
              {adviceList.length > 0 ? (
                <div className="rounded-2xl bg-amber-50 dark:bg-amber-950/20 border border-amber-200 dark:border-amber-900/40 p-3.5 space-y-1">
                  <div className="text-[10px] font-bold text-amber-900 dark:text-amber-300">
                    {adviceList[0].manager_name}
                  </div>
                  <p className="text-[11px] text-amber-800 dark:text-amber-400 leading-relaxed">
                    {adviceList[0].advice_text}
                  </p>
                </div>
              ) : (
                <div className="rounded-2xl border border-dashed border-border p-3.5 text-xs text-text-muted">
                  Hozircha AI murabbiy tavsiyalari shakllanmagan.
                </div>
              )}
            </div>
          </div>
        )}
      </div>

      <div className="rounded-3xl border border-border bg-bg-card p-6 shadow-sm space-y-4">
        <h3 className="text-sm font-bold text-text">Menejerlar kesimida real faoliyat</h3>
        {combinedManagers.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-border p-6 text-center text-xs text-text-muted">
            Menejerlar bo&apos;yicha real hisobot ma&apos;lumotlari topilmadi.
          </div>
        ) : (
          <div className="space-y-3">
            {combinedManagers.map((mgr) => {
              const isOpen = expandedManager === mgr.key;
              return (
                <div key={mgr.key} className="rounded-2xl border border-border bg-bg overflow-hidden">
                  <button
                    onClick={() => setExpandedManager(isOpen ? null : mgr.key)}
                    className="w-full flex items-center justify-between px-5 py-4 text-xs font-bold text-text hover:bg-brand-light/35 transition-colors"
                  >
                    <div className="flex items-center gap-2">
                      <span className="flex h-6 w-6 items-center justify-center rounded bg-brand text-white text-[10px] font-bold">
                        {initials(mgr.name)}
                      </span>
                      <span>{mgr.name}</span>
                    </div>
                    <span>{isOpen ? "Yopish" : "Ochish"}</span>
                  </button>

                  {isOpen && (
                    <div className="px-5 pb-5 pt-3 border-t border-border/40 text-xs space-y-4 bg-bg-card">
                      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-center">
                        <div className="rounded-xl border border-border p-2">
                          <div className="text-[9px] text-text-muted font-bold uppercase">Yutilgan bitim</div>
                          <div className="text-sm font-bold text-text mt-1">{mgr.wonCount} ta</div>
                        </div>
                        <div className="rounded-xl border border-border p-2">
                          <div className="text-[9px] text-text-muted font-bold uppercase">Ochiq / Kechikkan</div>
                          <div className="text-sm font-bold text-text mt-1">{mgr.openTasks} / {mgr.overdueTasks}</div>
                        </div>
                        <div className="rounded-xl border border-border p-2">
                          <div className="text-[9px] text-text-muted font-bold uppercase">Tahlil qilingan</div>
                          <div className="text-sm font-bold text-text mt-1">{mgr.totalCalls !== null ? `${mgr.totalCalls} ta` : "—"}</div>
                        </div>
                        <div className="rounded-xl border border-border p-2">
                          <div className="text-[9px] text-text-muted font-bold uppercase">O&apos;rtacha ball</div>
                          <div className="text-sm font-bold text-text mt-1">{mgr.avgScore !== null ? `${mgr.avgScore}%` : "—"}</div>
                        </div>
                      </div>
                      {mgr.advice ? (
                        <p className="text-xs text-text-muted leading-relaxed">{mgr.advice}</p>
                      ) : null}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
