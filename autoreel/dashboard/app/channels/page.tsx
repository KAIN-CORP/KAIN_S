"use client";

import { type FormEvent, useCallback, useEffect, useState } from "react";
import { Pause, Play, Plus, Radio } from "lucide-react";

import { SiteHeader } from "@/components/site-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ApiError, createChannel, fetchChannels, updateChannel } from "@/lib/api";
import type { Channel } from "@/lib/types";
import { useSession } from "@/lib/use-session";

export default function ChannelsPage() {
  const { user, router } = useSession();
  const [channels, setChannels] = useState<Channel[]>([]);
  const [name, setName] = useState("");
  const [niche, setNiche] = useState("");
  const [quota, setQuota] = useState("1");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  function fail(err: unknown) {
    if (err instanceof ApiError && err.status === 401) {
      router.replace("/login");
      return;
    }
    setError(err instanceof Error ? err.message : "Request failed");
  }

  const load = useCallback(async () => {
    try {
      setChannels(await fetchChannels());
      setError(null);
    } catch (err) {
      fail(err);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [router]);

  useEffect(() => {
    void load();
  }, [load]);

  async function onCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPending(true);
    try {
      await createChannel({
        name,
        niche,
        daily_quota: Math.max(1, Number(quota) || 1),
      });
      setName("");
      setNiche("");
      setQuota("1");
      await load();
    } catch (err) {
      fail(err);
    } finally {
      setPending(false);
    }
  }

  async function onToggle(channel: Channel) {
    try {
      await updateChannel(channel.id, { is_active: !channel.is_active });
      await load();
    } catch (err) {
      fail(err);
    }
  }

  return (
    <div className="min-h-screen">
      <SiteHeader user={user} />

      <main className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
        <h1 className="text-2xl font-semibold tracking-tight">Channels</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Each channel has its own niche, voice, schedule, quota and provider routing.
        </p>

        {error ? (
          <div role="alert" className="mt-4 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">
            {error}
          </div>
        ) : null}

        <Card className="mt-6">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Plus className="h-4 w-4 text-emerald-300" />
              New channel
            </CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={onCreate} className="grid gap-3 sm:grid-cols-[1fr_1fr_120px_auto] sm:items-end">
              <label className="block space-y-1.5">
                <span className="text-xs text-muted-foreground">Name</span>
                <Input value={name} onChange={(event) => setName(event.target.value)} required />
              </label>
              <label className="block space-y-1.5">
                <span className="text-xs text-muted-foreground">Niche</span>
                <Input value={niche} onChange={(event) => setNiche(event.target.value)} required />
              </label>
              <label className="block space-y-1.5">
                <span className="text-xs text-muted-foreground">Daily quota</span>
                <Input
                  type="number"
                  min="1"
                  value={quota}
                  onChange={(event) => setQuota(event.target.value)}
                />
              </label>
              <Button type="submit" disabled={pending || !name || !niche}>
                <Plus className="h-4 w-4" />
                Add channel
              </Button>
            </form>
          </CardContent>
        </Card>

        <Card className="mt-4">
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle className="flex items-center gap-2">
              <Radio className="h-4 w-4 text-sky-300" />
              All channels
            </CardTitle>
            <Badge>{channels.length}</Badge>
          </CardHeader>
          <CardContent className="p-0">
            {channels.length === 0 ? (
              <p className="px-5 py-8 text-center text-xs text-muted-foreground">
                No channels yet. Create one above to start the pipeline.
              </p>
            ) : (
              <div className="divide-y divide-border">
                {channels.map((channel) => (
                  <div
                    key={channel.id}
                    className="flex flex-wrap items-center justify-between gap-3 px-5 py-3"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <p className="text-sm font-medium">{channel.name}</p>
                        <Badge variant={channel.is_active ? "success" : "warning"}>
                          {channel.is_active ? "active" : "paused"}
                        </Badge>
                      </div>
                      <p className="mt-0.5 text-[11px] text-muted-foreground">
                        {channel.niche} · {channel.language.toUpperCase()} · quota{" "}
                        {channel.daily_quota}/day ·{" "}
                        {channel.platform_targets.join(", ") || "no platform targets"}
                      </p>
                    </div>
                    <Button variant="outline" size="sm" onClick={() => onToggle(channel)}>
                      {channel.is_active ? (
                        <>
                          <Pause className="h-3.5 w-3.5" /> Pause
                        </>
                      ) : (
                        <>
                          <Play className="h-3.5 w-3.5" /> Resume
                        </>
                      )}
                    </Button>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </main>
    </div>
  );
}
