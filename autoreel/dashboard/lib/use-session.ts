"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { fetchMe, getToken } from "@/lib/api";
import type { User } from "@/lib/types";

/** Redirects to /login without a token and resolves the current user. */
export function useSession() {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);

  useEffect(() => {
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    fetchMe()
      .then(setUser)
      .catch(() => router.replace("/login"));
  }, [router]);

  return { user, router };
}
