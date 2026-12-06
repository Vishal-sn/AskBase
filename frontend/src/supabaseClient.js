import { createClient } from "@supabase/supabase-js";

const API_BASE = (import.meta.env.VITE_API_URL || "").replace(/\/$/, "");
export const apiUrl = (path) => `${API_BASE}${path}`;

let clientPromise = null;

export async function getSupabaseClient() {
  if (clientPromise) return clientPromise;

  clientPromise = (async () => {
    const envUrl = import.meta.env.VITE_SUPABASE_URL;
    const envAnonKey = import.meta.env.VITE_SUPABASE_ANON_KEY;

    if (envUrl && envAnonKey) {
      return createClient(envUrl, envAnonKey);
    }

    const res = await fetch(apiUrl("/api/auth/config"));
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || "Failed to load Supabase auth configuration.");
    }
    return createClient(data.supabaseUrl, data.supabaseAnonKey);
  })().catch((err) => {
    clientPromise = null;
    throw err;
  });

  return clientPromise;
}
