"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";

import { useHydrated } from "@/hooks/use-hydrated";
import { api, ApiError } from "@/lib/api";
import type { Role } from "@/types/api";

export const ME_KEY = ["auth", "me"] as const;

export function useCurrentUser() {
  return useQuery({
    queryKey: ME_KEY,
    queryFn: ({ signal }) => api.me(signal),
    retry: (count, error) => !(error instanceof ApiError && error.status === 401) && count < 2,
    staleTime: 5 * 60_000,
  });
}

/** The signed-in user's role, or "" until hydration finishes. Role-gated controls use
 *  this so the first client render matches the server HTML (which has no user). */
export function useRole(): Role | "" {
  const user = useCurrentUser();
  const hydrated = useHydrated();
  return hydrated ? (user.data?.role ?? "") : "";
}

export function useLogin() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ email, password }: { email: string; password: string }) =>
      api.login(email, password),
    onSuccess: (data) => {
      queryClient.clear();
      queryClient.setQueryData(ME_KEY, data.user);
    },
  });
}

export function useLogout() {
  const queryClient = useQueryClient();
  const router = useRouter();
  return useMutation({
    mutationFn: api.logout,
    onSettled: () => {
      queryClient.clear();
      router.replace("/login");
    },
  });
}

const CAN_MANAGE_ASSETS: Role[] = ["administrator", "operations_manager"];
export const canManageAssets = (role: Role | undefined) =>
  !!role && CAN_MANAGE_ASSETS.includes(role);
