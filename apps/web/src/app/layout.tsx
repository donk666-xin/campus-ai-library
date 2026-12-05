import type { Metadata } from "next";
import { AuthProvider } from "@/components/auth-provider";
import { SiteShell } from "@/components/site-shell";
import "./globals.css";

export const metadata: Metadata = {
  title: "Campus AI Library",
  description: "免费、开源、协作式校园 AI 学习资料平台",
};
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="zh-CN"><body><AuthProvider><SiteShell>{children}</SiteShell></AuthProvider></body></html>;
}
