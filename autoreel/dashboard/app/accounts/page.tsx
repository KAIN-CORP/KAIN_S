"use client";

import { type FormEvent, useCallback, useEffect, useState } from "react";
import { Link2, Plus, Trash2 } from "lucide-react";

import { SiteHeader } from "@/components/site-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import {
  ApiError,
  createAccount,
  deleteAccount,
  fetchAccounts,
  fetchChannels,
  updateAccount,
} from "@/lib/api";
import type { Channel, ConnectedAccount } from "@/lib/types";
import { useSession } from "@/lib/use-session";

const PLATFORMS = ["youtube", "instagram"];
const LOGIN_STATUSES = ["unknown", "logged_in", "logged_out", "expired", "captcha"];

function statusVariant(status: string): "success" | "warning" | "danger" | "default" {
  if (status === "logged_in") return "success";
  if (status === "captcha" || status === "expired") return "danger";
  if (status === "logged_out") return "warning";
  return "default";
}

export default function AccountsPage() {
  const { user, router } = useSession();
  const [accounts, setAccounts] = useState<ConnectedAccount[]>([]);
  const [channels, setChannels] = useState<Channel[]>([]);
  const [platform, setPlatform] = useState("youtube");
  const [profileRef, setProfileRef] = useState("");
  const [channelId, setChannelId] = useState("");
  const [error, setError] = useState<string | null>(null);

  function fail(err: unknown) {
    if (err instanceof ApiError && err.status === 401) {
      router.replace("/login");
      return;
    }
    setError(err instanceof Error ? err.message : "Request failed");
  }

  const load = useCallback(async () => {
    try {
      const [nextAccounts, nextChannels] = await Promise.all([fetchAccounts(), fetchChannels()]);
      setAccounts(nextAccounts);
      setChannels(nextChannels);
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
    try {
      await createAccount({
        platform,
        profile_ref: profileRef,
        channel_id: channelId || null,
      });
      setProfileRef("");
      await load();
    } catch (err) {
      fail(err);
    }
  }

  async function onStatus(account: ConnectedAccount, loginStatus: string) {
    try {
      await updateAccount(account.id, { login_status: loginStatus });
      await load();
    } catch (err) {
      fail(err);
    }
  }

  async function onDelete(account: ConnectedAccount) {
    if (!window.confirm(`Remove ${account.platform} account ${account.profile_ref}?`)) return;
    try {
      await deleteAccount(account.id);
      await load();
    } catch (err) {
      fail(err);
    }
  }

  return (
    <div className="min-h-screen">
      <SiteHeader user={user} />

      <main className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
        <h1 className="text-2xl font-semibold tracking-tight">Connected accounts</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Profile references and login state for the Publisher. Cookies stay in the browser
          profile on disk, never in this database.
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
              Register an account
            </CardTitle>
            <CardDescription>
              After registering, log in manually once inside the Publisher profile.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={onCreate} className="grid gap-3 sm:grid-cols-[120px_1fr_1fr_auto] sm:items-end">
              <label className="block space-y-1.5">
                <span className="text-xs text-muted-foreground">Platform</span>
                <Select value={platform} onChange={(event) => setPlatform(event.target.value)}>
                  {PLATFORMS.map((value) => (
                    <option key={value} value={value}>
                      {value}
                    </option>
                  ))}
                </Select>
              </label>
              <label className="block space-y-1.5">
                <span className="text-xs text-muted-foreground">Profile reference</span>
                <Input
                  value={profileRef}
                  onChange={(event) => setProfileRef(event.target.value)}
                  placeholder="e.g. youtube-main"
                  required
                />
              </label>
              <label className="block space-y-1.5">
                <span className="text-xs text-muted-foreground">Channel (optional)</span>
                <Select value={channelId} onChange={(event) => setChannelId(event.target.value)}>
                  <option value="">unassigned</option>
                  {channels.map((channel) => (
                    <option key={channel.id} value={channel.id}>
                      {channel.name}
                    </option>
                  ))}
                </Select>
              </label>
              <Button type="submit" disabled={!profileRef}>
                <Plus className="h-4 w-4" />
                Add
              </Button>
            </form>
          </CardContent>
        </Card>

        <Card className="mt-4">
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle className="flex items-center gap-2">
              <Link2 className="h-4 w-4 text-sky-300" />
              Registered accounts
            </CardTitle>
            <Badge>{accounts.length}</Badge>
          </CardHeader>
          <CardContent className="p-0">
            {accounts.length === 0 ? (
              <p className="px-5 py-8 text-center text-xs text-muted-foreground">
                No accounts yet. Add one above, then log in once in its browser profile.
              </p>
            ) : (
              <div className="divide-y divide-border">
                {accounts.map((account) => (
                  <div
                    key={account.id}
                    className="flex flex-wrap items-center justify-between gap-3 px-5 py-3"
                  >
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <p className="text-sm font-medium">{account.profile_ref}</p>
                        <Badge variant="info">{account.platform}</Badge>
                        <Badge variant={statusVariant(account.login_status)}>
                          {account.login_status}
                        </Badge>
                      </div>
                      <p className="mt-0.5 text-[11px] text-muted-foreground">
                        {account.channel_id
                          ? channels.find((channel) => channel.id === account.channel_id)?.name ??
                            account.channel_id.slice(0, 8)
                          : "unassigned"}
                        {account.last_checked_at
                          ? ` · checked ${new Date(account.last_checked_at).toLocaleString()}`
                          : ""}
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <Select
                        className="h-8 w-32 text-xs"
                        value={account.login_status}
                        onChange={(event) => onStatus(account, event.target.value)}
                      >
                        {LOGIN_STATUSES.map((value) => (
                          <option key={value} value={value}>
                            {value}
                          </option>
                        ))}
                      </Select>
                      <Button
                        variant="ghost"
                        size="sm"
                        aria-label="Delete account"
                        onClick={() => onDelete(account)}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    </div>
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
