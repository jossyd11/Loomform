import { useEffect, useState } from "react";
import { api, type Job } from "./api";

/** Loads a JSON asset once. */
export function useJson<T>(assetId: string | null | undefined): T | null {
  const [value, setValue] = useState<T | null>(null);
  useEffect(() => {
    setValue(null);
    if (!assetId) return;
    let cancelled = false;
    api.assetJson<T>(assetId).then((v) => !cancelled && setValue(v)).catch(() => undefined);
    return () => { cancelled = true; };
  }, [assetId]);
  return value;
}

/** An object URL for a downloaded file (a video, a picture), cleaned up afterwards. */
export function useBlobUrl(assetId: string | null | undefined): string | null {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    setUrl(null);
    if (!assetId) return;
    let cancelled = false;
    let made: string | null = null;
    api.assetBlob(assetId).then((b) => { if (cancelled) return; made = URL.createObjectURL(b); setUrl(made); }).catch(() => undefined);
    return () => { cancelled = true; if (made) URL.revokeObjectURL(made); };
  }, [assetId]);
  return url;
}

export interface Passport { components: { id: string; name?: string; code_license: string; weights_license: string; region_limits: string; commercial_use: boolean }[];
  runtime?: { simulated?: boolean; runner?: string; gpu_name?: string | null }; seed: number; backend: { id: string; version: string }; kind: string }

export function usePassport(job: Job | null): Passport | null {
  const a = job ? [...job.assets].reverse().find((x) => x.kind === "passport") : null;
  return useJson<Passport>(a?.id);
}
