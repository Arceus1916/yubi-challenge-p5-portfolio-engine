import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Calendar, CheckCircle2, Database, Upload } from "lucide-react";
import { api, ApiError } from "../api/client";
import {
  Card,
  EmptyState,
  ErrorBanner,
  LoadingState,
  StatusBadge,
  toneForStatus,
} from "../components/ui/Primitives";
import { formatCurrencyPrecise, formatShortId } from "../utils/format";

export function MarketDataPage() {
  const qc = useQueryClient();
  const [selectedDatasetId, setSelectedDatasetId] = useState<string>("");
  const [asOfDate, setAsOfDate] = useState("2026-03-31");
  const [showImport, setShowImport] = useState(false);

  // Import state
  const [name, setName] = useState("Custom Market Feed");
  const [source, setSource] = useState("INSTITUTIONAL_CSV");
  const [frequency, setFrequency] = useState("DAILY");
  const [minDays, setMinDays] = useState(20);
  const [csvContent, setCsvContent] = useState("");
  const [importErr, setImportErr] = useState<string | null>(null);
  const [importOk, setImportOk] = useState<string | null>(null);

  const assetsQ = useQuery({
    queryKey: ["market-assets"],
    queryFn: () => api.listAssets(),
  });
  const datasetsQ = useQuery({
    queryKey: ["market-datasets"],
    queryFn: api.listDatasets,
  });

  const datasets = datasetsQ.data ?? [];
  const activeDsId = selectedDatasetId || datasets[0]?.id || "";
  const activeDs = datasets.find((d) => d.id === activeDsId) ?? null;

  const pricesQ = useQuery({
    queryKey: ["market-prices", activeDsId, asOfDate],
    queryFn: () => api.getDatasetPrices(activeDsId, asOfDate),
    enabled: Boolean(activeDsId && asOfDate),
  });

  const importMut = useMutation({
    mutationFn: () =>
      api.importDataset({
        name,
        source,
        frequency,
        base_currency: "USD",
        csv_content: csvContent,
        min_trading_days: minDays,
      }),
    onSuccess: async (ds) => {
      setImportErr(null);
      setImportOk(`Imported dataset ${ds.name} (${ds.start_date} to ${ds.end_date})`);
      setSelectedDatasetId(ds.id);
      setShowImport(false);
      await qc.invalidateQueries({ queryKey: ["market-datasets"] });
    },
    onError: (err) => {
      setImportOk(null);
      setImportErr(err instanceof ApiError ? err.message : "CSV validation failed");
    },
  });

  const handleImport = (e: FormEvent) => {
    e.preventDefault();
    importMut.mutate();
  };

  const assets = assetsQ.data ?? [];
  const assetById = new Map(assets.map((a) => [a.id, a]));
  const recentPrices = (pricesQ.data ?? []).slice(-60).reverse();

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-headline text-2xl font-bold text-espresso tracking-tight">
            Market Data &amp; Temporal Price Environment
          </h1>
          <p className="text-xs text-espresso-mid mt-0.5">
            Validated asset universe, SHA-256 dataset provenance, and strict as-of temporal queries (INV-13).
          </p>
        </div>
        <button
          type="button"
          onClick={() => setShowImport((v) => !v)}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded bg-sage text-panel font-headline text-xs font-semibold hover:bg-sage-deep"
        >
          <Upload className="w-3.5 h-3.5" />
          {showImport ? "Hide CSV Importer" : "Import CSV Dataset"}
        </button>
      </div>

      {importOk && (
        <div className="flex items-center gap-2 rounded-lg border border-sage-border bg-sage-soft px-4 py-2.5 text-xs text-sage-deep font-mono">
          <CheckCircle2 className="w-4 h-4" />
          <span>{importOk}</span>
        </div>
      )}

      {showImport && (
        <Card
          title="Import & Validate Historical Market CSV"
          subtitle="Validates missing dates, non-positive prices, duplicates, and OHLC consistency"
        >
          <form onSubmit={handleImport} className="space-y-4 text-xs">
            {importErr && <ErrorBanner message={importErr} />}
            <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
              <label className="block">
                <span className="font-medium text-espresso">Dataset Name</span>
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  className="mt-1 w-full rounded border border-espresso-border bg-canvas px-3 py-2 font-mono"
                />
              </label>
              <label className="block">
                <span className="font-medium text-espresso">Source</span>
                <input
                  value={source}
                  onChange={(e) => setSource(e.target.value)}
                  className="mt-1 w-full rounded border border-espresso-border bg-canvas px-3 py-2 font-mono"
                />
              </label>
              <label className="block">
                <span className="font-medium text-espresso">Frequency</span>
                <select
                  value={frequency}
                  onChange={(e) => setFrequency(e.target.value)}
                  className="mt-1 w-full rounded border border-espresso-border bg-canvas px-3 py-2 font-mono"
                >
                  <option value="DAILY">DAILY</option>
                  <option value="WEEKLY">WEEKLY</option>
                  <option value="MONTHLY">MONTHLY</option>
                </select>
              </label>
              <label className="block">
                <span className="font-medium text-espresso">Min Trading Days</span>
                <input
                  type="number"
                  min={1}
                  value={minDays}
                  onChange={(e) => setMinDays(Number(e.target.value))}
                  className="mt-1 w-full rounded border border-espresso-border bg-canvas px-3 py-2 font-mono tabular-nums"
                />
              </label>
            </div>
            <label className="block">
              <span className="font-medium text-espresso">
                CSV Content (`symbol,observation_date,close_price[,open_price,high_price,low_price,volume]`)
              </span>
              <textarea
                rows={5}
                value={csvContent}
                onChange={(e) => setCsvContent(e.target.value)}
                placeholder="SPY,2024-01-02,472.65"
                className="mt-1 w-full rounded border border-espresso-border bg-canvas p-3 font-mono text-xs"
              />
            </label>
            <div className="flex justify-end">
              <button
                type="submit"
                disabled={importMut.isPending}
                className="px-4 py-2 rounded bg-sage text-panel font-headline font-semibold hover:bg-sage-deep disabled:opacity-50"
              >
                {importMut.isPending ? "Validating & Ingesting..." : "Validate & Import Dataset"}
              </button>
            </div>
          </form>
        </Card>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <Card
          className="lg:col-span-5"
          title="Registered Market Datasets"
          subtitle="Immutable SHA-256 verified price series"
          right={<Database className="w-4 h-4 text-espresso-mid" />}
        >
          {datasetsQ.isLoading ? (
            <LoadingState />
          ) : datasetsQ.error ? (
            <ErrorBanner message={(datasetsQ.error as Error).message} />
          ) : datasets.length === 0 ? (
            <EmptyState
              title="No Datasets Imported"
              description="Import a CSV dataset above or run database initialization to load the 24-month sample universe."
            />
          ) : (
            <div className="space-y-2.5">
              {datasets.map((ds) => (
                <button
                  key={ds.id}
                  type="button"
                  onClick={() => {
                    setSelectedDatasetId(ds.id);
                    setAsOfDate(ds.end_date);
                  }}
                  className={`w-full text-left p-3 rounded border transition-colors text-xs ${
                    activeDsId === ds.id
                      ? "border-sage bg-sage-soft/50"
                      : "border-espresso-border bg-canvas hover:bg-espresso-soft/50"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-headline font-bold text-espresso">{ds.name}</span>
                    <StatusBadge label={ds.status} tone={toneForStatus(ds.status)} />
                  </div>
                  <div className="font-mono text-espresso-mid mt-1 tabular-nums">
                    {ds.start_date} to {ds.end_date} | {ds.frequency}
                  </div>
                  <div className="font-mono text-[11px] text-espresso-muted mt-0.5">
                    Source: {ds.source} | SHA: {formatShortId(ds.file_checksum)}
                  </div>
                </button>
              ))}
            </div>
          )}
        </Card>

        <Card
          className="lg:col-span-7"
          title="As-Of Temporal Price Feed"
          subtitle={
            activeDs
              ? `Strictly slices observations <= ${asOfDate} (no future leakage)`
              : "Select a dataset"
          }
          right={
            <label className="flex items-center gap-2 text-xs font-mono">
              <Calendar className="w-3.5 h-3.5 text-espresso-mid" />
              <input
                type="date"
                value={asOfDate}
                onChange={(e) => setAsOfDate(e.target.value)}
                className="rounded border border-espresso-border bg-canvas px-2 py-1 text-xs font-mono"
              />
            </label>
          }
        >
          {pricesQ.isLoading ? (
            <LoadingState />
          ) : pricesQ.error ? (
            <ErrorBanner message={(pricesQ.error as Error).message} />
          ) : recentPrices.length === 0 ? (
            <EmptyState
              title="No Observations Up To Selected Date"
              description="Choose a later as-of date within the dataset's horizon."
            />
          ) : (
            <div className="overflow-x-auto max-h-80">
              <table className="w-full text-left border-collapse text-xs font-mono tabular-nums">
                <thead className="sticky top-0 bg-panel">
                  <tr className="border-b border-espresso/20 text-[11px] font-headline text-espresso uppercase">
                    <th className="py-2 pr-3">Date</th>
                    <th className="py-2 pr-3">Ticker</th>
                    <th className="py-2 pr-3 text-right">Close</th>
                    <th className="py-2 pr-3 text-right">Volume</th>
                    <th className="py-2 text-right">Quality</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-espresso-soft">
                  {recentPrices.map((p) => {
                    const asset = assetById.get(p.asset_id);
                    return (
                      <tr key={p.id} className="hover:bg-canvas">
                        <td className="py-1.5 pr-3 text-espresso-mid">{p.observation_date}</td>
                        <td className="py-1.5 pr-3 font-semibold text-espresso">
                          {asset?.symbol ?? formatShortId(p.asset_id)}
                        </td>
                        <td className="py-1.5 pr-3 text-right font-semibold">
                          {formatCurrencyPrecise(p.close_price)}
                        </td>
                        <td className="py-1.5 pr-3 text-right text-espresso-mid">
                          {p.volume ? Number(p.volume).toLocaleString() : "--"}
                        </td>
                        <td className="py-1.5 text-right">
                          <StatusBadge label={p.data_quality} tone={toneForStatus(p.data_quality)} />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>

      <Card
        title="Supported Asset Universe"
        subtitle={`${assets.length} tradeable instruments across asset classes`}
      >
        {assetsQ.isLoading ? (
          <LoadingState />
        ) : assetsQ.error ? (
          <ErrorBanner message={(assetsQ.error as Error).message} />
        ) : (
          <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-espresso/20 text-[11px] font-headline font-semibold text-espresso uppercase">
                <th className="py-2 pr-4">Symbol</th>
                <th className="py-2 pr-4">Instrument Name</th>
                <th className="py-2 pr-4">Asset Class</th>
                <th className="py-2 pr-4">Sector</th>
                <th className="py-2 pr-4">Currency</th>
                <th className="py-2 text-right">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-espresso-soft">
              {assets.map((a) => (
                <tr key={a.id} className="hover:bg-canvas">
                  <td className="py-2 pr-4 font-mono font-bold text-espresso">{a.symbol}</td>
                  <td className="py-2 pr-4 text-espresso-dark">{a.name}</td>
                  <td className="py-2 pr-4 font-mono text-espresso-mid">{a.asset_class}</td>
                  <td className="py-2 pr-4 text-espresso-mid">{a.sector ?? "--"}</td>
                  <td className="py-2 pr-4 font-mono">{a.currency}</td>
                  <td className="py-2 text-right">
                    <StatusBadge
                      label={a.is_active ? "ACTIVE" : "INACTIVE"}
                      tone={a.is_active ? "sage" : "amber"}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        )}
      </Card>
    </div>
  );
}
