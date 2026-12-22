"use client";

import { type FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { KeyRound, Loader2, Route, Trash2 } from "lucide-react";

import { SiteHeader } from "@/components/site-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import {
  ApiError,
  deleteSecret,
  fetchMe,
  fetchProviderCatalog,
  fetchProviderConfigs,
  fetchSecrets,
  getToken,
  saveProviderConfig,
  saveSecret,
  validateSecret,
} from "@/lib/api";
import type { ProviderCatalog, ProviderConfig, SecretMetadata, User } from "@/lib/types";

const AGENTS = ["gatherer", "creator", "tester", "publisher", "analytics", "orchestrator"];
const CAPABILITIES = ["llm", "research", "tts", "video", "image", "vision"];

export default function ApiKeysPage() {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [catalog, setCatalog] = useState<ProviderCatalog>({});
  const [configs, setConfigs] = useState<ProviderConfig[]>([]);
  const [secrets, setSecrets] = useState<SecretMetadata[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  // Provider routing form
  const [agent, setAgent] = useState("creator");
  const [capability, setCapability] = useState("llm");
  const [primary, setPrimary] = useState("mock");
  const [fallback, setFallback] = useState("");
  const [model, setModel] = useState("");

  // API key form
  const [keyProvider, setKeyProvider] = useState("mock");
  const [keyAgent, setKeyAgent] = useState("creator");
  const [apiKey, setApiKey] = useState("");
  const [testCapability, setTestCapability] = useState("llm");
  const [checking, setChecking] = useState<string | null>(null);
  const [validation, setValidation] = useState<Record<string, string>>({});

  function handleError(err: unknown) {
    if (err instanceof ApiError && err.status === 401) {
      router.replace("/login");
      return;
    }
    setError(err instanceof Error ? err.message : "Request failed");
  }

  const reload = useCallback(async () => {
    try {
      const [nextConfigs, nextSecrets, nextCatalog] = await Promise.all([
        fetchProviderConfigs(),
        fetchSecrets(),
        fetchProviderCatalog(),
      ]);
      setConfigs(nextConfigs);
      setSecrets(nextSecrets);
      setCatalog(nextCatalog);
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

  const providersForCapability = catalog[capability] ?? [];
  const allProviders = useMemo(
    () => Array.from(new Set(Object.values(catalog).flat())).sort(),
    [catalog],
  );

  function onCapabilityChange(value: string) {
    setCapability(value);
    const options = catalog[value] ?? [];
    setPrimary(options[0] ?? "");
    setFallback("");
  }

  async function onSaveRouting(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPending(true);
    setNotice(null);
    try {
      await saveProviderConfig(agent, capability, {
        primary_provider: primary,
        fallback_provider: fallback || null,
        model,
      });
      setNotice(`Routing saved for ${agent}/${capability}.`);
      await reload();
    } catch (err) {
      handleError(err);
    } finally {
      setPending(false);
    }
  }

  async function onSaveKey(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPending(true);
    setNotice(null);
    try {
      await saveSecret(keyProvider, keyAgent, apiKey);
      setApiKey("");
      setNotice(`Key stored for ${keyProvider}/${keyAgent}.`);
      await reload();
    } catch (err) {
      handleError(err);
    } finally {
      setPending(false);
    }
  }

  async function onDelete(provider: string, ownerAgent: string) {
    if (!window.confirm(`Delete the ${provider} key for ${ownerAgent}?`)) return;
    try {
      await deleteSecret(provider, ownerAgent);
      setNotice(`Deleted ${provider}/${ownerAgent}.`);
      await reload();
    } catch (err) {
      handleError(err);
    }
  }

  async function onValidate(provider: string, ownerAgent: string) {
    const id = `${provider}:${ownerAgent}`;
    setChecking(id);
    setValidation((prev) => ({ ...prev, [id]: "Checking..." }));
    try {
      const result = await validateSecret(provider, ownerAgent, testCapability);
      setValidation((prev) => ({
        ...prev,
        [id]: result.valid ? "Key is valid" : (result.error ?? "Key rejected"),
      }));
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/login");
        return;
      }
      setValidation((prev) => ({
        ...prev,
        [id]: err instanceof Error ? err.message : "Check failed",
      }));
    } finally {
      setChecking(null);
    }
  }

  return (
    <div className="min-h-screen">
      <SiteHeader user={user} />

      <main className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
        <h1 className="text-2xl font-semibold tracking-tight">API keys &amp; provider routing</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Keys are AES-GCM encrypted at rest and never returned to this page. Each agent
          gets a primary and a fallback provider per capability.
        </p>

        {error ? (
          <div
            role="alert"
            className="mt-4 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300"
          >
            {error}
          </div>
        ) : null}
        {notice ? (
          <div className="mt-4 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-300">
            {notice}
          </div>
        ) : null}

        <div className="mt-6 grid gap-4 lg:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Route className="h-4 w-4 text-sky-300" />
                Provider routing
              </CardTitle>
              <CardDescription>
                Primary is used first; the fallback is tried when it fails.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-5">
              <form onSubmit={onSaveRouting} className="space-y-3">
                <div className="grid gap-3 sm:grid-cols-2">
                  <label className="block space-y-1.5">
                    <span className="text-xs text-muted-foreground">Agent</span>
                    <Select value={agent} onChange={(event) => setAgent(event.target.value)}>
                      {AGENTS.map((value) => (
                        <option key={value} value={value}>
                          {value}
                        </option>
                      ))}
                    </Select>
                  </label>
                  <label className="block space-y-1.5">
                    <span className="text-xs text-muted-foreground">Capability</span>
                    <Select
                      value={capability}
                      onChange={(event) => onCapabilityChange(event.target.value)}
                    >
                      {CAPABILITIES.map((value) => (
                        <option key={value} value={value}>
                          {value}
                        </option>
                      ))}
                    </Select>
                  </label>
                  <label className="block space-y-1.5">
                    <span className="text-xs text-muted-foreground">Primary</span>
                    <Select value={primary} onChange={(event) => setPrimary(event.target.value)}>
                      {providersForCapability.map((value) => (
                        <option key={value} value={value}>
                          {value}
                        </option>
                      ))}
                    </Select>
                  </label>
                  <label className="block space-y-1.5">
                    <span className="text-xs text-muted-foreground">Fallback (optional)</span>
                    <Select value={fallback} onChange={(event) => setFallback(event.target.value)}>
                      <option value="">none</option>
                      {providersForCapability.map((value) => (
                        <option key={value} value={value}>
                          {value}
                        </option>
                      ))}
                    </Select>
                  </label>
                </div>
                <label className="block space-y-1.5">
                  <span className="text-xs text-muted-foreground">Model (optional)</span>
                  <Input
                    value={model}
                    onChange={(event) => setModel(event.target.value)}
                    placeholder="e.g. gpt-4o-mini"
                  />
                </label>
                <Button type="submit" size="sm" disabled={pending || !primary}>
                  {pending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
                  Save routing
                </Button>
              </form>

              <div className="space-y-1">
                <p className="text-xs font-medium text-muted-foreground">Configured</p>
                {configs.length === 0 ? (
                  <p className="py-2 text-xs text-muted-foreground">No routing configured yet.</p>
                ) : (
                  <div className="divide-y divide-border">
                    {configs.map((config) => (
                      <div
                        key={config.id}
                        className="flex flex-wrap items-center justify-between gap-2 py-2 text-xs"
                      >
                        <div>
                          <span className="font-medium">{config.agent}</span>
                          <span className="text-muted-foreground"> / {config.capability}</span>
                          {config.model ? (
                            <span className="ml-2 font-mono text-[11px] text-muted-foreground">
                              {config.model}
                            </span>
                          ) : null}
                        </div>
                        <div className="flex items-center gap-1.5">
                          <Badge variant="info">{config.primary_provider}</Badge>
                          {config.fallback_provider ? (
                            <>
                              <span className="text-muted-foreground">→</span>
                              <Badge>{config.fallback_provider}</Badge>
                            </>
                          ) : null}
                        </div>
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
                <KeyRound className="h-4 w-4 text-amber-300" />
                API keys
              </CardTitle>
              <CardDescription>
                Stored per provider and owning agent. Test decrypts the key and calls the
                provider&apos;s validation endpoint.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-5">
              <form onSubmit={onSaveKey} className="space-y-3">
                <div className="grid gap-3 sm:grid-cols-2">
                  <label className="block space-y-1.5">
                    <span className="text-xs text-muted-foreground">Provider</span>
                    <Select
                      value={keyProvider}
                      onChange={(event) => setKeyProvider(event.target.value)}
                    >
                      {allProviders.map((value) => (
                        <option key={value} value={value}>
                          {value}
                        </option>
                      ))}
                    </Select>
                  </label>
                  <label className="block space-y-1.5">
                    <span className="text-xs text-muted-foreground">Owning agent</span>
                    <Select value={keyAgent} onChange={(event) => setKeyAgent(event.target.value)}>
                      {AGENTS.map((value) => (
                        <option key={value} value={value}>
                          {value}
                        </option>
                      ))}
                    </Select>
                  </label>
                </div>
                <label className="block space-y-1.5">
                  <span className="text-xs text-muted-foreground">API key</span>
                  <Input
                    type="password"
                    value={apiKey}
                    onChange={(event) => setApiKey(event.target.value)}
                    placeholder="sk-..."
                    autoComplete="off"
                    required
                  />
                </label>
                <Button type="submit" size="sm" disabled={pending || !apiKey}>
                  {pending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
                  Store key
                </Button>
              </form>

              <div className="space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <p className="text-xs font-medium text-muted-foreground">Stored</p>
                  <label className="flex items-center gap-2 text-[11px] text-muted-foreground">
                    Test as
                    <Select
                      className="h-7 w-28 text-xs"
                      value={testCapability}
                      onChange={(event) => setTestCapability(event.target.value)}
                    >
                      {CAPABILITIES.map((value) => (
                        <option key={value} value={value}>
                          {value}
                        </option>
                      ))}
                    </Select>
                  </label>
                </div>
                {secrets.length === 0 ? (
                  <p className="py-2 text-xs text-muted-foreground">No keys stored yet.</p>
                ) : (
                  <div className="divide-y divide-border">
                    {secrets.map((secret) => {
                      const id = `${secret.provider}:${secret.owner_agent}`;
                      return (
                        <div
                          key={id}
                          className="flex flex-wrap items-center justify-between gap-2 py-2 text-xs"
                        >
                          <div>
                            <div className="flex items-center gap-2">
                              <Badge variant="info">{secret.provider}</Badge>
                              <span className="text-muted-foreground">{secret.owner_agent}</span>
                              <span className="text-muted-foreground">v{secret.key_version}</span>
                            </div>
                            <p className="mt-1 text-[11px] text-muted-foreground">
                              {secret.rotated_at
                                ? `Rotated ${new Date(secret.rotated_at).toLocaleString()}`
                                : `Added ${new Date(secret.created_at).toLocaleString()}`}
                            </p>
                            {validation[id] ? (
                              <p className="mt-1 text-[11px] text-amber-300">{validation[id]}</p>
                            ) : null}
                          </div>
                          <div className="flex items-center gap-1.5">
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => onValidate(secret.provider, secret.owner_agent)}
                              disabled={checking === id}
                            >
                              {checking === id ? (
                                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                              ) : null}
                              Test
                            </Button>
                            <Button
                              variant="ghost"
                              size="sm"
                              aria-label={`Delete ${secret.provider} key`}
                              onClick={() => onDelete(secret.provider, secret.owner_agent)}
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </Button>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </CardContent>
          </Card>
        </div>
      </main>
    </div>
  );
}
