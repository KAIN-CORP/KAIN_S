"use client";

import { type FormEvent, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Bell, Gauge, Loader2, Power, Radio, Trash2 } from "lucide-react";

import { SiteHeader } from "@/components/site-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import {
  acknowledgeAlert,
  ApiError,
  deleteBudgetLimit,
  fetchAlerts,
  fetchBudgetLimits,
  fetchChannels,
  fetchKillSwitch,
  fetchMe,
  getToken,
  saveBudgetLimit,
  setKillSwitch,
  updateChannel,
} from "@/lib/api";
import type { AlertEvent, BudgetLimit, Channel, KillSwitchState, User } from "@/lib/types";
import { cn } from "@/lib/utils";

const AGENTS = ["gatherer", "creator", "tester", "publisher", "analytics", "orchestrator"];

export default function SettingsPage() {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [kill, setKill] = useState<KillSwitchState | null>(null);
  const [limits, setLimits] = useState<BudgetLimit[]>([]);
  const [alerts, setAlerts] = useState<AlertEvent[]>([]);
  const [channels, setChannels] = useState<Channel[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  const [reason, setReason] = useState("");
  const [scopeType, setScopeType] = useState("global");
  const [scopeId, setScopeId] = useState("global");
  const [dailyLimit, setDailyLimit] = useState("10");
  const [warnRatio, setWarnRatio] = useState("0.8");
  const [hardStop, setHardStop] = useState(true);

  function handleError(err: unknown) {
    if (err instanceof ApiError && err.status === 401) {
      router.replace("/login");
      return;
    }
    setError(err instanceof Error ? err.message : "Request failed");
  }

  const reload = useCallback(async () => {
    try {
      const [nextKill, nextLimits, nextAlerts, nextChannels] = await Promise.all([
        fetchKillSwitch(),
        fetchBudgetLimits(),
        fetchAlerts(),
        fetchChannels(),
      ]);
      setKill(nextKill);
      setLimits(nextLimits);
      setAlerts(nextAlerts);
      setChannels(nextChannels);
      setError(null);
    } catch (err) {
      handleError(err);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [router]);

  useEffect(() => {
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    fetchMe()
      .then(setUser)
      .catch(() => router.replace("/login"));
    void reload();
  }, [reload, router]);

  function onScopeChange(value: string) {
    setScopeType(value);
    if (value === "global") setScopeId("global");
    else if (value === "agent") setScopeId("creator");
    else setScopeId(channels[0]?.id ?? "");
  }

  async function onToggleKillSwitch() {
    if (!kill) return;
    setPending(true);
    try {
      const next = await setKillSwitch(
        !kill.engaged,
        reason || (kill.engaged ? "Released from dashboard" : "Engaged from dashboard"),
      );
      setKill(next);
      setReason("");
      setNotice(next.engaged ? "Kill switch engaged. New work is blocked." : "Kill switch released.");
      await reload();
    } catch (err) {
      handleError(err);
    } finally {
      setPending(false);
    }
  }

  async function onSaveBudget(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPending(true);
    setNotice(null);
    try {
      await saveBudgetLimit({
        scope_type: scopeType,
        scope_id: scopeId,
        daily_limit: dailyLimit,
        warn_ratio: Number(warnRatio),
        hard_stop: hardStop,
      });
      setNotice(`Budget saved for ${scopeType}:${scopeId}.`);
      await reload();
    } catch (err) {
      handleError(err);
    } finally {
      setPending(false);
    }
  }

  async function onDeleteBudget(limit: BudgetLimit) {
    try {
      await deleteBudgetLimit(limit.scope_type, limit.scope_id);
      await reload();
    } catch (err) {
      handleError(err);
    }
  }

  async function onToggleChannel(channel: Channel) {
    try {
      await updateChannel(channel.id, { is_active: !channel.is_active });
      await reload();
    } catch (err) {
      handleError(err);
    }
  }

  async function onAck(alert: AlertEvent) {
    try {
      await acknowledgeAlert(alert.id);
      await reload();
    } catch (err) {
      handleError(err);
    }
  }

  return (
    <div className="min-h-screen">
      <SiteHeader user={user} />

      <main className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
        <h1 className="text-2xl font-semibold tracking-tight">Control plane</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Global stop, daily budgets, alerts and channel pause -- all audited.
        </p>

        {error ? (
          <div role="alert" className="mt-4 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">
            {error}
          </div>
        ) : null}
        {notice ? (
          <div className="mt-4 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-300">
            {notice}
          </div>
        ) : null}

        <div className="mt-6 grid gap-4 lg:grid-cols-2">
          <Card className={cn("lg:col-span-2", kill?.engaged && "border-red-500/40")}>
            <CardHeader className="flex-row items-center justify-between">
              <CardTitle className="flex items-center gap-2">
                <Power className="h-4 w-4 text-red-300" />
                Kill switch
              </CardTitle>
              <Badge variant={kill?.engaged ? "danger" : "success"}>
                {kill?.engaged ? "ENGAGED" : "Released"}
              </Badge>
            </CardHeader>
            <CardContent className="space-y-3">
              <p className="text-xs text-muted-foreground">
                Blocks scheduler dispatch and periodic agent ticks. In-flight jobs finish;
                nothing new starts. Per-channel pause is below.
              </p>
              <div className="flex flex-col gap-2 sm:flex-row">
                <Input
                  value={reason}
                  onChange={(event) => setReason(event.target.value)}
                  placeholder="Reason (optional)"
                />
                <Button
                  variant={kill?.engaged ? "outline" : "destructive"}
                  onClick={onToggleKillSwitch}
                  disabled={pending || !kill}
                >
                  {pending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Power className="h-4 w-4" />}
                  {kill?.engaged ? "Release" : "Engage"} kill switch
                </Button>
              </div>
              {kill?.updated_at ? (
                <p className="text-[11px] text-muted-foreground">
                  Last change {new Date(kill.updated_at).toLocaleString()}
                </p>
              ) : null}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Gauge className="h-4 w-4 text-amber-300" />
                Daily budgets
              </CardTitle>
              <CardDescription>
                Most specific scope wins: channel, then agent, then global.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <form onSubmit={onSaveBudget} className="space-y-3">
                <div className="grid gap-3 sm:grid-cols-2">
                  <label className="block space-y-1.5">
                    <span className="text-xs text-muted-foreground">Scope</span>
                    <Select value={scopeType} onChange={(event) => onScopeChange(event.target.value)}>
                      <option value="global">global</option>
                      <option value="agent">agent</option>
                      <option value="channel">channel</option>
                    </Select>
                  </label>
                  <label className="block space-y-1.5">
                    <span className="text-xs text-muted-foreground">Target</span>
                    {scopeType === "global" ? (
                      <Input value="global" disabled />
                    ) : scopeType === "agent" ? (
                      <Select value={scopeId} onChange={(event) => setScopeId(event.target.value)}>
                        {AGENTS.map((agent) => (
                          <option key={agent} value={agent}>
                            {agent}
                          </option>
                        ))}
                      </Select>
                    ) : (
                      <Select value={scopeId} onChange={(event) => setScopeId(event.target.value)}>
                        {channels.length === 0 ? <option value="">No channels</option> : null}
                        {channels.map((channel) => (
                          <option key={channel.id} value={channel.id}>
                            {channel.name}
                          </option>
                        ))}
                      </Select>
                    )}
                  </label>
                  <label className="block space-y-1.5">
                    <span className="text-xs text-muted-foreground">Daily limit (USD)</span>
                    <Input
                      type="number"
                      min="0.01"
                      step="0.01"
                      value={dailyLimit}
                      onChange={(event) => setDailyLimit(event.target.value)}
                      required
                    />
                  </label>
                  <label className="block space-y-1.5">
                    <span className="text-xs text-muted-foreground">Warn ratio (0-1)</span>
                    <Input
                      type="number"
                      min="0.1"
                      max="1"
                      step="0.05"
                      value={warnRatio}
                      onChange={(event) => setWarnRatio(event.target.value)}
                      required
                    />
                  </label>
                </div>
                <label className="flex items-center gap-2 text-xs text-muted-foreground">
                  <input
                    type="checkbox"
                    checked={hardStop}
                    onChange={(event) => setHardStop(event.target.checked)}
                    className="h-3.5 w-3.5 accent-amber-500"
                  />
                  Hard stop at 100% (blocks dispatch)
                </label>
                <Button type="submit" size="sm" disabled={pending || !scopeId}>
                  {pending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
                  Save budget
                </Button>
              </form>

              <div className="space-y-1">
                {limits.length === 0 ? (
                  <p className="py-2 text-xs text-muted-foreground">No budget limits configured.</p>
                ) : (
                  <div className="divide-y divide-border">
                    {limits.map((limit) => (
                      <div key={limit.id} className="flex items-center justify-between gap-2 py-2 text-xs">
                        <div>
                          <span className="font-medium">{limit.scope_type}</span>
                          <span className="text-muted-foreground"> / {limit.scope_id}</span>
                          <p className="mt-0.5 text-[11px] text-muted-foreground">
                            ${Number(limit.daily_limit).toFixed(2)}/day · warn at{" "}
                            {(limit.warn_ratio * 100).toFixed(0)}% ·{" "}
                            {limit.hard_stop ? "hard stop" : "soft"}
                          </p>
                        </div>
                        <Button
                          variant="ghost"
                          size="sm"
                          aria-label="Delete budget"
                          onClick={() => onDeleteBudget(limit)}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Radio className="h-4 w-4 text-sky-300" />
                Channels
              </CardTitle>
              <CardDescription>Pause one channel without stopping the others.</CardDescription>
            </CardHeader>
            <CardContent>
              {channels.length === 0 ? (
                <p className="text-xs text-muted-foreground">No channels yet.</p>
              ) : (
                <div className="divide-y divide-border">
                  {channels.map((channel) => (
                    <div key={channel.id} className="flex items-center justify-between gap-2 py-2 text-xs">
                      <div>
                        <p className="font-medium">{channel.name}</p>
                        <p className="mt-0.5 text-[11px] text-muted-foreground">
                          {channel.niche} · quota {channel.daily_quota}/day
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        <Badge variant={channel.is_active ? "success" : "warning"}>
                          {channel.is_active ? "active" : "paused"}
                        </Badge>
                        <Button variant="outline" size="sm" onClick={() => onToggleChannel(channel)}>
                          {channel.is_active ? "Pause" : "Resume"}
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          <Card className="lg:col-span-2">
            <CardHeader className="flex-row items-center justify-between">
              <CardTitle className="flex items-center gap-2">
                <Bell className="h-4 w-4 text-violet-300" />
                Alerts
              </CardTitle>
              <Badge variant="warning">
                {alerts.filter((alert) => !alert.acknowledged_at).length} unacknowledged
              </Badge>
            </CardHeader>
            <CardContent>
              {alerts.length === 0 ? (
                <p className="py-4 text-center text-xs text-muted-foreground">
                  No alerts. Budget thresholds, stuck jobs and agent failures land here.
                </p>
              ) : (
                <div className="divide-y divide-border">
                  {alerts.slice(0, 30).map((alert) => (
                    <div key={alert.id} className="flex flex-wrap items-start justify-between gap-3 py-2.5">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <Badge
                            variant={
                              alert.severity === "critical"
                                ? "danger"
                                : alert.severity === "warning"
                                  ? "warning"
                                  : "info"
                            }
                          >
                            {alert.severity}
                          </Badge>
                          <span className="text-xs font-medium">{alert.code}</span>
                          <span className="text-[11px] text-muted-foreground">
                            {new Date(alert.created_at).toLocaleString()}
                          </span>
                          {alert.delivered_at ? <Badge variant="success">delivered</Badge> : null}
                        </div>
                        <p className="mt-1 text-xs text-muted-foreground">{alert.message}</p>
                      </div>
                      {alert.acknowledged_at ? (
                        <Badge>Acknowledged</Badge>
                      ) : (
                        <Button variant="outline" size="sm" onClick={() => onAck(alert)}>
                          Acknowledge
                        </Button>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      </main>
    </div>
  );
}
