"""Full-Stack Astro + Cloudflare Worker / Pages Functions + D1 Template Generator.

Generates:
- D1 SQL schema migrations (db/migrations/0001_initial.sql)
- Cloudflare Pages Functions serverless REST API (functions/api/...)
- Serverless D1 database abstraction (src/server/db.ts)
- Strongly-typed frontend API client (src/lib/api.ts)
- Strict TypeScript schemas (src/lib/types.ts)
- Polished Astro UI with optimistic state and design intelligence
- Complete Wrangler configuration with [[d1_databases]] binding
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from orchestrator.products.domain_engine import DesignSystemTokens, DomainEntity, DomainModel


def render_d1_migration(model: DomainModel) -> str:
    """Renders the initial D1 migration SQL script."""
    return model.generate_migration_sql()


def render_server_db_ts(product_id: str) -> str:
    """Renders serverless D1 client helper with parameterized execution."""
    return f"""// Cloudflare D1 Database Helper for {product_id}
// Safe parameterized query execution with fallback for unit test environments.

export interface D1Database {{
  prepare(query: string): D1PreparedStatement;
  batch(statements: D1PreparedStatement[]): Promise<any[]>;
  exec(query: string): Promise<any>;
}}

export interface D1PreparedStatement {{
  bind(...values: any[]): D1PreparedStatement;
  first<T = unknown>(colName?: string): Promise<T | null>;
  all<T = unknown>(): Promise<{{ results: T[]; success: boolean; meta: any }}>;
  run<T = unknown>(): Promise<{{ success: boolean; meta: any }}>;
}}

export interface EventContext<Env = any, P extends string = any, Data = any> {{
  request: Request;
  functionPath: string;
  waitUntil: (promise: Promise<any>) => void;
  next: (input?: Request | string, init?: RequestInit) => Promise<Response>;
  env: Env;
  params: Record<P, string | string[]>;
  data: Data;
}}

export function getD1Database(env: any): D1Database | null {{
  if (env && env.DB) {{
    return env.DB as D1Database;
  }}
  return null;
}}

export function jsonResponse(data: any, status = 200): Response {{
  return new Response(JSON.stringify(data), {{
    status,
    headers: {{
      "Content-Type": "application/json",
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type, Authorization",
    }},
  }});
}}
"""


def render_api_entity_ts(entity: DomainEntity, model: DomainModel | None = None) -> str:
    """Generates a Cloudflare Pages Function endpoint for listing and creating entity records."""
    table = entity.table_name
    pk = entity.primary_key_field().name
    editable = entity.user_editable_fields()

    val_checks: list[str] = []
    for f in editable:
        if not f.nullable and f.name not in ("created_by", "organization_id", "workspace_id", "team_id"):
            val_checks.append(f'  if (body.{f.name} === undefined || body.{f.name} === null || body.{f.name} === "") {{ missing.push("{f.name}"); }}')

    is_tenant_scoped = model is not None and model.auth_requirement.is_multi_tenant()
    tenant_fk = model.auth_requirement.tenant_fk_field if is_tenant_scoped else ""

    auth_import = 'import { getAuthenticatedContext } from "../../src/server/auth";' if is_tenant_scoped else ""
    auth_check = """    const auth = await getAuthenticatedContext(context, { requireAuth: true });
    if (!auth.authenticated) return auth.response!;
    const tenantId = auth.tenant ? auth.tenant.id : "default";""" if is_tenant_scoped else ""

    get_query = f"""    let query = 'SELECT * FROM "{table}" WHERE "{tenant_fk}" = ?';
    const params: any[] = [tenantId];
    if (search) {{
      query += ' AND ("title" LIKE ? OR "name" LIKE ?)';
      params.push(`%${{search}}%`, `%${{search}}%`);
    }}
    query += ' ORDER BY "created_at" DESC LIMIT 100';""" if is_tenant_scoped else f"""    let query = 'SELECT * FROM "{table}"';
    const params: any[] = [];
    if (search) {{
      query += ' WHERE "title" LIKE ? OR "name" LIKE ?';
      params.push(`%${{search}}%`, `%${{search}}%`);
    }}
    query += ' ORDER BY "created_at" DESC LIMIT 100';"""

    insert_cols = ['"{pk}"']
    if is_tenant_scoped:
        insert_cols.append(f'"{tenant_fk}"')
    insert_cols.extend([f'"{f.name}"' for f in editable if f.name != tenant_fk])
    insert_cols.append('"created_at"')

    insert_vals = ['id']
    if is_tenant_scoped:
        insert_vals.append('tenantId')
    insert_vals.extend([f'body.{f.name}' for f in editable if f.name != tenant_fk])
    insert_vals.append('createdAt')

    return f"""// Cloudflare Pages Function: /api/{table}
import {{ getD1Database, jsonResponse, type EventContext }} from "../../src/server/db";
{auth_import}

// Handle CORS preflight
export async function onRequestOptions(): Promise<Response> {{
  return new Response(null, {{
    status: 204,
    headers: {{
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type, Authorization, Cookie",
    }},
  }});
}}

// GET /api/{table} - List records with optional filtering
export async function onRequestGet(context: EventContext): Promise<Response> {{
  try {{
{auth_check}
    const db = getD1Database(context.env);
    const url = new URL(context.request.url);
    const search = url.searchParams.get("search")?.trim();

    if (!db) {{
      return jsonResponse({{
        success: true,
        data: [],
        meta: {{ source: "preview-mock", total: 0 }},
      }});
    }}

{get_query}

    const stmt = db.prepare(query);
    const bound = params.length > 0 ? stmt.bind(...params) : stmt;
    const {{ results }} = await bound.all();

    return jsonResponse({{
      success: true,
      data: results || [],
      meta: {{ total: results?.length || 0 }},
    }});
  }} catch (err: any) {{
    return jsonResponse({{ success: false, error: err?.message || "Internal server error" }}, 500);
  }}
}}

// POST /api/{table} - Create record with validation
export async function onRequestPost(context: EventContext): Promise<Response> {{
  try {{
{auth_check}
    const db = getD1Database(context.env);
    let body: any;
    try {{
      body = await context.request.json();
    }} catch {{
      return jsonResponse({{ success: false, error: "Malformed JSON payload" }}, 400);
    }}

    // Validation
    const missing: string[] = [];
{chr(10).join(val_checks)}
    if (missing.length > 0) {{
      return jsonResponse({{
        success: false,
        error: "Validation failed",
        missing_fields: missing,
      }}, 400);
    }}

    const id = body.id || (typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID() : `item-${{Date.now()}}`);
    const createdAt = new Date().toISOString();

    if (!db) {{
      const created = {{ ...body, id, created_at: createdAt, updated_at: createdAt }};
      return jsonResponse({{ success: true, data: created }}, 201);
    }}

    const cols = [{", ".join(insert_cols)}];
    const placeholders = Array(cols.length).fill("?").join(", ");
    const values = [{", ".join(insert_vals)}];

    const insertSql = `INSERT INTO "{table}" (${{cols.join(", ")}}) VALUES (${{placeholders}})`;
    await db.prepare(insertSql).bind(...values).run();

    const created = {{ ...body, id, created_at: createdAt }};
    return jsonResponse({{ success: true, data: created }}, 201);
  }} catch (err: any) {{
    return jsonResponse({{ success: false, error: err?.message || "Database insert error" }}, 500);
  }}
}}
"""


def render_api_entity_detail_ts(entity: DomainEntity, model: DomainModel | None = None) -> str:
    """Generates a Cloudflare Pages Function endpoint for entity detail, update, and delete."""
    table = entity.table_name
    pk = entity.primary_key_field().name
    editable = entity.user_editable_fields()

    is_tenant_scoped = model is not None and model.auth_requirement.is_multi_tenant()
    tenant_fk = model.auth_requirement.tenant_fk_field if is_tenant_scoped else ""

    update_editable = [f for f in editable if f.name != tenant_fk]
    update_clauses = [f'"{f.name}" = ?' for f in update_editable]
    update_vals = [f"body.{f.name}" for f in update_editable]

    auth_import = 'import { getAuthenticatedContext } from "../../../src/server/auth";' if is_tenant_scoped else ""
    auth_check = """    const auth = await getAuthenticatedContext(context, { requireAuth: true });
    if (!auth.authenticated) return auth.response!;
    const tenantId = auth.tenant ? auth.tenant.id : "default";""" if is_tenant_scoped else ""

    lookup_sql = f'SELECT * FROM "{table}" WHERE "{pk}" = ? AND "{tenant_fk}" = ?' if is_tenant_scoped else f'SELECT * FROM "{table}" WHERE "{pk}" = ?'
    lookup_params = "[id, tenantId]" if is_tenant_scoped else "[id]"

    update_sql = f'UPDATE "{table}" SET {", ".join(update_clauses)}, "updated_at" = ? WHERE "{pk}" = ? AND "{tenant_fk}" = ?' if is_tenant_scoped else f'UPDATE "{table}" SET {", ".join(update_clauses)}, "updated_at" = ? WHERE "{pk}" = ?'
    update_params = f'[{", ".join(update_vals)}, updatedAt, id, tenantId]' if is_tenant_scoped else f'[{", ".join(update_vals)}, updatedAt, id]'

    delete_sql = f'DELETE FROM "{table}" WHERE "{pk}" = ? AND "{tenant_fk}" = ?' if is_tenant_scoped else f'DELETE FROM "{table}" WHERE "{pk}" = ?'
    delete_params = "[id, tenantId]" if is_tenant_scoped else "[id]"

    rbac_delete_check = """    if (auth.role === "member") {
      return jsonResponse({ success: false, error: "Forbidden: delete requires owner or admin role" }, 403);
    }""" if is_tenant_scoped else ""

    return f"""// Cloudflare Pages Function: /api/{table}/[id]
import {{ getD1Database, jsonResponse, type EventContext }} from "../../../src/server/db";
{auth_import}

export async function onRequestOptions(): Promise<Response> {{
  return new Response(null, {{
    status: 204,
    headers: {{
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, PUT, DELETE, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type, Authorization, Cookie",
    }},
  }});
}}

// GET /api/{table}/:id
export async function onRequestGet(context: EventContext): Promise<Response> {{
  try {{
{auth_check}
    const db = getD1Database(context.env);
    const id = context.params.id as string;

    if (!db) {{
      return jsonResponse({{ success: true, data: {{ id, name: "Sample Detail" }} }});
    }}

    const row = await db.prepare('{lookup_sql}').bind(...{lookup_params}).first();
    if (!row) {{
      return jsonResponse({{ success: false, error: "Record not found" }}, 404);
    }}

    return jsonResponse({{ success: true, data: row }});
  }} catch (err: any) {{
    return jsonResponse({{ success: false, error: err?.message || "Lookup error" }}, 500);
  }}
}}

// PUT /api/{table}/:id
export async function onRequestPut(context: EventContext): Promise<Response> {{
  try {{
{auth_check}
    const db = getD1Database(context.env);
    const id = context.params.id as string;
    let body: any;
    try {{
      body = await context.request.json();
    }} catch {{
      return jsonResponse({{ success: false, error: "Malformed JSON payload" }}, 400);
    }}

    if (!db) {{
      return jsonResponse({{ success: true, data: {{ ...body, id }} }});
    }}

    const existing = await db.prepare('{lookup_sql}').bind(...{lookup_params}).first();
    if (!existing) {{
      return jsonResponse({{ success: false, error: "Record not found" }}, 404);
    }}

    const updatedAt = new Date().toISOString();
    const res = await db.prepare('{update_sql}').bind(...{update_params}).run();
    return jsonResponse({{ success: true, data: {{ ...body, id, updated_at: updatedAt }} }});
  }} catch (err: any) {{
    return jsonResponse({{ success: false, error: err?.message || "Update error" }}, 500);
  }}
}}

// DELETE /api/{table}/:id
export async function onRequestDelete(context: EventContext): Promise<Response> {{
  try {{
{auth_check}
{rbac_delete_check}
    const db = getD1Database(context.env);
    const id = context.params.id as string;

    if (db) {{
      const existing = await db.prepare('{lookup_sql}').bind(...{lookup_params}).first();
      if (!existing) {{
        return jsonResponse({{ success: false, error: "Record not found" }}, 404);
      }}
      await db.prepare('{delete_sql}').bind(...{delete_params}).run();
    }}

    return jsonResponse({{ success: true, message: "Record deleted", id }});
  }} catch (err: any) {{
    return jsonResponse({{ success: false, error: err?.message || "Delete error" }}, 500);
  }}
}}
"""


def render_frontend_types_ts(model: DomainModel) -> str:
    """Renders TypeScript interfaces for all domain entities and API response envelopes."""
    lines: list[str] = [
        f"// TypeScript Domain Definitions for {model.product_name}",
        "// Auto-generated by TrendNotify Universal Product Synthesizer\n",
        "export interface ApiResponse<T> {",
        "  success: boolean;",
        "  data?: T;",
        "  error?: string;",
        "  missing_fields?: string[];",
        "  meta?: Record<string, any>;",
        "}\n",
    ]

    for entity in model.entities:
        lines.append(f"export interface {entity.name} {{")
        for f in entity.fields:
            ts_type = "string"
            if f.data_type in ("INTEGER", "REAL"):
                ts_type = "number"
            elif f.data_type == "BOOLEAN":
                ts_type = "boolean"
            opt = "?" if f.nullable else ""
            lines.append(f"  {f.name}{opt}: {ts_type};")
        lines.append("}\n")

    return "\n".join(lines)


def render_frontend_api_ts(model: DomainModel) -> str:
    """Renders client-side API SDK wrappers for interacting with Cloudflare Pages Functions."""
    lines: list[str] = [
        f"// Client-side API Service for {model.product_name}",
        "import type { ApiResponse } from './types';",
        "",
        "const BASE_URL = '/api';",
        "",
        "async function request<T>(path: string, options: RequestInit = {}): Promise<ApiResponse<T>> {",
        "  try {",
        "    const res = await fetch(`${BASE_URL}${path}`, {",
        "      headers: { 'Content-Type': 'application/json', ...options.headers },",
        "      ...options,",
        "    });",
        "    return await res.json();",
        "  } catch (err: any) {",
        "    return { success: false, error: err?.message || 'Network error' };",
        "  }",
        "}",
        "",
    ]

    for entity in model.entities:
        e_name = entity.name
        table = entity.table_name
        lines.extend([
            f"// --- {e_name} API ---",
            f"export async function list{e_name}s(search?: string): Promise<ApiResponse<any[]>> {{",
            f"  const q = search ? `?search=${{encodeURIComponent(search)}}` : '';",
            f"  return request<any[]>(`/{table}${{q}}`);",
            f"}}",
            "",
            f"export async function get{e_name}(id: string): Promise<ApiResponse<any>> {{",
            f"  return request<any>(`/{table}/${{id}}`);",
            f"}}",
            "",
            f"export async function create{e_name}(data: Record<string, any>): Promise<ApiResponse<any>> {{",
            f"  return request<any>(`/{table}`, {{ method: 'POST', body: JSON.stringify(data) }});",
            f"}}",
            "",
            f"export async function update{e_name}(id: string, data: Record<string, any>): Promise<ApiResponse<any>> {{",
            f"  return request<any>(`/{table}/${{id}}`, {{ method: 'PUT', body: JSON.stringify(data) }});",
            f"}}",
            "",
            f"export async function delete{e_name}(id: string): Promise<ApiResponse<any>> {{",
            f"  return request<any>(`/{table}/${{id}}`, {{ method: 'DELETE' }});",
            f"}}",
            "",
        ])

    return "\n".join(lines)


def render_fullstack_index_astro(
    product_name: str,
    mission: str,
    product_id: str,
    model: DomainModel,
    tokens: DesignSystemTokens,
) -> str:
    """Renders modern, responsive Astro frontend with design intelligence and live full-stack forms."""
    primary_entity = model.primary_domain_entity()
    editable_fields = primary_entity.user_editable_fields()

    form_inputs: list[str] = []
    for f in editable_fields[:4]:  # Show top 4 editable fields
        if f.name in ("organization_id", "workspace_id", "team_id", "created_by"):
            continue
        input_type = "number" if f.data_type in ("INTEGER", "REAL") else "text"
        step = 'step="0.01"' if f.data_type == "REAL" else ""
        label = f.name.replace("_", " ").title()
        form_inputs.append(f"""          <div>
            <label class="block text-xs font-semibold uppercase tracking-wider text-zinc-400 mb-1.5">{label}</label>
            <input
              type="{input_type}"
              id="input-{f.name}"
              name="{f.name}"
              placeholder="Enter {label.lower()}"
              {step}
              class="w-full bg-zinc-900/90 border border-zinc-700/70 rounded-lg px-3.5 py-2.5 text-sm text-zinc-100 placeholder-zinc-500 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all"
              required
            />
          </div>""")

    inputs_html = "\n".join(form_inputs)

    auth_header_badges = """          <span id="tenant-badge" class="hidden sm:inline-flex items-center gap-1.5 text-xs px-2.5 py-1 rounded-full bg-blue-500/10 text-blue-400 border border-blue-500/20 font-medium">
            <span class="w-1.5 h-1.5 rounded-full bg-blue-400"></span> Workspace
          </span>
          <button id="logout-btn" class="hidden sm:inline-flex text-xs text-zinc-400 hover:text-white px-2.5 py-1 rounded-lg bg-zinc-900 border border-zinc-800 transition-colors">
            Logout
          </button>""" if model.is_authenticated() else ""

    return f"""---
import Layout from '../layouts/Layout.astro';
---

<Layout title="{product_name}  -  Modern Full-Stack Platform">
  <div class="min-h-screen bg-zinc-950 text-zinc-100 antialiased selection:bg-blue-500 selection:text-white">
    <!-- Header Navigation -->
    <header class="sticky top-0 z-40 border-b border-zinc-800/80 bg-zinc-950/80 backdrop-blur-md">
      <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between">
        <div class="flex items-center gap-3">
          <div class="w-9 h-9 rounded-xl bg-gradient-to-tr from-blue-600 to-indigo-500 flex items-center justify-center font-bold text-white shadow-lg shadow-blue-500/20">
            {product_name[:2].upper()}
          </div>
          <div>
            <span class="font-bold text-base tracking-tight text-white">{product_name}</span>
            <span class="hidden sm:inline-block ml-2 text-xs font-medium px-2 py-0.5 rounded-full bg-blue-500/10 text-blue-400 border border-blue-500/20">Full-Stack D1</span>
          </div>
        </div>
        <div class="flex items-center gap-3">
          <span id="api-status-badge" class="inline-flex items-center gap-1.5 text-xs px-2.5 py-1 rounded-full bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 font-medium">
            <span class="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse"></span> API Ready
          </span>
{auth_header_badges}
        </div>
      </div>
    </header>

    <!-- Main Content Area -->
    <main class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-8">
      <!-- Hero Section -->
      <section class="rounded-2xl border border-zinc-800/80 bg-gradient-to-b from-zinc-900/60 to-zinc-950 p-6 sm:p-8 backdrop-blur-md">
        <div class="max-w-3xl space-y-3">
          <h1 class="text-3xl sm:text-4xl font-extrabold tracking-tight text-white leading-tight">
            {product_name}
          </h1>
          <p class="text-base sm:text-lg text-zinc-400 leading-relaxed">
            {mission}
          </p>
        </div>
      </section>

      <!-- Dashboard Grid: Form + List -->
      <div class="grid grid-cols-1 lg:grid-cols-3 gap-8">
        <!-- Creation Form Card -->
        <div class="lg:col-span-1 rounded-2xl border border-zinc-800/80 bg-zinc-900/40 p-6 backdrop-blur-md h-fit space-y-5">
          <div class="border-b border-zinc-800 pb-4">
            <h2 class="text-base font-bold text-white tracking-tight">Create {primary_entity.name}</h2>
            <p class="text-xs text-zinc-400 mt-0.5">Persisted to Cloudflare D1 with instant UI reconciliation.</p>
          </div>

          <form id="create-item-form" class="space-y-4">
{inputs_html}
            <button
              type="submit"
              id="submit-create-btn"
              class="w-full bg-blue-600 hover:bg-blue-500 text-white font-semibold text-sm py-2.5 px-4 rounded-lg shadow-md shadow-blue-600/20 transition-all duration-150 active:scale-[0.98] flex items-center justify-center gap-2"
            >
              <span>Submit to D1 Database</span>
            </button>
          </form>
        </div>

        <!-- Live Records Display Card -->
        <div class="lg:col-span-2 rounded-2xl border border-zinc-800/80 bg-zinc-900/40 p-6 backdrop-blur-md space-y-5">
          <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-zinc-800 pb-4">
            <div>
              <h2 class="text-base font-bold text-white tracking-tight">Live {primary_entity.name} Feed</h2>
              <p class="text-xs text-zinc-400 mt-0.5">Direct query stream from `/api/{primary_entity.table_name}`</p>
            </div>
            <div class="flex items-center gap-2">
              <input
                type="search"
                id="search-input"
                placeholder="Filter items..."
                class="bg-zinc-900 border border-zinc-700/60 rounded-lg px-3 py-1.5 text-xs text-zinc-200 placeholder-zinc-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
              />
              <button
                id="refresh-btn"
                class="px-3 py-1.5 text-xs font-medium bg-zinc-800 hover:bg-zinc-700 rounded-lg text-zinc-300 transition-colors"
              >
                Refresh
              </button>
            </div>
          </div>

          <!-- Items Feed Container -->
          <div id="items-container" class="space-y-3 min-h-[220px]">
            <div id="loading-indicator" class="flex flex-col items-center justify-center py-12 text-zinc-500 space-y-2">
              <div class="w-6 h-6 border-2 border-blue-500 border-t-transparent rounded-full animate-spin"></div>
              <span class="text-xs">Loading items from D1...</span>
            </div>
            <div id="empty-state" class="hidden flex flex-col items-center justify-center py-12 text-zinc-500 space-y-2 border border-dashed border-zinc-800 rounded-xl">
              <span class="text-sm font-medium text-zinc-400">No records found</span>
              <span class="text-xs">Submit the form on the left to insert the first row.</span>
            </div>
            <ul id="items-list" class="divide-y divide-zinc-800/60 hidden"></ul>
          </div>
        </div>
      </div>
    </main>

    <!-- Client-Side Reactive Controller -->
    <script is:inline>
      const entityTable = "{primary_entity.table_name}";
      const form = document.getElementById("create-item-form");
      const list = document.getElementById("items-list");
      const emptyState = document.getElementById("empty-state");
      const loading = document.getElementById("loading-indicator");
      const searchInput = document.getElementById("search-input");
      const refreshBtn = document.getElementById("refresh-btn");

      async function fetchItems(search = "") {{
        loading.classList.remove("hidden");
        emptyState.classList.add("hidden");
        list.classList.add("hidden");

        try {{
          const q = search ? `?search=${{encodeURIComponent(search)}}` : "";
          const res = await fetch(`/api/${{entityTable}}${{q}}`);
          const data = await res.json();
          const items = data.data || [];

          loading.classList.add("hidden");
          if (items.length === 0) {{
            emptyState.classList.remove("hidden");
          }} else {{
            list.innerHTML = "";
            items.forEach(item => {{
              const li = document.createElement("li");
              li.className = "py-3.5 flex items-center justify-between gap-4 group";
              const title = item.title || item.name || item.id;
              const date = item.created_at ? new Date(item.created_at).toLocaleDateString() : "Just now";
              li.innerHTML = `
                <div class="flex flex-col">
                  <span class="text-sm font-semibold text-zinc-200 group-hover:text-blue-400 transition-colors">${{title}}</span>
                  <span class="text-xs text-zinc-500">${{date}}  -  <code class="text-zinc-600">${{item.id}}</code></span>
                </div>
                <div class="flex items-center gap-2">
                  <span class="text-xs font-mono px-2 py-0.5 rounded bg-zinc-800 text-zinc-300 border border-zinc-700/50">${{item.status || "active"}}</span>
                </div>
              `;
              list.appendChild(li);
            }});
            list.classList.remove("hidden");
          }}
        }} catch (err) {{
          loading.classList.add("hidden");
          emptyState.classList.remove("hidden");
          console.error("Failed to load D1 items:", err);
        }}
      }}

      form?.addEventListener("submit", async (e) => {{
        e.preventDefault();
        const submitBtn = document.getElementById("submit-create-btn");
        submitBtn.disabled = true;
        submitBtn.innerText = "Submitting...";

        const formData = new FormData(form);
        const payload = Object.fromEntries(formData.entries());

        try {{
          const res = await fetch(`/api/${{entityTable}}`, {{
            method: "POST",
            headers: {{ "Content-Type": "application/json" }},
            body: JSON.stringify(payload),
          }});
          const json = await res.json();
          if (json.success) {{
            form.reset();
            await fetchItems();
          }} else {{
            alert(`Submission error: ${{json.error || "Failed"}}`);
          }}
        }} catch (err) {{
          console.error("Submission failed:", err);
        }} finally {{
          submitBtn.disabled = false;
          submitBtn.innerText = "Submit to D1 Database";
        }}
      }});

      searchInput?.addEventListener("input", (e) => {{
        fetchItems(e.target.value.trim());
      }});

      refreshBtn?.addEventListener("click", () => {{
        fetchItems(searchInput.value.trim());
      }});

      // Initial fetch on mount
      fetchItems();

      async function checkAuthStatus() {{
        try {{
          const res = await fetch("/api/auth/me");
          const json = await res.json();
          if (json.success && json.data) {{
            const tenantBadge = document.getElementById("tenant-badge");
            if (tenantBadge && json.data.tenant) {{
              tenantBadge.innerHTML = `<span class="w-1.5 h-1.5 rounded-full bg-blue-400"></span> ${{json.data.tenant.name || "Workspace"}}`;
              tenantBadge.classList.remove("hidden");
            }}
            const logoutBtn = document.getElementById("logout-btn");
            if (logoutBtn) {{
              logoutBtn.classList.remove("hidden");
              logoutBtn.addEventListener("click", async () => {{
                await fetch("/api/auth/logout", {{ method: "POST" }});
                window.location.href = "/login";
              }});
            }}
          }}
        }} catch (err) {{}}
      }}
      if ({str(model.is_authenticated()).lower()}) {{
        checkAuthStatus();
      }}
    </script>
  </div>
</Layout>
"""


def render_fullstack_wrangler_toml(product_id: str) -> str:
    """Renders Wrangler configuration bound to Cloudflare D1 database."""
    return f"""name = "{product_id}"
pages_build_output_dir = "dist"
compatibility_date = "2024-09-01"

[[d1_databases]]
binding = "DB"
database_name = "{product_id.replace('-', '_')}_db"
database_id = "preview-{product_id}-d1"
migrations_dir = "db/migrations"
"""


def render_server_auth_ts(model: DomainModel) -> str:
    """Renders server auth helper with Web Crypto SHA-256 and HttpOnly session cookies."""
    auth_req = model.auth_requirement
    tenant_table = auth_req.tenant_table_name or "organizations"
    tenant_fk = auth_req.tenant_fk_field or "organization_id"

    return f"""// Cloudflare Pages Functions Authentication & Tenant Isolation Middleware
// Implements Web Crypto SHA-256 session token hashing, HttpOnly cookie resolution,
// and strict server-side row-level isolation context.

import {{ getD1Database, jsonResponse, type EventContext }} from "./db";

export interface User {{
  id: string;
  email: string;
  name: string;
  created_at: string;
}}

export interface Tenant {{
  id: string;
  name: string;
  slug: string;
  owner_id: string;
}}

export interface Membership {{
  id: string;
  user_id: string;
  {tenant_fk}: string;
  role: "owner" | "admin" | "member";
}}

export interface AuthContext {{
  authenticated: boolean;
  user: User | null;
  tenant: Tenant | null;
  membership: Membership | null;
  role: string | null;
  permissions: string[];
  response?: Response;
}}

export async function hashPassword(password: string): Promise<string> {{
  const encoder = new TextEncoder();
  const data = encoder.encode(password + "_trendnotify_salt_v21");
  const hashBuffer = await crypto.subtle.digest("SHA-256", data);
  const hashArray = Array.from(new Uint8Array(hashBuffer));
  return hashArray.map(b => b.toString(16).padStart(2, "0")).join("");
}}

export async function hashToken(token: string): Promise<string> {{
  const encoder = new TextEncoder();
  const data = encoder.encode(token);
  const hashBuffer = await crypto.subtle.digest("SHA-256", data);
  const hashArray = Array.from(new Uint8Array(hashBuffer));
  return hashArray.map(b => b.toString(16).padStart(2, "0")).join("");
}}

export function parseCookies(cookieHeader: string | null): Record<string, string> {{
  if (!cookieHeader) return {{}};
  const cookies: Record<string, string> = {{}};
  cookieHeader.split(";").forEach(part => {{
    const [key, ...vals] = part.trim().split("=");
    if (key) cookies[key] = decodeURIComponent(vals.join("="));
  }});
  return cookies;
}}

export function createSessionCookie(token: string, maxAge = 604800): string {{
  return `session_token=${{token}}; HttpOnly; Path=/; SameSite=Lax; Max-Age=${{maxAge}}`;
}}

export function clearSessionCookie(): string {{
  return "session_token=; HttpOnly; Path=/; SameSite=Lax; Max-Age=0";
}}

export async function getAuthenticatedContext(
  context: EventContext,
  options: {{ requireAuth?: boolean; requiredRole?: string }} = {{}}
): Promise<AuthContext> {{
  const cookieHeader = context.request.headers.get("Cookie");
  const authHeader = context.request.headers.get("Authorization");
  const cookies = parseCookies(cookieHeader);

  let token = cookies["session_token"];
  if (!token && authHeader && authHeader.startsWith("Bearer ")) {{
    token = authHeader.substring(7).trim();
  }}

  if (!token) {{
    if (options.requireAuth) {{
      return {{
        authenticated: false,
        user: null,
        tenant: null,
        membership: null,
        role: null,
        permissions: [],
        response: jsonResponse({{ success: false, error: "Unauthorized: session required" }}, 401),
      }};
    }}
    return {{ authenticated: false, user: null, tenant: null, membership: null, role: null, permissions: [] }};
  }}

  const db = getD1Database(context.env);
  if (!db) {{
    // Standalone fallback for test environments without D1 binding
    const mockUser: User = {{ id: "usr_mock_001", email: "user@example.com", name: "Mock User", created_at: new Date().toISOString() }};
    const mockTenant: Tenant = {{ id: "org_mock_001", name: "Primary Organization", slug: "primary-org", owner_id: "usr_mock_001" }};
    const mockMembership: Membership = {{ id: "mem_mock_001", user_id: "usr_mock_001", {tenant_fk}: "org_mock_001", role: "owner" }};
    return {{
      authenticated: true,
      user: mockUser,
      tenant: mockTenant,
      membership: mockMembership,
      role: "owner",
      permissions: ["read", "create", "update", "delete", "manage_members"],
    }};
  }}

  const tokenHash = await hashToken(token);
  const session = await db.prepare(
    'SELECT * FROM "sessions" WHERE "token_hash" = ? AND "expires_at" > ?'
  ).bind(tokenHash, new Date().toISOString()).first<any>();

  if (!session) {{
    return {{
      authenticated: false,
      user: null,
      tenant: null,
      membership: null,
      role: null,
      permissions: [],
      response: jsonResponse({{ success: false, error: "Unauthorized: invalid or expired session" }}, 401),
    }};
  }}

  const user = await db.prepare(
    'SELECT "id", "email", "name", "created_at" FROM "users" WHERE "id" = ?'
  ).bind(session.user_id).first<User>();

  if (!user) {{
    return {{
      authenticated: false,
      user: null,
      tenant: null,
      membership: null,
      role: null,
      permissions: [],
      response: jsonResponse({{ success: false, error: "Unauthorized: user not found" }}, 401),
    }};
  }}

  // Resolve tenant and membership
  const membership = await db.prepare(
    'SELECT * FROM "memberships" WHERE "user_id" = ? LIMIT 1'
  ).bind(user.id).first<any>();

  let tenant: Tenant | null = null;
  let role = "member";
  if (membership) {{
    role = membership.role || "member";
    const tenantId = membership.{tenant_fk} || membership.organization_id || membership.workspace_id || membership.team_id;
    if (tenantId) {{
      tenant = await db.prepare(
        'SELECT * FROM "{tenant_table}" WHERE "id" = ?'
      ).bind(tenantId).first<Tenant>();
    }}
  }}

  const permissions = role === "owner"
    ? ["read", "create", "update", "delete", "manage_members"]
    : role === "admin"
      ? ["read", "create", "update", "manage_members"]
      : ["read", "create"];

  if (options.requiredRole && role !== options.requiredRole && role !== "owner") {{
    return {{
      authenticated: true,
      user,
      tenant,
      membership,
      role,
      permissions,
      response: jsonResponse({{ success: false, error: "Forbidden: insufficient role permissions" }}, 403),
    }};
  }}

  return {{
    authenticated: true,
    user,
    tenant,
    membership,
    role,
    permissions,
  }};
}}
"""


def render_auth_register_ts(model: DomainModel) -> str:
    """Renders /api/auth/register endpoint."""
    auth_req = model.auth_requirement
    tenant_table = auth_req.tenant_table_name or "organizations"
    tenant_fk = auth_req.tenant_fk_field or "organization_id"
    is_multi_tenant = auth_req.is_multi_tenant()

    return f"""// Cloudflare Pages Function: /api/auth/register
import {{ getD1Database, jsonResponse, type EventContext }} from "../../src/server/db";
import {{ hashPassword, hashToken, createSessionCookie }} from "../../src/server/auth";

export async function onRequestOptions(): Promise<Response> {{
  return new Response(null, {{
    status: 204,
    headers: {{
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type",
    }},
  }});
}}

export async function onRequestPost(context: EventContext): Promise<Response> {{
  try {{
    const db = getD1Database(context.env);
    let body: any;
    try {{
      body = await context.request.json();
    }} catch {{
      return jsonResponse({{ success: false, error: "Malformed JSON payload" }}, 400);
    }}

    const email = String(body.email || "").toLowerCase().trim();
    const password = String(body.password || "");
    const name = String(body.name || "").trim();
    const orgNameInput = String(body.organization_name || body.tenant_name || "").trim();

    if (!email || !password || !name) {{
      return jsonResponse({{ success: false, error: "Missing required fields: email, password, name" }}, 400);
    }}
    if (password.length < 6) {{
      return jsonResponse({{ success: false, error: "Password must be at least 6 characters" }}, 400);
    }}

    const userId = "usr_" + (typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID().replace(/-/g, "").substring(0, 16) : Math.random().toString(36).substring(2, 14));
    const now = new Date().toISOString();

    if (!db) {{
      const rawToken = "sess_mock_" + Math.random().toString(36).substring(2);
      return new Response(JSON.stringify({{
        success: true,
        data: {{ user: {{ id: userId, email, name }}, tenant_id: "org_default" }},
      }}), {{
        status: 201,
        headers: {{
          "Content-Type": "application/json",
          "Set-Cookie": createSessionCookie(rawToken),
        }},
      }});
    }}

    // Check duplicate
    const existing = await db.prepare('SELECT "id" FROM "users" WHERE "email" = ?').bind(email).first();
    if (existing) {{
      return jsonResponse({{ success: false, error: "Email already registered" }}, 400);
    }}

    const pwdHash = await hashPassword(password);
    await db.prepare(
      'INSERT INTO "users" ("id", "email", "password_hash", "name", "created_at", "updated_at") VALUES (?, ?, ?, ?, ?, ?)'
    ).bind(userId, email, pwdHash, name, now, now).run();

    let tenantId = "";
    if ({str(is_multi_tenant).lower()}) {{
      tenantId = "org_" + (typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID().replace(/-/g, "").substring(0, 16) : Math.random().toString(36).substring(2, 14));
      const orgName = orgNameInput || (name + "'s Organization");
      const slug = orgName.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") + "-" + tenantId.substring(4, 8);

      await db.prepare(
        'INSERT INTO "{tenant_table}" ("id", "name", "slug", "owner_id", "created_at", "updated_at") VALUES (?, ?, ?, ?, ?, ?)'
      ).bind(tenantId, orgName, slug, userId, now, now).run();

      const memId = "mem_" + (typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID().replace(/-/g, "").substring(0, 16) : Math.random().toString(36).substring(2, 14));
      await db.prepare(
        'INSERT INTO "memberships" ("id", "user_id", "{tenant_fk}", "role", "created_at") VALUES (?, ?, ?, ?, ?)'
      ).bind(memId, userId, tenantId, "owner", now).run();
    }}

    // Session
    const rawToken = typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID() : `tok_${{Date.now()}}_${{Math.random().toString(36).substring(2)}}`;
    const tokenHash = await hashToken(rawToken);
    const expiresAt = new Date(Date.now() + 7 * 86400 * 1000).toISOString();
    const sessionId = "sess_" + (typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID().replace(/-/g, "").substring(0, 16) : Math.random().toString(36).substring(2, 14));

    await db.prepare(
      'INSERT INTO "sessions" ("id", "user_id", "token_hash", "expires_at", "created_at") VALUES (?, ?, ?, ?, ?)'
    ).bind(sessionId, userId, tokenHash, expiresAt, now).run();

    return new Response(JSON.stringify({{
      success: true,
      data: {{
        user: {{ id: userId, email, name }},
        tenant_id: tenantId,
      }},
    }}), {{
      status: 201,
      headers: {{
        "Content-Type": "application/json",
        "Set-Cookie": createSessionCookie(rawToken),
      }},
    }});
  }} catch (err: any) {{
    return jsonResponse({{ success: false, error: err?.message || "Registration error" }}, 500);
  }}
}}
"""


def render_auth_login_ts(model: DomainModel) -> str:
    """Renders /api/auth/login endpoint."""
    return """// Cloudflare Pages Function: /api/auth/login
import { getD1Database, jsonResponse, type EventContext } from "../../src/server/db";
import { hashPassword, hashToken, createSessionCookie } from "../../src/server/auth";

export async function onRequestOptions(): Promise<Response> {
  return new Response(null, {
    status: 204,
    headers: {
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type",
    },
  });
}

export async function onRequestPost(context: EventContext): Promise<Response> {
  try {
    const db = getD1Database(context.env);
    let body: any;
    try {
      body = await context.request.json();
    } catch {
      return jsonResponse({ success: false, error: "Malformed JSON payload" }, 400);
    }

    const email = String(body.email || "").toLowerCase().trim();
    const password = String(body.password || "");

    if (!email || !password) {
      return jsonResponse({ success: false, error: "Email and password required" }, 400);
    }

    if (!db) {
      const rawToken = "sess_mock_" + Math.random().toString(36).substring(2);
      return new Response(JSON.stringify({ success: true, data: { user: { email } } }), {
        status: 200,
        headers: { "Content-Type": "application/json", "Set-Cookie": createSessionCookie(rawToken) },
      });
    }

    const pwdHash = await hashPassword(password);
    const user = await db.prepare(
      'SELECT "id", "email", "name" FROM "users" WHERE "email" = ? AND "password_hash" = ?'
    ).bind(email, pwdHash).first<any>();

    if (!user) {
      return jsonResponse({ success: false, error: "Invalid email or password" }, 401);
    }

    const rawToken = typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID() : `tok_${Date.now()}`;
    const tokenHash = await hashToken(rawToken);
    const expiresAt = new Date(Date.now() + 7 * 86400 * 1000).toISOString();
    const sessionId = "sess_" + (typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID().replace(/-/g, "").substring(0, 16) : Math.random().toString(36).substring(2, 14));

    await db.prepare(
      'INSERT INTO "sessions" ("id", "user_id", "token_hash", "expires_at", "created_at") VALUES (?, ?, ?, ?, ?)'
    ).bind(sessionId, user.id, tokenHash, expiresAt, new Date().toISOString()).run();

    return new Response(JSON.stringify({
      success: true,
      data: { user },
    }), {
      status: 200,
      headers: {
        "Content-Type": "application/json",
        "Set-Cookie": createSessionCookie(rawToken),
      },
    });
  } catch (err: any) {
    return jsonResponse({ success: false, error: err?.message || "Login error" }, 500);
  }
}
"""


def render_auth_logout_ts() -> str:
    """Renders /api/auth/logout endpoint."""
    return """// Cloudflare Pages Function: /api/auth/logout
import { getD1Database, jsonResponse, type EventContext } from "../../src/server/db";
import { parseCookies, hashToken, clearSessionCookie } from "../../src/server/auth";

export async function onRequestPost(context: EventContext): Promise<Response> {
  try {
    const cookies = parseCookies(context.request.headers.get("Cookie"));
    const token = cookies["session_token"];
    const db = getD1Database(context.env);

    if (token && db) {
      const tokenHash = await hashToken(token);
      await db.prepare('DELETE FROM "sessions" WHERE "token_hash" = ?').bind(tokenHash).run();
    }

    return new Response(JSON.stringify({ success: true, message: "Logged out successfully" }), {
      status: 200,
      headers: {
        "Content-Type": "application/json",
        "Set-Cookie": clearSessionCookie(),
      },
    });
  } catch (err: any) {
    return jsonResponse({ success: false, error: err?.message || "Logout error" }, 500);
  }
}
"""


def render_auth_me_ts(model: DomainModel) -> str:
    """Renders /api/auth/me endpoint returning current user and tenant identity."""
    return """// Cloudflare Pages Function: /api/auth/me
import { jsonResponse, type EventContext } from "../../src/server/db";
import { getAuthenticatedContext } from "../../src/server/auth";

export async function onRequestGet(context: EventContext): Promise<Response> {
  const auth = await getAuthenticatedContext(context, { requireAuth: true });
  if (!auth.authenticated) {
    return auth.response!;
  }
  return jsonResponse({
    success: true,
    data: {
      user: auth.user,
      tenant: auth.tenant,
      role: auth.role,
      permissions: auth.permissions,
    },
  });
}
"""


def render_login_astro(product_name: str, model: DomainModel, tokens: DesignSystemTokens) -> str:
    """Renders responsive Astro login page with design tokens."""
    return f"""---
import Layout from '../layouts/Layout.astro';
---

<Layout title="Sign In  -  {product_name}">
  <div class="min-h-screen bg-zinc-950 flex flex-col justify-center py-12 sm:px-6 lg:px-8">
    <div class="sm:mx-auto sm:w-full sm:max-w-md text-center space-y-2">
      <div class="inline-flex w-12 h-12 rounded-2xl bg-gradient-to-tr from-blue-600 to-indigo-500 items-center justify-center font-extrabold text-white text-lg shadow-xl shadow-blue-500/20 mb-2">
        {product_name[:2].upper()}
      </div>
      <h2 class="text-2xl sm:text-3xl font-bold tracking-tight text-white">Sign in to your account</h2>
      <p class="text-sm text-zinc-400">
        Or <a href="/register" class="font-medium text-blue-400 hover:text-blue-300 transition-colors">create a new organization workspace</a>
      </p>
    </div>

    <div class="mt-8 sm:mx-auto sm:w-full sm:max-w-md px-4">
      <div class="bg-zinc-900/60 border border-zinc-800/80 rounded-2xl p-6 sm:p-8 backdrop-blur-xl shadow-2xl">
        <form id="login-form" class="space-y-5">
          <div id="auth-error" class="hidden text-xs text-rose-400 bg-rose-500/10 border border-rose-500/20 p-3 rounded-lg font-medium"></div>

          <div>
            <label for="email" class="block text-xs font-semibold uppercase tracking-wider text-zinc-400 mb-1.5">Email address</label>
            <input
              id="email"
              name="email"
              type="email"
              autocomplete="email"
              required
              placeholder="you@company.com"
              class="w-full bg-zinc-900/90 border border-zinc-700/70 rounded-lg px-3.5 py-2.5 text-sm text-zinc-100 placeholder-zinc-500 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all"
            />
          </div>

          <div>
            <label for="password" class="block text-xs font-semibold uppercase tracking-wider text-zinc-400 mb-1.5">Password</label>
            <input
              id="password"
              name="password"
              type="password"
              autocomplete="current-password"
              required
              placeholder="********"
              class="w-full bg-zinc-900/90 border border-zinc-700/70 rounded-lg px-3.5 py-2.5 text-sm text-zinc-100 placeholder-zinc-500 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all"
            />
          </div>

          <button
            type="submit"
            id="login-btn"
            class="w-full bg-blue-600 hover:bg-blue-500 text-white font-semibold text-sm py-2.5 px-4 rounded-lg shadow-md shadow-blue-600/20 transition-all duration-150 active:scale-[0.98] flex items-center justify-center gap-2"
          >
            <span>Sign In to {product_name}</span>
          </button>
        </form>
      </div>
    </div>

    <script>
      const form = document.getElementById("login-form") as HTMLFormElement;
      const errorDiv = document.getElementById("auth-error") as HTMLDivElement;
      const btn = document.getElementById("login-btn") as HTMLButtonElement;

      form?.addEventListener("submit", async (e) => {{
        e.preventDefault();
        errorDiv.classList.add("hidden");
        btn.disabled = true;
        btn.innerText = "Signing in...";

        const formData = new FormData(form);
        const payload = Object.fromEntries(formData.entries());

        try {{
          const res = await fetch("/api/auth/login", {{
            method: "POST",
            headers: {{ "Content-Type": "application/json" }},
            body: JSON.stringify(payload),
          }});
          const json = await res.json();
          if (json.success) {{
            window.location.href = "/";
          }} else {{
            errorDiv.innerText = json.error || "Authentication failed";
            errorDiv.classList.remove("hidden");
          }}
        }} catch (err: any) {{
          errorDiv.innerText = err?.message || "Network error";
          errorDiv.classList.remove("hidden");
        }} finally {{
          btn.disabled = false;
          btn.innerText = "Sign In to {product_name}";
        }}
      }});
    </script>
  </div>
</Layout>
"""


def render_register_astro(product_name: str, model: DomainModel, tokens: DesignSystemTokens) -> str:
    """Renders responsive Astro register page with organization setup."""
    tenant_name = model.auth_requirement.tenant_entity_name or "Organization"
    return f"""---
import Layout from '../layouts/Layout.astro';
---

<Layout title="Register Workspace  -  {product_name}">
  <div class="min-h-screen bg-zinc-950 flex flex-col justify-center py-12 sm:px-6 lg:px-8">
    <div class="sm:mx-auto sm:w-full sm:max-w-md text-center space-y-2">
      <div class="inline-flex w-12 h-12 rounded-2xl bg-gradient-to-tr from-blue-600 to-indigo-500 items-center justify-center font-extrabold text-white text-lg shadow-xl shadow-blue-500/20 mb-2">
        {product_name[:2].upper()}
      </div>
      <h2 class="text-2xl sm:text-3xl font-bold tracking-tight text-white">Create your {tenant_name}</h2>
      <p class="text-sm text-zinc-400">
        Already have an account? <a href="/login" class="font-medium text-blue-400 hover:text-blue-300 transition-colors">Sign in here</a>
      </p>
    </div>

    <div class="mt-8 sm:mx-auto sm:w-full sm:max-w-md px-4">
      <div class="bg-zinc-900/60 border border-zinc-800/80 rounded-2xl p-6 sm:p-8 backdrop-blur-xl shadow-2xl">
        <form id="register-form" class="space-y-4">
          <div id="auth-error" class="hidden text-xs text-rose-400 bg-rose-500/10 border border-rose-500/20 p-3 rounded-lg font-medium"></div>

          <div>
            <label for="name" class="block text-xs font-semibold uppercase tracking-wider text-zinc-400 mb-1.5">Full Name</label>
            <input
              id="name"
              name="name"
              type="text"
              required
              placeholder="Jane Doe"
              class="w-full bg-zinc-900/90 border border-zinc-700/70 rounded-lg px-3.5 py-2.5 text-sm text-zinc-100 placeholder-zinc-500 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all"
            />
          </div>

          <div>
            <label for="organization_name" class="block text-xs font-semibold uppercase tracking-wider text-zinc-400 mb-1.5">{tenant_name} Name</label>
            <input
              id="organization_name"
              name="organization_name"
              type="text"
              required
              placeholder="Acme Corp"
              class="w-full bg-zinc-900/90 border border-zinc-700/70 rounded-lg px-3.5 py-2.5 text-sm text-zinc-100 placeholder-zinc-500 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all"
            />
          </div>

          <div>
            <label for="email" class="block text-xs font-semibold uppercase tracking-wider text-zinc-400 mb-1.5">Email address</label>
            <input
              id="email"
              name="email"
              type="email"
              autocomplete="email"
              required
              placeholder="jane@acme.com"
              class="w-full bg-zinc-900/90 border border-zinc-700/70 rounded-lg px-3.5 py-2.5 text-sm text-zinc-100 placeholder-zinc-500 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all"
            />
          </div>

          <div>
            <label for="password" class="block text-xs font-semibold uppercase tracking-wider text-zinc-400 mb-1.5">Password</label>
            <input
              id="password"
              name="password"
              type="password"
              autocomplete="new-password"
              required
              placeholder="At least 6 characters"
              class="w-full bg-zinc-900/90 border border-zinc-700/70 rounded-lg px-3.5 py-2.5 text-sm text-zinc-100 placeholder-zinc-500 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all"
            />
          </div>

          <button
            type="submit"
            id="register-btn"
            class="w-full bg-blue-600 hover:bg-blue-500 text-white font-semibold text-sm py-2.5 px-4 rounded-lg shadow-md shadow-blue-600/20 transition-all duration-150 active:scale-[0.98] flex items-center justify-center gap-2 mt-2"
          >
            <span>Create Account & Workspace</span>
          </button>
        </form>
      </div>
    </div>

    <script>
      const form = document.getElementById("register-form") as HTMLFormElement;
      const errorDiv = document.getElementById("auth-error") as HTMLDivElement;
      const btn = document.getElementById("register-btn") as HTMLButtonElement;

      form?.addEventListener("submit", async (e) => {{
        e.preventDefault();
        errorDiv.classList.add("hidden");
        btn.disabled = true;
        btn.innerText = "Creating workspace...";

        const formData = new FormData(form);
        const payload = Object.fromEntries(formData.entries());

        try {{
          const res = await fetch("/api/auth/register", {{
            method: "POST",
            headers: {{ "Content-Type": "application/json" }},
            body: JSON.stringify(payload),
          }});
          const json = await res.json();
          if (json.success) {{
            window.location.href = "/";
          }} else {{
            errorDiv.innerText = json.error || "Registration failed";
            errorDiv.classList.remove("hidden");
          }}
        }} catch (err: any) {{
          errorDiv.innerText = err?.message || "Network error";
          errorDiv.classList.remove("hidden");
        }} finally {{
          btn.disabled = false;
          btn.innerText = "Create Account & Workspace";
        }}
      }});
    </script>
  </div>
</Layout>
"""
