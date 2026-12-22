"use client";

import { type FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Clapperboard, Loader2, Lock, Mail } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ApiError, getToken, login, setToken } from "@/lib/api";

const CAPABILITIES = ["Research", "Video", "QA + compliance", "Browser publishing"];

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  useEffect(() => {
    if (getToken()) router.replace("/overview");
  }, [router]);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPending(true);
    setError(null);
    try {
      const result = await login(email, password);
      setToken(result.access_token);
      router.replace("/overview");
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Unable to reach the orchestrator. Is the API running?",
      );
      setPending(false);
    }
  }

  return (
    <main className="relative flex min-h-screen items-center justify-center overflow-hidden px-4 py-12">
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_top,rgba(245,158,11,0.14),transparent_55%)]"
      />
      <div className="relative grid w-full max-w-5xl gap-10 lg:grid-cols-[1.1fr_1fr] lg:items-center">
        <section className="hidden lg:block">
          <div className="flex items-center gap-3">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent text-accent-foreground">
              <Clapperboard className="h-5 w-5" />
            </span>
            <span className="text-xl font-semibold tracking-tight">AutoReel</span>
          </div>
          <h1 className="mt-10 text-4xl font-semibold leading-tight tracking-tight">
            Your automated
            <br />
            content studio.
          </h1>
          <p className="mt-4 max-w-md text-sm leading-relaxed text-muted-foreground">
            Gatherer researches. Creator produces. Tester gates. Publisher posts. The
            Orchestrator keeps every job moving -- and audited.
          </p>
          <div className="mt-8 flex flex-wrap gap-2">
            {CAPABILITIES.map((capability) => (
              <Badge key={capability} variant="default">
                {capability}
              </Badge>
            ))}
          </div>
        </section>

        <section className="w-full rounded-2xl border border-border bg-muted/30 p-6 shadow-2xl backdrop-blur sm:p-8">
          <div className="mb-8 flex items-center gap-3 lg:hidden">
            <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-accent text-accent-foreground">
              <Clapperboard className="h-4 w-4" />
            </span>
            <span className="text-base font-semibold tracking-tight">AutoReel</span>
          </div>

          <h2 className="text-lg font-semibold">Sign in</h2>
          <p className="mt-1 text-xs text-muted-foreground">
            Use the owner account seeded by the orchestrator.
          </p>

          <form onSubmit={onSubmit} className="mt-6 space-y-4">
            <label className="block space-y-1.5">
              <span className="text-xs font-medium text-muted-foreground">Email</span>
              <div className="relative">
                <Mail className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                <Input
                  className="pl-9"
                  type="email"
                  autoComplete="email"
                  required
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  placeholder="owner@autoreel.local"
                />
              </div>
            </label>

            <label className="block space-y-1.5">
              <span className="text-xs font-medium text-muted-foreground">Password</span>
              <div className="relative">
                <Lock className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                <Input
                  className="pl-9"
                  type="password"
                  autoComplete="current-password"
                  required
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  placeholder="••••••••••"
                />
              </div>
            </label>

            {error ? (
              <div
                role="alert"
                className="rounded-md border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-300"
              >
                {error}
              </div>
            ) : null}

            <Button type="submit" className="w-full" disabled={pending}>
              {pending ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Signing in...
                </>
              ) : (
                "Sign in"
              )}
            </Button>
          </form>

          <p className="mt-6 text-[11px] leading-relaxed text-muted-foreground">
            AutoReel controls real social accounts through a browser. Use a test account
            first and keep daily caps low.
          </p>
        </section>
      </div>
    </main>
  );
}
