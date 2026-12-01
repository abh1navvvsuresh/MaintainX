"use client";

import { Activity, BrainCircuit, ShieldCheck } from "lucide-react";
import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";

import { BrandMark } from "@/components/layout/sidebar";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useLogin } from "@/hooks/use-auth";
import { ROLE_LABELS } from "@/lib/format";

const DEMO_ACCOUNTS = [
  { email: "admin@meridian.example", role: "administrator" },
  { email: "ops@meridian.example", role: "operations_manager" },
  { email: "engineer@meridian.example", role: "maintenance_engineer" },
  { email: "technician@meridian.example", role: "technician" },
  { email: "viewer@meridian.example", role: "viewer" },
];

const HIGHLIGHTS = [
  { icon: Activity, title: "Sensor telemetry", text: "Temperature, vibration, pressure, speed and load for every machine." },
  { icon: BrainCircuit, title: "Predictive models", text: "Remaining useful life and failure risk with SHAP explanations." },
  { icon: ShieldCheck, title: "Engineer approval", text: "AI-drafted work orders never proceed without a human sign-off." },
];

export default function LoginPage() {
  const router = useRouter();
  const login = useLogin();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<{ email?: string; password?: string }>({});

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    const next: typeof errors = {};
    if (!/^\S+@\S+\.\S+$/.test(email)) next.email = "Enter a valid email address";
    if (!password) next.password = "Enter your password";
    setErrors(next);
    if (Object.keys(next).length) return;
    login.mutate({ email, password }, { onSuccess: () => router.replace("/dashboard") });
  };

  return (
    <div className="grid min-h-screen lg:grid-cols-[1.1fr_1fr]">
      <section className="relative hidden flex-col justify-between overflow-hidden border-r border-border bg-sidebar p-10 lg:flex">
        <div
          aria-hidden
          className="pointer-events-none absolute inset-0 opacity-[0.35]"
          style={{
            backgroundImage:
              "linear-gradient(var(--border) 1px, transparent 1px), linear-gradient(90deg, var(--border) 1px, transparent 1px)",
            backgroundSize: "44px 44px",
            maskImage: "radial-gradient(ellipse at 30% 20%, black, transparent 70%)",
          }}
        />
        <BrandMark />
        <div className="relative max-w-md">
          <h1 className="text-3xl font-semibold leading-tight tracking-tight">
            Predict failure.
            <br />
            Prevent downtime.
            <br />
            <span className="text-primary">Optimize operations.</span>
          </h1>
          <ul className="mt-10 space-y-5">
            {HIGHLIGHTS.map((item) => (
              <li key={item.title} className="flex gap-3">
                <span className="flex size-8 shrink-0 items-center justify-center rounded-md border border-border bg-background/60">
                  <item.icon className="size-4 text-primary" />
                </span>
                <span>
                  <span className="block text-sm font-medium">{item.title}</span>
                  <span className="block text-[13px] leading-relaxed text-muted-foreground">{item.text}</span>
                </span>
              </li>
            ))}
          </ul>
        </div>
        <p className="relative text-xs text-muted-foreground">Demo environment · all equipment data is simulated</p>
      </section>

      <section className="flex items-center justify-center p-6">
        <div className="w-full max-w-sm">
          <div className="mb-8 lg:hidden">
            <BrandMark />
          </div>
          <h2 className="text-lg font-semibold tracking-tight">Sign in</h2>
          <p className="mt-1 text-sm text-muted-foreground">Use your work account to open the maintenance workspace.</p>

          <form onSubmit={onSubmit} noValidate className="mt-6 space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="email">Email</Label>
              <Input id="email" type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} aria-invalid={!!errors.email} placeholder="name@company.com" />
              {errors.email && <p className="text-xs text-destructive">{errors.email}</p>}
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="password">Password</Label>
              <Input id="password" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} aria-invalid={!!errors.password} />
              {errors.password && <p className="text-xs text-destructive">{errors.password}</p>}
            </div>
            {login.error && (
              <p role="alert" className="rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-[13px] text-destructive">
                {login.error.message}
              </p>
            )}
            <Button type="submit" size="lg" className="w-full" disabled={login.isPending}>
              {login.isPending ? "Signing in…" : "Sign in"}
            </Button>
          </form>

          <div className="mt-8 rounded-lg border border-border bg-card/60 p-3">
            <p className="text-xs font-medium">Demo accounts</p>
            <p className="mt-0.5 text-[11px] leading-relaxed text-muted-foreground">
              Pick a role to fill in the email. The shared demo password is the{" "}
              <code className="rounded bg-muted px-1 font-mono text-[10.5px]">DEMO_USER_PASSWORD</code> value in{" "}
              <code className="rounded bg-muted px-1 font-mono text-[10.5px]">backend/.env</code>.
            </p>
            <div className="mt-2.5 flex flex-wrap gap-1.5">
              {DEMO_ACCOUNTS.map((account) => (
                <button
                  key={account.email}
                  type="button"
                  onClick={() => setEmail(account.email)}
                  className="rounded border border-border px-2 py-1 text-[11px] text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground"
                >
                  {ROLE_LABELS[account.role]}
                </button>
              ))}
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
