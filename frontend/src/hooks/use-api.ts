"use client";

import { type QueryKey, useMutation, useQuery, useQueryClient, type UseQueryOptions } from "@tanstack/react-query";
import { toast } from "sonner";

import { request } from "@/lib/api";

type Query = Record<string, string | number | boolean | null | undefined>;

/** GET helper for pages that call an endpoint directly. */
export function useApiQuery<T>(
  key: QueryKey,
  path: string,
  query?: Query,
  options?: Omit<UseQueryOptions<T, Error, T, QueryKey>, "queryKey" | "queryFn">,
) {
  return useQuery<T, Error, T, QueryKey>({
    queryKey: key,
    queryFn: ({ signal }) => request<T>(path, { query, signal }),
    ...options,
  });
}

/** POST/PUT/PATCH/DELETE helper: toasts errors, optionally toasts success, refreshes the
 *  given query prefixes. */
export function useApiAction<TBody = unknown, TResult = unknown>(
  method: "POST" | "PUT" | "PATCH" | "DELETE",
  path: string | ((body: TBody) => string),
  { invalidate = [], success }: { invalidate?: QueryKey[]; success?: string | ((result: TResult) => string) } = {},
) {
  const queryClient = useQueryClient();
  return useMutation<TResult, Error, TBody>({
    mutationFn: (body: TBody) =>
      request<TResult>(typeof path === "function" ? path(body) : path, {
        method,
        body: method === "DELETE" ? undefined : (body ?? {}),
      }),
    onSuccess: (result) => {
      for (const key of invalidate) queryClient.invalidateQueries({ queryKey: key });
      if (success) toast.success(typeof success === "function" ? success(result) : success);
    },
    onError: (error) => toast.error(error.message),
  });
}
