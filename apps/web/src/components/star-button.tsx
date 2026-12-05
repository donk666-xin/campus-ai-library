"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { Star } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { api, errorMessage } from "@/lib/api";

export function StarButton({ id, count, changed }: {id: string; count: number; changed?: () => void}) {
  const { user } = useAuth();
  const [loaded, setLoaded] = useState<{ userId: string; value: {starred: boolean; star_count: number} } | null>(null);
  const state = loaded?.userId === user?.id ? loaded?.value : null;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!user || !user.permissions.includes("document.view")) return;
    let active = true;
    api<{ starred: boolean; star_count: number }>(`/documents/${id}/star`)
      .then((value) => { if (active) { setLoaded({userId: user.id, value}); setError(""); } })
      .catch((err) => { if (active) setError(errorMessage(err)); });
    return () => { active = false; };
  }, [id, user, count]);
  async function toggle() {
    if (!state || !user) return;
    setBusy(true); setError("");
    try {
      await api(`/documents/${id}/star`, { method: state.starred ? "DELETE" : "PUT" });
      setLoaded({userId: user.id, value: await api(`/documents/${id}/star`)});
      changed?.();
    } catch (err) { setError(errorMessage(err)); }
    finally { setBusy(false); }
  }
  if (!user) return <Button asChild variant="outline" size="sm"><Link href="/login"><Star size={15} />Star · {count}</Link></Button>;
  return <div><Button variant={state?.starred ? "default" : "outline"} size="sm" onClick={toggle}
    disabled={busy || !state || !user.permissions.includes("document.view")}
    aria-pressed={state?.starred ?? false} aria-label={state?.starred ? "取消 Star 收藏" : "Star 收藏"}>
    <Star size={15} fill={state?.starred ? "currentColor" : "none"} />{state?.starred ? "已收藏" : "Star 收藏"} · {state?.star_count ?? count}
  </Button>{error && <p role="alert" className="mt-2 text-xs text-destructive">{error}</p>}</div>;
}
