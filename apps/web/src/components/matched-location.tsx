"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { api, errorMessage } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";

type Location = {title: string; page_number: number | null; text: string};
export function MatchedLocation({ id, chunkId, fileType }: {id: string; chunkId: string; fileType: string}) {
  const { user } = useAuth();
  const [location, setLocation] = useState<Location | null>(null);
  const [error, setError] = useState("");
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!user) return;
    let active = true;
    api<Location>(`/documents/${id}/location/${encodeURIComponent(chunkId)}`)
      .then((value) => { if (active) { setLocation(value); setError(""); } })
      .catch((err) => { if (active) setError(errorMessage(err)); });
    return () => { active = false; };
  }, [id, chunkId, user]);
  useEffect(() => { if (location) ref.current?.scrollIntoView({block: "start"}); }, [location]);
  return <section ref={ref} id="matched-content" className="panel mt-7 scroll-mt-6 p-6">
    <h2 className="font-semibold">正文命中定位{location?.page_number ? ` · 第 ${location.page_number} 页` : ""}</h2>
    {!user ? <p className="mt-3 text-sm">登录后可定位正文。<Link href="/login" className="ml-2 text-primary">登录</Link></p> : error ? <p className="error mt-3" role="alert">{error}</p> : !location ? <p className="mt-3 text-sm">正在定位…</p> : <>
      <p className="mt-3 text-sm text-muted-foreground">{location.title}</p>
      <pre className="mt-4 whitespace-pre-wrap break-words font-sans text-sm leading-8"><mark className="bg-amber-100">{location.text}</mark></pre>
      {fileType === "pdf" && location.page_number && <Button asChild variant="outline" className="mt-4"><Link href={`/documents/${id}/read?chunk_id=${encodeURIComponent(chunkId)}`}>阅读并定位第 {location.page_number} 页</Link></Button>}
    </>}
  </section>;
}
