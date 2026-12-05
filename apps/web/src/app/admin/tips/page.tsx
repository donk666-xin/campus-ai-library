"use client";
import { RequireAuth } from '@/components/require-auth';
import { Orders } from '@/components/tips';
export default function Page() {return <RequireAuth permission="tip.manage"><Orders admin /></RequireAuth>;}
