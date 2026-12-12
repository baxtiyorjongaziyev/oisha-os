"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";

interface DashboardOverview {
  finance: {
    available: boolean;
    revenue?: number;
    net_profit?: number;
    cash_flow_status?: string;
    outstanding_invoices?: number;
    outstanding_amount?: number;
  };
  pipeline: {
    available: boolean;
    leads_total?: number;
    pipeline_value?: number;
    avg_deal_value?: number;
  };
  quality: {
    available: boolean;
    calls_total?: number;
    quality_score?: number;
  };
}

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
  lost_amount: number;
  active_count: number;
  active_amount: number;
  pipeline_value: number;
  stagnated_count: number;
  win_rate: number;
  avg_won_deal: number;
  new_contacts: number;
  new_companies: number;
  incoming_calls: number;
  tasks_created: number;
  tasks_completed: number;
  tasks_open: number;
  tasks_overdue: number;
  leads_without_task: number;
  managers: CrmManagerRow[];
}

interface CrmReport {
  available: boolean;
  period: "daily" | "weekly" | "monthly";
  period_start?: string;
  period_end?: string;
  metrics?: CrmMetrics;
  previous?: CrmMetrics | null;
  deltas?: Record<string, number>;
  telegram_text?: string;
}

interface WeakStage {
  stage_key: string;
  label: string;
  rate: number;
  count: number;
  weak_example: string;
}

interface WeakStagesResponse {
  available: boolean;
  stages: WeakStage[];
}

interface TrainingAdvice {
  manager_id: number;
  manager_name: string;
  advice_text: string;
  generated_at: string;
}

interface TrainingAdviceResponse {
  available: boolean;
  advice: TrainingAdvice[];
}

interface SalesQualityCall {
  id: string;
  client?: string | null;
  manager?: string | null;
  score?: number;
  duration?: string;
  category?: string;
  analyzed_at?: string;
}

interface SalesQualityManager {
  name: string;
  total_calls: number;
  average_score: number;
  risk_level: string;
}

interface SalesQualityPayload {
  real_data?: boolean;
  overview?: { total_calls: number; average_score: number };
  managers?: SalesQualityManager[];
  calls?: SalesQualityCall[];
}

function fmtUzs(n: number): string {
  return `${n.toLocaleString("en-US")} so'm`;
}

function parseDurationSec(raw?: string): number | null {
  if (!raw) return null;
  const parts = raw.split(":").map((p) => Number(p));
  if (parts.some((n) => Number.isNaN(n))) return null;
  if (parts.length === 2) return parts[0] * 60 + parts[1];
  if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
  return null;
}

function fmtAvgDuration(calls: SalesQualityCall[]): string {
  const secs = calls.map((c) => parseDurationSec(c.duration)).filter((v): v is number => v !== null && v > 0);
  if (secs.length === 0) return "—";
  const avg = Math.round(secs.reduce((a, b) => a + b, 0) / secs.length);
  const mins = Math.floor(avg / 60);
  const rem = avg % 60;
  return `${mins}:${String(rem).padStart(2, "0")}`;
}

export default function AnalyticsPage() {
  const [activeTab, setActiveTab] = useState<"overview" | "quality" | "training" | "customer" | "activity" | "leads" | "crm-report">("overview");
  const [timeFilter, setTimeFilter] = useState<"today" | "3days" | "week" | "month" | "custom">("month");

  const [overview, setOverview] = useState<DashboardOverview | null>(null);
  const [overviewLoading, setOverviewLoading] = useState(true);

  const [reportPeriod, setReportPeriod] = useState<"daily" | "weekly" | "monthly">("daily");
  const [crmReport, setCrmReport] = useState<CrmReport | null>(null);
  const [crmReportError, setCrmReportError] = useState(false);

  const [weakStages, setWeakStages] = useState<WeakStage[] | null>(null);
  const [weakStagesLoading, setWeakStagesLoading] = useState(true);
  const [weakStagesError, setWeakStagesError] = useState(false);
  const [salesQuality, setSalesQuality] = useState<SalesQualityPayload | null>(null);
  const [salesQualityLoading, setSalesQualityLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    fetch("/api/oisha/weak-stages")
      .then((res) => {
        if (!res.ok) throw new Error(`weak-stages request failed: ${res.status}`);
        return res.json();
      })
      .then((data: WeakStagesResponse) => {
        if (!cancelled) {
          setWeakStages(data.available ? data.stages : []);
          setWeakStagesError(false);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setWeakStages([]);
          setWeakStagesError(true);
        }
      })
      .finally(() => {
        if (!cancelled) setWeakStagesLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!["crm-report", "customer", "activity", "leads"].includes(activeTab)) return;
    let cancelled = false;
    fetch(`/api/oisha/crm-reports?period=${reportPeriod}`)
      .then((r) => r.json())
      .then((d) => {
        if (!cancelled) {
          setCrmReport(d);
          setCrmReportError(false);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setCrmReport(null);
          setCrmReportError(true);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [activeTab, reportPeriod]);

  useEffect(() => {
    let cancelled = false;
    fetch("/api/oisha/sales-quality")
      .then((res) => (res.ok ? res.json() : null))
      .then((data: SalesQualityPayload | null) => {
        if (!cancelled) setSalesQuality(data);
      })
      .catch(() => {
        if (!cancelled) setSalesQuality(null);
      })
      .finally(() => {
        if (!cancelled) setSalesQualityLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    fetch("/api/oisha/dashboard-overview")
      .then((res) => res.json())
      .then((data) => {
        if (!cancelled) setOverview(data);
      })
      .catch(() => {
        if (!cancelled) setOverview(null);
      })
      .finally(() => {
        if (!cancelled) setOverviewLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Dynamic AI advice state for training tab
  const [trainingAdvice, setTrainingAdvice] = useState<TrainingAdvice[] | null>(null);
  const [aiRefreshing, setAiRefreshing] = useState(false);

  useEffect(() => {
    let cancelled = false;
    fetch("/api/oisha/training-advice")
      .then((res) => res.json())
      .then((data: TrainingAdviceResponse) => {
        if (!cancelled) setTrainingAdvice(data.available ? data.advice : []);
      })
      .catch(() => {
        if (!cancelled) setTrainingAdvice([]);
      })
      .finally(() => {
        if (!cancelled) setAiRefreshing(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const handleRefreshAi = () => {
    setAiRefreshing(true);
    fetch("/api/oisha/training-advice")
      .then((res) => res.json())
      .then((data: TrainingAdviceResponse) => {
        setTrainingAdvice(data.available ? data.advice : []);
      })
      .catch(() => {
        setTrainingAdvice([]);
      })
      .finally(() => {
        setAiRefreshing(false);
      });
  };

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-text">Analitika</h1>
          <p className="text-xs text-text-muted mt-1">
            Sotuv va qo&apos;ng&apos;iroqlar tahlili bo&apos;yicha chuqur sun&apos;iy intellekt hisobotlari.
          </p>
        </div>

        {/* Filters */}
        <div className="flex flex-wrap gap-2 rounded-2xl bg-bg-card p-1 border border-border">
          {(["today", "3days", "week", "month"] as const).map((filter) => (
            <button
              key={filter}
              onClick={() => setTimeFilter(filter)}
              className={`rounded-xl px-3 py-1.5 text-xs font-semibold uppercase tracking-wider transition-all ${
                timeFilter === filter
                  ? "bg-brand text-white"
                  : "text-text-muted hover:text-brand"
              }`}
            >
              {filter === "today" ? "Bugun" : filter === "3days" ? "3 Kun" : filter === "week" ? "Hafta" : "Oy"}
            </button>
          ))}
        </div>
      </div>

      {/* Tabs navigation */}
      <div className="flex border-b border-border overflow-x-auto no-scrollbar scroll-smooth">
        {([
          { id: "overview", label: "Umumiy ko'rinish" },
          { id: "quality", label: "Sifat nazorati" },
          { id: "training", label: "Jamoa malakasi" },
          { id: "customer", label: "Mijoz tahlili" },
          { id: "activity", label: "Faoliyat tahlili" },
          { id: "leads", label: "Lid analitikasi" },
          { id: "crm-report", label: "CRM Hisobot" }
        ] as const).map((tab) => (
          <button
            key={tab.id}
            onClick={() => setActiveTab(tab.id)}
            className={`border-b-2 px-4 py-3 text-xs font-bold uppercase tracking-wider whitespace-nowrap transition-colors ${
              activeTab === tab.id
                ? "border-brand text-brand"
                : "border-transparent text-text-muted hover:text-brand hover:border-brand/40"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* Tab Contents */}
      <div className="mt-4">
        {/* Tab 1: Overview */}
        {activeTab === "overview" && (
          <div className="space-y-6">
            {/* AI Summary card */}
            <div className="rounded-3xl border border-border bg-bg-card p-5 shadow-sm">
              <div className="flex items-center gap-2">
                <span className="text-xs font-bold uppercase tracking-wider text-brand bg-brand-light px-2.5 py-0.5 rounded-full">
                  AI INSIGHTS
                </span>
                <span className="text-xs text-text-muted">• Oisha OS Tahlili</span>
              </div>
              <h3 className="text-sm font-bold text-text mt-2">Agentlik Sotuv va Moliya Pulsi</h3>
              <p className="text-xs text-text-muted mt-1.5 leading-relaxed">
                {overviewLoading
                  ? "Yuklanmoqda..."
                  : overview?.finance.available || overview?.pipeline.available
                    ? `Joriy oylik ${overview.finance.available ? `daromad ${fmtUzs(overview.finance.revenue ?? 0)} (sof foyda: ${fmtUzs(overview.finance.net_profit ?? 0)})` : "moliya ma'lumoti mavjud emas"}. ${
                        overview.pipeline.available
                          ? `AmoCRM'da ${overview.pipeline.leads_total} ta bitim nazorat ostida, umumiy voronka qiymati ${fmtUzs(overview.pipeline.pipeline_value ?? 0)}.`
                          : "AmoCRM ulanmagan."
                      } ${overview.quality.available ? `Suhbat sifati: ${overview.quality.quality_score}%.` : ""}`
                    : "Ma'lumot manbalari (Hisobchi/AmoCRM) hozircha ulanmagan."}
              </p>
            </div>

            {/* KPI Cards Grid */}
            <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
              {[
                {
                  title: "Oylik Tushum (Kirim)",
                  value: overview?.finance.available ? fmtUzs(overview.finance.revenue ?? 0) : "—",
                  available: overview?.finance.available ?? false
                },
                {
                  title: "Voronka Qiymati",
                  value: overview?.pipeline.available ? fmtUzs(overview.pipeline.pipeline_value ?? 0) : "—",
                  available: overview?.pipeline.available ?? false
                },
                {
                  title: "Faol Bitimlar",
                  value: overview?.pipeline.available ? `${overview.pipeline.leads_total} ta` : "—",
                  available: overview?.pipeline.available ?? false
                },
                {
                  title: "O'rtacha Bitim",
                  value: overview?.pipeline.available ? fmtUzs(overview.pipeline.avg_deal_value ?? 0) : "—",
                  available: overview?.pipeline.available ?? false
                },
                {
                  title: "Suhbat Sifati",
                  value: overview?.quality.available ? `${overview.quality.quality_score}%` : "—",
                  available: overview?.quality.available ?? false
                },
                {
                  title: "Baholangan Qo'ng'iroqlar",
                  value: overview?.quality.available ? `${overview.quality.calls_total} ta` : "—",
                  available: overview?.quality.available ?? false
                },
                {
                  title: "Kutilayotgan To'lovlar",
                  value: overview?.finance.available ? `${overview.finance.outstanding_invoices} ta` : "—",
                  available: overview?.finance.available ?? false
                },
                {
                  title: "Naqd Pul Holati",
                  value: overview?.finance.available ? (overview.finance.cash_flow_status ?? "—") : "—",
                  available: overview?.finance.available ?? false
                }
              ].map((kpi, i) => (
                <div key={i} className="rounded-3xl border border-border bg-bg-card p-4 shadow-sm hover:border-brand/40 transition-all">
                  <div className="text-[10px] font-bold text-text-muted uppercase">{kpi.title}</div>
                  <div className="text-base font-extrabold text-text mt-1.5">{overviewLoading ? "..." : kpi.value}</div>
                  {!kpi.available && !overviewLoading && (
                    <div className="mt-1 text-[10px] font-semibold text-text-muted">manba ulanmagan</div>
                  )}
                </div>
              ))}
            </div>

            {/* Real Quality Trend Chart (from /api/oisha/sales-quality) */}
            <RealQualityTrendCard
              calls={salesQuality?.calls ?? []}
              loading={salesQualityLoading}
            />
          </div>
        )}

        {/* Tab 2: Quality Control */}
        {activeTab === "quality" && (
          <div className="space-y-6">
            <div className="border-b border-border pb-2">
              <h3 className="text-base font-bold text-text">Avval eng zaif mezonlardan boshlang</h3>
              <p className="text-xs text-text-muted mt-1">Playbook bo&apos;yicha aniqlangan muammolar va zaif o&apos;rinlar.</p>
            </div>

            {weakStagesLoading ? (
              <p className="text-text-muted text-xs">Yuklanmoqda...</p>
            ) : weakStagesError ? (
              <div className="rounded-3xl border border-dashed border-border p-8 text-center text-xs text-text-muted">
                Backend ulanmagan — qayta urinib ko&apos;ring
              </div>
            ) : weakStages && weakStages.length === 0 ? (
              <div className="rounded-3xl border border-dashed border-border p-8 text-center text-xs text-text-muted">
                Ma&apos;lumot yetarli emas
              </div>
            ) : (
              <div className="grid md:grid-cols-2 gap-4">
                {(weakStages ?? []).map((item) => (
                  <div key={item.stage_key} className="rounded-3xl border border-border bg-bg-card p-5 shadow-sm flex flex-col justify-between space-y-3">
                    <div className="flex items-start justify-between">
                      <div>
                        <h4 className="text-xs font-bold text-text mt-1.5">{item.label}</h4>
                      </div>
                      <div className="text-right">
                        <div className="text-sm font-bold text-rose-500">{item.rate}%</div>
                        <div className="text-[9px] font-bold text-text-muted uppercase">Bajarilishi</div>
                      </div>
                    </div>

                    {/* Progress and weak stats */}
                    <div className="space-y-1">
                      <div className="h-1.5 w-full bg-bg rounded-full overflow-hidden">
                        <div className="h-full bg-rose-500" style={{ width: `${item.rate}%` }}></div>
                      </div>
                      <div className="text-[9px] text-text-muted font-semibold">
                        Jami scored qo&apos;ng&apos;iroqlardan {item.count} ta zaif holat aniqlandi.
                      </div>
                    </div>

                    {/* Recommendations */}
                    <div className="text-[10px] space-y-1 pt-2 border-t border-border/40">
                      <div className="text-rose-600 dark:text-rose-400">
                        <strong>Xato:</strong> {item.weak_example}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Tab 3: Training */}
        {activeTab === "training" && (
          <div className="space-y-6">
            {/* AI Advisor Panel */}
            <div className="rounded-3xl border border-border bg-bg-card p-6 shadow-sm space-y-4">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-bold text-text">AI Malaka oshirish tavsiyalari</h3>
                <button
                  disabled={aiRefreshing}
                  onClick={handleRefreshAi}
                  className="rounded-xl border border-border bg-bg px-3 py-1.5 text-[10px] font-bold text-brand hover:bg-brand-light transition-colors disabled:opacity-50"
                >
                  {aiRefreshing ? "Yangilanmoqda..." : "AI tavsiyasini yangilash"}
                </button>
              </div>

              <div className="rounded-2xl bg-brand-light/50 border border-brand/5 p-4 flex gap-3">
                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-brand text-white font-bold text-sm">
                  💡
                </span>
                <div className="space-y-1">
                  <p className="text-xs text-text leading-relaxed">
                    {aiRefreshing
                      ? "Yuklanmoqda..."
                      : trainingAdvice && trainingAdvice.length > 0
                        ? trainingAdvice[0].advice_text
                        : "Hozircha tavsiya mavjud emas — kunlik tahlil hali ishlamagan."}
                  </p>
                  {!aiRefreshing && trainingAdvice && trainingAdvice.length > 0 && (
                    <p className="text-[10px] text-text-muted">
                      {new Date(trainingAdvice[0].generated_at).toLocaleDateString("en-US")}
                    </p>
                  )}
                </div>
              </div>
            </div>

            {/* Manager training list */}
            <div className="rounded-3xl border border-border bg-bg-card p-6 shadow-sm space-y-4">
              <h3 className="text-sm font-bold text-text">Hozir kimning malakasini oshirish kerak?</h3>
              
              <div className="rounded-2xl border border-border bg-bg p-4 flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
                <div className="flex items-center gap-3">
                  <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-brand text-white font-bold text-sm">
                    {trainingAdvice && trainingAdvice.length > 0
                      ? trainingAdvice[0].manager_name
                          .trim()
                          .split(" ")
                          .filter(Boolean)
                          .map((part) => part[0])
                          .slice(0, 2)
                          .join("")
                          .toUpperCase()
                      : "--"}
                  </div>
                  <div>
                    <div className="text-xs font-bold text-text">
                      {trainingAdvice && trainingAdvice.length > 0 ? trainingAdvice[0].manager_name : "Ma'lumot yo'q"}
                    </div>
                  </div>
                </div>

                <div className="flex gap-2">
                  <span className="rounded bg-rose-100 dark:bg-rose-950/40 text-rose-800 dark:text-rose-400 px-2.5 py-1 text-[10px] font-bold uppercase tracking-wider">
                    1-Prioritet
                  </span>
                  <Link
                    href={salesQuality?.calls?.[0]?.id ? `/calls/${encodeURIComponent(salesQuality.calls[0].id)}` : "/calls"}
                    className="rounded-xl bg-brand text-white text-xs font-semibold px-4 py-2 hover:bg-brand-hover shadow-md transition-colors"
                  >
                    Qo&apos;ng&apos;iroqlarni ko&apos;rib chiqish
                  </Link>
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Tab 4: Customer Analysis */}
        {activeTab === "customer" && (
          <CustomerAnalysisTab
            crmReport={crmReport}
            overview={overview}
            weakStages={weakStages ?? []}
            weakStagesLoading={weakStagesLoading}
          />
        )}

        {/* Tab 5: Activity Analysis */}
        {activeTab === "activity" && (
          <ActivityAnalysisTab
            salesQuality={salesQuality}
            crmReport={crmReport}
            loading={salesQualityLoading}
          />
        )}

        {/* Tab 6: Leads Analysis */}
        {activeTab === "leads" && (
          <LeadsAnalysisTab
            crmReport={crmReport}
            crmReportError={crmReportError}
            salesQuality={salesQuality}
          />
        )}

        {/* Tab 7: CRM Hisobot */}
        {activeTab === "crm-report" && (
          <div className="space-y-6">
            <div className="flex gap-2">
              {(["daily", "weekly", "monthly"] as const).map((p) => (
                <button
                  key={p}
                  onClick={() => {
                    setReportPeriod(p);
                    setCrmReport(null);
                    setCrmReportError(false);
                  }}
                  className={`rounded-xl px-4 py-2 text-xs font-semibold uppercase tracking-wider transition-all ${
                    reportPeriod === p
                      ? "bg-brand text-white"
                      : "bg-bg-card text-text-muted hover:text-brand border border-border"
                  }`}
                >
                  {p === "daily" ? "Kunlik" : p === "weekly" ? "Haftalik" : "Oylik"}
                </button>
              ))}
            </div>

            {!crmReport && !crmReportError && (
              <p className="text-text-muted text-xs">Yuklanmoqda...</p>
            )}

            {crmReportError && (
              <div className="rounded-3xl border border-dashed border-border p-8 text-center text-xs text-text-muted">
                AmoCRM ulanmagan — hisobot mavjud emas.
              </div>
            )}

            {crmReport && !crmReport.available && (
              <div className="rounded-3xl border border-dashed border-border p-8 text-center text-xs text-text-muted">
                AmoCRM ulanmagan — hisobot mavjud emas.
              </div>
            )}

            {crmReport?.available && crmReport.metrics && (
              <CrmReportView report={crmReport} />
            )}
          </div>
        )}
      </div>
    </div>
  );
}

function delta(deltas: Record<string, number> | undefined, key: string) {
  const v = deltas?.[key];
  if (v === undefined || Math.abs(v) < 1e-9) return null;
  const up = v > 0;
  return (
    <span className={up ? "text-emerald-600 ml-2 text-xs" : "text-rose-600 ml-2 text-xs"}>
      {up ? "▲ +" : "▼ "}
      {Math.round(v).toLocaleString("en-US").replace(/,/g, " ")}
    </span>
  );
}

function Stat({
  label,
  value,
  deltas,
  deltaKey,
}: {
  label: string;
  value: string;
  deltas?: Record<string, number>;
  deltaKey?: string;
}) {
  return (
    <div className="rounded-3xl border border-border bg-bg-card p-4 shadow-sm">
      <div className="text-[10px] font-bold text-text-muted uppercase">{label}</div>
      <div className="text-base font-extrabold text-text mt-1">
        {value}
        {deltaKey ? delta(deltas, deltaKey) : null}
      </div>
    </div>
  );
}

function CrmReportView({ report }: { report: CrmReport }) {
  const m = report.metrics!;
  const d = report.deltas;
  return (
    <div className="space-y-6">
      <section>
        <h3 className="text-sm font-bold text-text mb-2">Bitimlar</h3>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <Stat label="Yangi bitimlar" value={String(m.new_leads)} deltas={d} deltaKey="new_leads" />
          <Stat label="Faol bitimlar" value={`${m.active_count} · ${fmtUzs(m.active_amount)}`} />
          <Stat label="Yutilgan" value={`${m.won_count} · ${fmtUzs(m.won_amount)}`} deltas={d} deltaKey="won_count" />
          <Stat label="Yutqazilgan" value={`${m.lost_count} · ${fmtUzs(m.lost_amount)}`} deltas={d} deltaKey="lost_count" />
          <Stat label="Win rate" value={`${m.win_rate.toFixed(0)}%`} deltas={d} deltaKey="win_rate" />
          <Stat label="O'rtacha yutilgan bitim" value={fmtUzs(m.avg_won_deal)} />
          <Stat label="Pipeline qiymati" value={fmtUzs(m.pipeline_value)} />
          <Stat label="Stagnatsiya (3+ kun)" value={String(m.stagnated_count)} />
        </div>
      </section>

      <section>
        <h3 className="text-sm font-bold text-text mb-2">Aloqa</h3>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <Stat label="Yangi kontaktlar" value={String(m.new_contacts)} deltas={d} deltaKey="new_contacts" />
          <Stat label="Yangi kompaniyalar" value={String(m.new_companies)} />
          <Stat label="Kiruvchi qo'ng'iroqlar" value={String(m.incoming_calls)} deltas={d} deltaKey="incoming_calls" />
        </div>
      </section>

      <section>
        <h3 className="text-sm font-bold text-text mb-2">Zadachalar</h3>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <Stat label="Yaratilgan" value={String(m.tasks_created)} deltas={d} deltaKey="tasks_created" />
          <Stat label="Bajarilgan" value={String(m.tasks_completed)} />
          <Stat label="Ochiq" value={String(m.tasks_open)} />
          <Stat label="Muddati o'tgan" value={String(m.tasks_overdue)} />
          <Stat label="Zadachasiz ochiq bitimlar" value={String(m.leads_without_task)} />
        </div>
      </section>

      <section>
        <h3 className="text-sm font-bold text-text mb-2">Menejerlar</h3>
        <div className="overflow-x-auto">
          <table className="min-w-full text-sm">
            <thead>
              <tr className="text-left text-text-muted">
                <th className="py-2 pr-4">Menejer</th>
                <th className="py-2 pr-4">Yutilgan</th>
                <th className="py-2 pr-4">Summa</th>
                <th className="py-2 pr-4">Ochiq zadacha</th>
                <th className="py-2 pr-4">Muddati o&apos;tgan</th>
              </tr>
            </thead>
            <tbody>
              {m.managers.map((mr) => (
                <tr key={mr.user_id} className="border-t border-border">
                  <td className="py-2 pr-4">{mr.name}</td>
                  <td className="py-2 pr-4">{mr.won_count}</td>
                  <td className="py-2 pr-4">{fmtUzs(mr.won_amount)}</td>
                  <td className="py-2 pr-4">{mr.open_tasks}</td>
                  <td className="py-2 pr-4">{mr.overdue_tasks}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {report.telegram_text && (
        <section>
          <h3 className="text-sm font-bold text-text mb-2">Telegram xabari</h3>
          <pre className="whitespace-pre-wrap rounded-3xl bg-bg-card border border-border p-4 text-xs text-text-muted">
{report.telegram_text}
          </pre>
        </section>
      )}
    </div>
  );
}

function groupCallsByDate(calls: SalesQualityCall[]) {
  const byDay = new Map<string, { total: number; scoreSum: number; scored: number }>();
  for (const call of calls) {
    const raw = (call.analyzed_at ?? "").slice(0, 10);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(raw)) continue;
    const prev = byDay.get(raw) ?? { total: 0, scoreSum: 0, scored: 0 };
    prev.total += 1;
    if (typeof call.score === "number") {
      prev.scoreSum += call.score;
      prev.scored += 1;
    }
    byDay.set(raw, prev);
  }
  return Array.from(byDay.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .slice(-10)
    .map(([date, info]) => ({
      date,
      total: info.total,
      avgScore: info.scored > 0 ? Math.round(info.scoreSum / info.scored) : 0,
    }));
}

function RealQualityTrendCard({ calls, loading }: { calls: SalesQualityCall[]; loading: boolean }) {
  const points = groupCallsByDate(calls);
  const w = 600;
  const h = 180;
  const polyline =
    points.length >= 2
      ? points
          .map((p, idx) => {
            const x = Math.round((idx / (points.length - 1)) * (w - 40) + 20);
            const y = Math.round(h - 20 - (Math.min(100, Math.max(0, p.avgScore)) / 100) * (h - 40));
            return `${x},${y}`;
          })
          .join(" ")
      : "";

  return (
    <div className="rounded-3xl border border-border bg-bg-card p-6 shadow-sm">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-bold text-text">Real suhbat sifati dinamikasi</h3>
        <span className="text-[10px] font-semibold text-text-muted">
          Manba: call_analyses ({calls.length} ta yozuv)
        </span>
      </div>
      {loading ? (
        <div className="mt-4 h-44 flex items-center justify-center text-xs text-text-muted">Yuklanmoqda...</div>
      ) : points.length < 2 ? (
        <div className="mt-4 rounded-2xl border border-dashed border-border p-8 text-center text-xs text-text-muted">
          Trend grafigi uchun kamida 2 ta turli kundagi real tahlil qilingan qo&apos;ng&apos;iroq kerak.
        </div>
      ) : (
        <div className="mt-4 space-y-2">
          <div className="relative h-48 w-full bg-bg rounded-2xl border border-border overflow-hidden p-4">
            <svg className="h-full w-full" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none">
              <line x1="0" y1="45" x2={w} y2="45" stroke="currentColor" strokeOpacity="0.08" strokeWidth="1" />
              <line x1="0" y1="90" x2={w} y2="90" stroke="currentColor" strokeOpacity="0.08" strokeWidth="1" />
              <line x1="0" y1="135" x2={w} y2="135" stroke="currentColor" strokeOpacity="0.08" strokeWidth="1" />
              <polyline fill="none" stroke="var(--brand)" strokeWidth="3" points={polyline} />
            </svg>
          </div>
          <div className="flex justify-between text-[10px] text-text-muted px-2">
            {points.map((p) => (
              <span key={p.date}>
                {p.date.slice(5)}: <strong>{p.avgScore}%</strong>
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function CustomerAnalysisTab({
  crmReport,
  overview,
  weakStages,
  weakStagesLoading,
}: {
  crmReport: CrmReport | null;
  overview: DashboardOverview | null;
  weakStages: WeakStage[];
  weakStagesLoading: boolean;
}) {
  const m = crmReport?.available ? crmReport.metrics : undefined;
  const dealTotal = m ? fmtUzs(m.won_amount) : overview?.pipeline.available ? fmtUzs(overview.pipeline.pipeline_value ?? 0) : "Manba ulanmagan";
  const dealCount = m ? `${m.won_count} ta yutilgan` : overview?.pipeline.available ? `${overview.pipeline.leads_total ?? 0} ta faol` : "—";
  const avgDeal = m ? fmtUzs(m.avg_won_deal) : overview?.pipeline.available ? fmtUzs(overview.pipeline.avg_deal_value ?? 0) : "—";
  const maxStageCount = Math.max(1, ...weakStages.map((s) => s.count));

  return (
    <div className="space-y-6">
      <div className="grid md:grid-cols-3 gap-4">
        {[
          { label: "Real bitim summasi", value: dealTotal },
          { label: "Bitimlar soni", value: dealCount },
          { label: "Oʻrtacha bitim qiymati", value: avgDeal },
        ].map((c, i) => (
          <div key={i} className="rounded-3xl border border-border bg-bg-card p-4 text-center">
            <div className="text-[10px] font-bold text-text-muted uppercase tracking-wider">{c.label}</div>
            <div className="text-base font-bold text-text mt-1.5">{c.value}</div>
          </div>
        ))}
      </div>

      <div className="rounded-3xl border border-border bg-bg-card p-6 shadow-sm">
        <h3 className="text-sm font-bold text-text">Real zaif bosqichlar chastotasi (Sales Playbook)</h3>
        {weakStagesLoading ? (
          <p className="mt-4 text-xs text-text-muted">Yuklanmoqda...</p>
        ) : weakStages.length === 0 ? (
          <div className="mt-4 rounded-2xl border border-dashed border-border p-6 text-center text-xs text-text-muted">
            Baholangan qo&apos;ng&apos;iroqlardan zaif bosqich ma&apos;lumotlari hali shakllanmagan.
          </div>
        ) : (
          <div className="mt-4 space-y-3.5">
            {weakStages.map((stage) => {
              const widthPct = Math.round((stage.count / maxStageCount) * 100);
              return (
                <div key={stage.stage_key} className="space-y-1">
                  <div className="flex justify-between text-xs font-semibold">
                    <span className="text-text">{stage.label}</span>
                    <span className="text-text-muted">{stage.count} ta suhbatda ({stage.rate}%)</span>
                  </div>
                  <div className="h-3 w-full bg-bg rounded-full overflow-hidden flex">
                    <div className="h-full bg-brand rounded-full" style={{ width: `${widthPct}%` }}></div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}

function ActivityAnalysisTab({
  salesQuality,
  crmReport,
  loading,
}: {
  salesQuality: SalesQualityPayload | null;
  crmReport: CrmReport | null;
  loading: boolean;
}) {
  const calls = salesQuality?.calls ?? [];
  const daily = groupCallsByDate(calls);
  const maxDayCalls = Math.max(1, ...daily.map((d) => d.total));
  const m = crmReport?.available ? crmReport.metrics : undefined;

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        {[
          { label: "Tahlil qilingan suhbat", value: loading ? "..." : `${salesQuality?.overview?.total_calls ?? 0}` },
          { label: "Oʻrtacha sifat balli", value: salesQuality?.overview?.total_calls ? `${salesQuality.overview.average_score}%` : "—" },
          { label: "Oʻrtacha davomiylik", value: fmtAvgDuration(calls) },
          { label: "Faol menejerlar", value: loading ? "..." : `${salesQuality?.managers?.length ?? 0}` },
          { label: "CRM kiruvchi qoʻngʻiroq", value: m ? `${m.incoming_calls}` : "—" },
        ].map((item, i) => (
          <div key={i} className="rounded-3xl border border-border bg-bg-card p-3 text-center">
            <div className="text-[9px] font-bold text-text-muted uppercase tracking-wider">{item.label}</div>
            <div className="text-sm font-bold text-text mt-1">{item.value}</div>
          </div>
        ))}
      </div>

      <div className="rounded-3xl border border-border bg-bg-card p-6 shadow-sm">
        <h3 className="text-sm font-bold text-text">Kunlik tahlil qilingan qo&apos;ng&apos;iroqlar faolligi</h3>
        {daily.length === 0 ? (
          <div className="mt-4 rounded-2xl border border-dashed border-border p-8 text-center text-xs text-text-muted">
            Kunlik qo&apos;ng&apos;iroqlar faolligi bo&apos;yicha real yozuvlar topilmadi.
          </div>
        ) : (
          <div className="mt-4 flex items-end gap-3 h-40 rounded-2xl border border-border bg-bg p-4">
            {daily.map((d) => (
              <div key={d.date} className="flex-1 flex flex-col items-center gap-1 h-full justify-end">
                <span className="text-[10px] font-bold text-text">{d.total}</span>
                <div
                  className="w-full max-w-10 rounded-t-lg bg-brand transition-all"
                  style={{ height: `${Math.max(12, Math.round((d.total / maxDayCalls) * 100))}%` }}
                />
                <span className="text-[9px] text-text-muted">{d.date.slice(5)}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function LeadsAnalysisTab({
  crmReport,
  crmReportError,
  salesQuality,
}: {
  crmReport: CrmReport | null;
  crmReportError: boolean;
  salesQuality: SalesQualityPayload | null;
}) {
  const m = crmReport?.available ? crmReport.metrics : undefined;
  const d = crmReport?.deltas;
  const calls = salesQuality?.calls ?? [];
  let poor = 0;
  let avg = 0;
  let good = 0;
  for (const c of calls) {
    const cat = (c.category ?? "").toLowerCase();
    if (cat === "excellent" || cat === "good" || (typeof c.score === "number" && c.score >= 80)) {
      good += 1;
    } else if (cat === "average" || (typeof c.score === "number" && c.score >= 60)) {
      avg += 1;
    } else {
      poor += 1;
    }
  }
  const totalCalls = calls.length;
  const pct = (n: number) => (totalCalls > 0 ? Math.round((n / totalCalls) * 100) : 0);

  return (
    <div className="space-y-6">
      {!m && (
        <div className="rounded-3xl border border-dashed border-border p-6 text-center text-xs text-text-muted">
          {crmReportError ? "AmoCRM hisobotiga ulanib boʻlmadi." : "AmoCRM jonli lidlar statistikasi mavjud emas."}
        </div>
      )}
      {m && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          <Stat label="Yangi bitimlar" value={`${m.new_leads} ta`} deltas={d} deltaKey="new_leads" />
          <Stat label="Yutilgan (Won)" value={`${m.won_count} ta`} deltas={d} deltaKey="won_count" />
          <Stat label="Yoʻqotilgan (Lost)" value={`${m.lost_count} ta`} deltas={d} deltaKey="lost_count" />
          <Stat label="Faol bitimlar" value={`${m.active_count} ta`} />
        </div>
      )}

      <div className="rounded-3xl border border-border bg-bg-card p-6 shadow-sm space-y-4">
        <h3 className="text-sm font-bold text-text">Real suhbatlar sifati taqsimoti</h3>
        {totalCalls === 0 ? (
          <div className="rounded-2xl border border-dashed border-border p-6 text-center text-xs text-text-muted">
            Baholangan qo&apos;ng&apos;iroqlar hali mavjud emas.
          </div>
        ) : (
          <>
            <div className="flex h-5 w-full rounded-full overflow-hidden bg-bg border border-border">
              {poor > 0 && (
                <div className="bg-rose-500 h-full flex items-center justify-center text-[9px] font-bold text-white" style={{ width: `${pct(poor)}%` }}>
                  Past ({pct(poor)}%)
                </div>
              )}
              {avg > 0 && (
                <div className="bg-amber-500 h-full flex items-center justify-center text-[9px] font-bold text-white" style={{ width: `${pct(avg)}%` }}>
                  O&apos;rtacha ({pct(avg)}%)
                </div>
              )}
              {good > 0 && (
                <div className="bg-emerald-500 h-full flex items-center justify-center text-[9px] font-bold text-white" style={{ width: `${pct(good)}%` }}>
                  Yaxshi ({pct(good)}%)
                </div>
              )}
            </div>
            <div className="grid grid-cols-3 text-center text-[10px] text-text-muted mt-2">
              <div>Past: {poor} ta</div>
              <div>O&apos;rtacha: {avg} ta</div>
              <div>Yaxshi: {good} ta</div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
