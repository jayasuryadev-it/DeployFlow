"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  ChevronDown,
  Copy,
  BookOpen,
  Activity,
  Boxes,
  Box,
  Layers,
  RefreshCw,
  Plus,
  Terminal,
  Search,
  X,
  Server,
  ArrowUpRight,
  LayoutDashboard,
} from "lucide-react";
import { Toaster, toast } from "sonner";
import "./dashboard.css";

type Pod = {
  pod_name: string;
  pod_ip: string | null;
  ready: boolean;
  restarts: number;
  status: string;
};
type App = {
  application_url: string | null;
  health_url: string | null;
  docs_url: string | null;
  application: string;
  status: string;
  image: string;
  desired_replicas: number;
  ready_replicas: number;
  total_restarts: number;
  pods: Pod[];
  cluster_ip: string | null;
  namespace: string;
};
type Stats = {
  applications: App[];
  total_applications: number;
  running_applications: number;
  failed_applications: number;
  total_pods: number;
};
type Cluster = {
  context: string;
  nodes: { node_name: string; status: string; kubernetes_version: string }[];
};
type Action = "Deploy" | "Logs" | "Scale" | "Restart" | "Delete" | "Pods";
type Panel = { action: Action; name: string };
const repo = "https://github.com/jayasuryadev-it/DeployFlow";
const message = (e: unknown) =>
  e instanceof Error ? e.message : "Request failed";

async function api<T>(
  path: string,
  method = "GET",
  payload?: object,
): Promise<T> {
  const res = await fetch("/api/" + path, {
    method,
    cache: "no-store",
    headers: { "Content-Type": "application/json" },
    body: payload ? JSON.stringify(payload) : undefined,
  });
  const data = await res.json();
  if (!res.ok)
    throw new Error(
      typeof data.detail === "string"
        ? data.detail
        : JSON.stringify(data.detail ?? res.status),
    );
  return data;
}

function AppAccess({ app }: { app: App }) {
  const [expanded, setExpanded] = useState(false);
  const group = useRef<HTMLDivElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);
  const name = app.application;
  const base = app.application_url;
  const valid =
    /^[a-z](?:[a-z0-9-]{0,48}[a-z0-9])?$/.test(name) &&
    base === "http://" + name + ".localhost";
  useEffect(() => {
    if (!expanded) return;
    function outside(event: PointerEvent) {
      if (!group.current?.contains(event.target as Node)) setExpanded(false);
    }
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [expanded]);

  if (!base || !valid)
    return (
      <button disabled className="unavailable">
        {base ? "Invalid URL" : "No Ingress"}
      </button>
    );
  const docs = app.docs_url === base + "/docs" ? app.docs_url : null;
  const health = app.health_url === base + "/health" ? app.health_url : null;
  async function copy(url: string) {
    setExpanded(false);
    toggle.current?.focus();
    try {
      await navigator.clipboard.writeText(url);
      toast.success("Application URL copied");
    } catch {
      toast.error("Copy this URL manually: " + url);
    }
  }
  return (
    <div
      className="access"
      ref={group}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) setExpanded(false);
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          setExpanded(false);
          toggle.current?.focus();
        }
      }}
    >
      {app.ready_replicas > 0 ? (
        <a
          className="launch"
          href={base}
          target="_blank"
          rel="noopener noreferrer"
          title={base}
        >
          Open App <ArrowUpRight size={14} />
        </a>
      ) : (
        <button disabled className="unavailable">
          {app.desired_replicas ? "Not ready" : "Stopped"}
        </button>
      )}
      <button
        ref={toggle}
        type="button"
        aria-label={"Access options for " + name}
        aria-expanded={expanded}
        onClick={() => setExpanded(!expanded)}
      >
        <ChevronDown size={14} />
      </button>
      {expanded && (
        <div className="links" onClick={() => setExpanded(false)}>
          {health && (
            <a href={health} target="_blank" rel="noopener noreferrer">
              <Activity size={15} />
              Health Check
            </a>
          )}
          {docs && (
            <a href={docs} target="_blank" rel="noopener noreferrer">
              <BookOpen size={15} />
              API Docs
            </a>
          )}
          <button type="button" onClick={() => copy(base)}>
            <Copy size={15} />
            Copy URL
          </button>
        </div>
      )}
    </div>
  );
}

export default function Dashboard() {
  const [data, setData] = useState<Stats>();
  const [cluster, setCluster] = useState<Cluster>();
  const [error, setError] = useState("");
  const [time, setTime] = useState("");
  const [query, setQuery] = useState("");
  const [panel, setPanel] = useState<Panel>();
  const [busy, setBusy] = useState(false);
  const [logs, setLogs] = useState("");
  const [sync, setSync] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const active = useRef(false);
  const refresh = useCallback(async () => {
    if (active.current) return;
    active.current = true;
    setSync(true);
    try {
      const [apps, info] = await Promise.all([
        api<Stats>("applications"),
        api<Cluster>("console/cluster/status").catch(() => undefined),
      ]);
      setData(apps);
      setCluster(info);
      setTime(new Date().toLocaleTimeString());
      setError("");
    } catch (e) {
      setError(message(e));
      setCluster(undefined);
    } finally {
      active.current = false;
      setSync(false);
    }
  }, []);
  useEffect(() => {
    const first = setTimeout(refresh, 0);
    const timer = setInterval(() => {
      if (!document.hidden) void refresh();
    }, 15000);
    return () => {
      clearTimeout(first);
      clearInterval(timer);
    };
  }, [refresh]);

  const apps = data?.applications ?? [];
  const selected = apps.find((a) => a.application === panel?.name);
  const shown = apps.filter((a) =>
    a.application.includes(query.trim().toLowerCase()),
  );
  const ready = cluster?.nodes.filter((n) => n.status === "Ready").length ?? 0;
  async function open(action: Action, name = "") {
    setPanel({ action, name });
    dialog.current?.showModal();
    if (action !== "Logs") return;
    setBusy(true);
    setLogs("Reading pod logs…");
    try {
      const result = await api<{
        pod_logs: { pod_name: string; logs: string | null; error?: string }[];
      }>("console/applications/" + name + "/logs");
      setLogs(
        result.pod_logs
          .map((p) => p.pod_name + "\n" + (p.logs || p.error || "No lines"))
          .join("\n\n") || "No pods available",
      );
    } catch (e) {
      setLogs(message(e));
    } finally {
      setBusy(false);
    }
  }
  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!panel || busy) return;
    const form = new FormData(event.currentTarget);
    const { name, action } = panel;
    const path = "console/applications/" + name;
    const replicas = Number(form.get("replicas"));
    setBusy(true);
    try {
      if (action === "Deploy") {
        const app_name = String(form.get("name")).trim();
        if (apps.some((a) => a.application === app_name))
          throw new Error("Choose a new application name.");
        await api("console/deploy", "POST", {
          app_name,
          repository_url: repo,
          branch: "main",
          port: 8000,
          replicas,
        });
      } else if (action === "Scale")
        await api(path + "/scale", "PATCH", { replicas });
      else if (action === "Restart") await api(path + "/restart", "POST");
      else if (action === "Delete") {
        if (form.get("confirm") !== name)
          throw new Error("Enter the exact application name.");
        await api(path, "DELETE");
      } else return;
      toast.success(
        action + " request accepted. Check the updated replica count.",
      );
      dialog.current?.close();
      void refresh();
    } catch (e) {
      toast.error(message(e));
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <Toaster theme="dark" position="top-right" />
      <div className="df" id="overview">
        <aside>
          <strong>
            <Layers size={25} /> DeployFlow
          </strong>
          <nav>
            <a href="#overview">
              <LayoutDashboard />
              Overview
            </a>
            <a href="#apps">
              <Boxes />
              Applications
            </a>
            <a href="#cluster">
              <Server />
              Cluster
            </a>
            <a
              href="http://127.0.0.1:8000/docs"
              target="_blank"
              rel="noreferrer"
            >
              API docs <ArrowUpRight />
            </a>
          </nav>
          <small>LOCAL WORKSPACE</small>
        </aside>
        <main>
          <header>
            <span>Workspace &nbsp; / &nbsp; Overview</span>
            <button onClick={refresh} disabled={sync}>
              <RefreshCw size={15} />
              {sync ? "Refreshing" : "Refresh"}
            </button>
          </header>
          <section className="heading">
            <div>
              <h1>Deployment overview</h1>
              <p>
                {time ? "Last updated " + time : "Waiting for backend"} ·
                Refreshes every 15s
              </p>
            </div>
            <button
              className="primary"
              disabled={!!error || !data || !ready}
              onClick={() => open("Deploy")}
            >
              <Plus size={18} />
              New deployment
            </button>
          </section>
          {error && (
            <p role="alert">{error} · Refresh to verify current state.</p>
          )}
          <div className="metrics">
            {(
              [
                ["Applications", data?.total_applications, Boxes, "#ac9aff"],
                ["Running", data?.running_applications, Activity, "#49deb1"],
                ["Failed", data?.failed_applications, X, "#ff8496"],
                ["Pods", data?.total_pods, Box, "#76bbff"],
              ] as const
            ).map(([label, count, Icon, color]) => (
              <article key={label}>
                <span>
                  {label}
                  <Icon size={19} color={color} />
                </span>
                <b>{count ?? "—"}</b>
              </article>
            ))}
          </div>
          <section className="card" id="apps">
            <header>
              <h2>Applications</h2>
              <label>
                <Search size={15} />
                <input
                  aria-label="Search applications"
                  placeholder="Search apps"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
              </label>
            </header>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    {[
                      "Application",
                      "Status",
                      "Ready",
                      "Restarts",
                      "Access",
                      "Manage",
                    ].map((t) => (
                      <th key={t}>{t}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {shown.map((a) => (
                    <tr key={a.application}>
                      <td>
                        <strong>{a.application}</strong>
                        <small title={a.image}>
                          {a.image.split(":").pop()}
                        </small>
                      </td>
                      <td>
                        <span className="badge" data-state={a.status}>
                          {a.status}
                        </span>
                      </td>
                      <td>
                        <button onClick={() => open("Pods", a.application)}>
                          {a.ready_replicas}/{a.desired_replicas} pods
                        </button>
                      </td>
                      <td>{a.total_restarts}</td>
                      <td>
                        <AppAccess app={a} />
                      </td>
                      <td>
                        <div className="actions">
                          {(
                            ["Logs", "Scale", "Restart", "Delete"] as const
                          ).map((action) => (
                            <button
                              key={action}
                              className={action === "Delete" ? "danger" : ""}
                              disabled={
                                busy ||
                                !!error ||
                                (action === "Restart" && !a.desired_replicas)
                              }
                              onClick={() => open(action, a.application)}
                            >
                              {action === "Logs" && <Terminal size={14} />}
                              {action}
                            </button>
                          ))}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!shown.length && (
              <p className="empty">
                {data
                  ? "No matching applications"
                  : error
                    ? "Data unavailable"
                    : "Loading applications…"}
              </p>
            )}
          </section>
          <section className="card" id="cluster">
            <header>
              <h2>Cluster</h2>
              <span>{cluster?.context ?? "Unavailable"}</span>
            </header>
            {cluster?.nodes.map((n) => (
              <header key={n.node_name}>
                <strong>{n.node_name}</strong>
                <span>
                  {n.kubernetes_version} · {n.status}
                </span>
              </header>
            ))}
          </section>
        </main>
        <dialog
          ref={dialog}
          onCancel={(e) => {
            if (busy) e.preventDefault();
          }}
          onClose={() => setPanel(undefined)}
        >
          {panel && (
            <form key={panel.action + panel.name} onSubmit={submit}>
              <header>
                <h2>
                  {panel.action} {panel.name || "application"}
                </h2>
                <button
                  type="button"
                  disabled={busy}
                  aria-label="Close"
                  onClick={() => dialog.current?.close()}
                >
                  <X size={18} />
                </button>
              </header>
              {panel.action === "Deploy" && (
                <>
                  <p>
                    {repo}
                    <br />
                    main · Port 8000
                  </p>
                  <label>
                    Application name
                    <input
                      name="name"
                      required
                      maxLength={50}
                      pattern="[a-z]([a-z0-9\-]*[a-z0-9])?"
                      placeholder="deployflow-preview"
                    />
                  </label>
                </>
              )}
              {(panel.action === "Scale" || panel.action === "Deploy") && (
                <label>
                  Replicas{panel.action === "Scale" ? " (0 stops the app)" : ""}
                  <input
                    name="replicas"
                    type="number"
                    min={panel.action === "Scale" ? 0 : 1}
                    max={5}
                    required
                    defaultValue={selected?.desired_replicas ?? 1}
                  />
                </label>
              )}
              {panel.action === "Delete" && (
                <label>
                  Removes the deployment, service and any DeployFlow-managed
                  ingress. Type {panel.name} to confirm.
                  <input name="confirm" required autoComplete="off" />
                </label>
              )}
              {panel.action === "Restart" && (
                <p>Replace the pods using a rolling restart?</p>
              )}
              {panel.action === "Logs" && <pre>{logs}</pre>}
              {panel.action === "Pods" && (
                <>
                  <p>
                    {selected?.namespace} · Service IP {selected?.cluster_ip}
                  </p>
                  {selected?.pods.map((p) => (
                    <p key={p.pod_name}>
                      {p.pod_name}
                      <br />
                      {p.pod_ip} ·{" "}
                      {p.ready ? "Ready" : p.status + " (not ready)"} ·{" "}
                      {p.restarts} restarts
                    </p>
                  ))}
                </>
              )}
              {panel.action !== "Logs" && panel.action !== "Pods" && (
                <button
                  className={panel.action === "Delete" ? "danger" : "primary"}
                  disabled={busy}
                >
                  {busy ? "Submitting…" : panel.action}
                </button>
              )}
            </form>
          )}
        </dialog>
      </div>
    </>
  );
}
