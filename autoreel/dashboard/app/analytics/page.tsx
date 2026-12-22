"use client";

import { useCallback, useEffect, useState } from "react";
import { BarChart3, Loader2, RefreshCw, Sparkles } from "lucide-react";

import { SiteHeader } from "@/components/site-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import {
  fetchChannelInsights,
  fetchChannels,
  fetchWeeklyReport,
  runAnalyticsCollection,
} from "@/lib/api";
import type { Channel, ChannelInsights, GroupMetrics, WeeklyReport } from "@/lib/types";
import { useSession } from "@/lib/use-session";

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-border px-3 py-2">
      <p className="text-[11px] text-muted-foreground">{label}</p>
      <p className="mt-0.5 font-mono text-lg tabular-nums">{value}</p>
    </div>
  );
}

function Ranked({ title, groups }: { title: string; groups: GroupMetrics[] }) {
  return (
    <div>
      <p className="text-xs font-medium text-muted-foreground">{title}</p>
      {groups.length === 0 ? (
        <p className="mt-1 text-[11px] text-muted-foreground">Not enough data yet.</p>
      ) : (
        <div className="mt-1.5 space-y-1">
          {groups.slice(0, 5).map((group) => (
            <div key={group.value} className="flex items-center justify-between gap-2 text-xs">
              <span className="truncate">{group.value}</span>
              <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
                {group.score.toFixed(1)} · {group.sample_size}×
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function AnalyticsPage() {
  const { user } = useSession();
  const [report, setReport] = useState<WeeklyReport | null>(null);
  const [channels, setChannels] = useState<Channel[]>([]);
  const [selectedChannel, setSelectedChannel] = useState("");
  const [insights, setInsights] = useState<ChannelInsights | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  const load = useCallback(async () => {
    try {
      const [nextReport, nextChannels] = await Promise.all([
        fetchWeeklyReport(),
        fetchChannels(),
      ]);
      setReport(nextReport);
      setChannels(nextChannels);
      setSelectedChannel((current) => current || nextChannels[0]?.id || "");
      setError(null);
    } catch (err) {
      setError(
        err instanceof Error
          ? `${err.message} -- is the Analytics API running on :8004?`
          : "Failed to load analytics",
      );
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!selectedChannel) {
      setInsights(null);
      return;
    }
    fetchChannelInsights(selectedChannel)
      .then(setInsights)
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load insights"));
  }, [selectedChannel]);

  async function collect() {
    setPending(true);
    setNotice(null);
    try {
      await runAnalyticsCollection();
      setNotice("Snapshot collection finished.");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Collection failed");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="min-h-screen">
      <SiteHeader user={user} />

      <main className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">Analytics</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              Weekly performance digest and the per-channel learning loop the Gatherer reads.
            </p>
          </div>
          <Button variant="outline" size="sm" onClick={collect} disabled={pending}>
            {pending ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <RefreshCw className="h-3.5 w-3.5" />
            )}
            Collect snapshots
          </Button>
        </div>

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

        <section className="mt-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Metric label="Videos" value={report ? String(report.totals.videos) : "--"} />
          <Metric label="Views" value={report ? report.totals.views.toLocaleString() : "--"} />
          <Metric label="Avg CTR" value={report ? `${(report.totals.avg_ctr * 100).toFixed(2)}%` : "--"} />
          <Metric
            label="Engagement"
            value={report ? `${(report.totals.avg_engagement_rate * 100).toFixed(2)}%` : "--"}
          />
        </section>

        <div className="mt-4 grid gap-4 lg:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <BarChart3 className="h-4 w-4 text-sky-300" />
                Weekly report
              </CardTitle>
              <CardDescription>
                {report
                  ? `${new Date(report.week_start).toLocaleDateString()} - ${new Date(report.week_end).toLocaleDateString()}`
                  : "Loading report..."}
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              {report?.recommendations.length ? (
                report.recommendations.map((recommendation, index) => (
                  <p key={index} className="flex gap-2 text-xs text-muted-foreground">
                    <Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-300" />
                    {recommendation}
                  </p>
                ))
              ) : (
                <p className="text-xs text-muted-foreground">
                  Recommendations appear once there is enough performance data.
                </p>
              )}
              {report && report.channels.length > 0 ? (
                <div className="mt-2 divide-y divide-border">
                  {report.channels.map((channel) => (
                    <div key={channel.channel_id} className="flex items-center justify-between gap-2 py-1.5 text-xs">
                      <span>{channel.name}</span>
                      <span className="font-mono text-[11px] text-muted-foreground">
                        {channel.views.toLocaleString()} views · {(channel.avg_ctr * 100).toFixed(2)}% CTR
                      </span>
                    </div>
                  ))}
                </div>
              ) : null}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Top videos</CardTitle>
              <CardDescription>Ranked by views, engagement and CTR.</CardDescription>
            </CardHeader>
            <CardContent className="p-0">
              <div className="divide-y divide-border">
                {report?.top_videos.slice(0, 8).map((video) => (
                  <div key={video.video_id} className="flex items-center justify-between gap-3 px-5 py-2.5">
                    <div className="min-w-0">
                      <p className="truncate text-xs">{video.title}</p>
                      <p className="mt-0.5 text-[11px] text-muted-foreground">
                        {video.platform} · {video.views.toLocaleString()} views
                      </p>
                    </div>
                    <Badge variant="info">{video.score.toFixed(1)}</Badge>
                  </div>
                ))}
                {report && report.top_videos.length === 0 ? (
                  <p className="px-5 py-8 text-center text-xs text-muted-foreground">
                    No published videos tracked yet.
                  </p>
                ) : null}
              </div>
            </CardContent>
          </Card>
        </div>

        <Card className="mt-4">
          <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>Learning loop</CardTitle>
              <CardDescription>
                What worked on a channel -- the Gatherer and Creator consume this next.
              </CardDescription>
            </div>
            <Select
              className="h-8 w-52 text-xs"
              value={selectedChannel}
              onChange={(event) => setSelectedChannel(event.target.value)}
            >
              {channels.length === 0 ? <option value="">No channels</option> : null}
              {channels.map((channel) => (
                <option key={channel.id} value={channel.id}>
                  {channel.name}
                </option>
              ))}
            </Select>
          </CardHeader>
          <CardContent>
            {!insights ? (
              <p className="py-4 text-xs text-muted-foreground">
                Select a channel with published videos to see insights.
              </p>
            ) : (
              <div className="space-y-4">
                <div className="flex flex-wrap gap-2 text-[11px]">
                  <Badge variant="success">topic: {insights.best_topic ?? "--"}</Badge>
                  <Badge variant="info">hook: {insights.best_hook ?? "--"}</Badge>
                  <Badge>length: {insights.best_length ?? "--"}</Badge>
                  <Badge>hour: {insights.best_publish_hour ?? "--"}</Badge>
                  <Badge>sample: {insights.sample_size}</Badge>
                </div>
                <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
                  <Ranked title="Topics" groups={insights.ranked_topics} />
                  <Ranked title="Hooks" groups={insights.ranked_hooks} />
                  <Ranked title="Lengths" groups={insights.ranked_lengths} />
                  <Ranked title="Publish hours" groups={insights.ranked_publish_hours} />
                </div>
                {insights.recommendations.length > 0 ? (
                  <div className="space-y-1">
                    {insights.recommendations.map((recommendation, index) => (
                      <p key={index} className="text-xs text-muted-foreground">
                        • {recommendation}
                      </p>
                    ))}
                  </div>
                ) : null}
              </div>
            )}
          </CardContent>
        </Card>
      </main>
    </div>
  );
}
