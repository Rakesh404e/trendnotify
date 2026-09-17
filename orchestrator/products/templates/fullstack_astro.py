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


def render_api_entity_ts(entity: DomainEntity) -> str:
    """Generates a Cloudflare Pages Function endpoint for listing and creating entity records."""
    table = entity.table_name
    pk = entity.primary_key_field().name
    editable = entity.user_editable_fields()
    field_names = [f.name for f in entity.fields]

    val_checks: list[str] = []
    for f in editable:
        if not f.nullable:
            val_checks.append(f'  if (body.{f.name} === undefined || body.{f.name} === null || body.{f.name} === "") {{ missing.push("{f.name}"); }}')

    return f"""// Cloudflare Pages Function: /api/{table}
import {{ getD1Database, jsonResponse, type EventContext }} from "../../src/server/db";

// Handle CORS preflight
export async function onRequestOptions(): Promise<Response> {{
  return new Response(null, {{
    status: 204,
    headers: {{
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type, Authorization",
    }},
  }});
}}

// GET /api/{table} - List records with optional filtering
export async function onRequestGet(context: EventContext): Promise<Response> {{
  try {{
    const db = getD1Database(context.env);
    const url = new URL(context.request.url);
    const search = url.searchParams.get("search")?.trim();

    if (!db) {{
      // Fallback response for isolated previews without active D1 binding
      return jsonResponse({{
        success: true,
        data: [],
        meta: {{ source: "preview-mock", total: 0 }},
      }});
    }}

    let query = 'SELECT * FROM "{table}"';
    const params: any[] = [];

    if (search) {{
      query += ' WHERE "title" LIKE ? OR "name" LIKE ?';
      params.push(`%${{search}}%`, `%${{search}}%`);
    }}

    query += ' ORDER BY "created_at" DESC LIMIT 100';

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
      // Echo created record for isolated preview mode
      const created = {{ ...body, id, created_at: createdAt, updated_at: createdAt }};
      return jsonResponse({{ success: true, data: created }}, 201);
    }}

    const cols = ['"{pk}"', {", ".join([f'"{f.name}"' for f in editable])}, '"created_at"'];
    const placeholders = Array(cols.length).fill("?").join(", ");
    const values = [id, {", ".join([f'body.{f.name}' for f in editable])}, createdAt];

    const insertSql = `INSERT INTO "{table}" (${{cols.join(", ")}}) VALUES (${{placeholders}})`;
    await db.prepare(insertSql).bind(...values).run();

    const created = {{ ...body, id, created_at: createdAt }};
    return jsonResponse({{ success: true, data: created }}, 201);
  }} catch (err: any) {{
    return jsonResponse({{ success: false, error: err?.message || "Database insert error" }}, 500);
  }}
}}
"""


def render_api_entity_detail_ts(entity: DomainEntity) -> str:
    """Generates a Cloudflare Pages Function endpoint for entity detail, update, and delete."""
    table = entity.table_name
    pk = entity.primary_key_field().name
    editable = entity.user_editable_fields()

    update_clauses = [f'"{f.name}" = ?' for f in editable]
    update_vals = [f"body.{f.name}" for f in editable]

    return f"""// Cloudflare Pages Function: /api/{table}/[id]
import {{ getD1Database, jsonResponse, type EventContext }} from "../../../src/server/db";

export async function onRequestOptions(): Promise<Response> {{
  return new Response(null, {{
    status: 204,
    headers: {{
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, PUT, DELETE, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type, Authorization",
    }},
  }});
}}

// GET /api/{table}/:id
export async function onRequestGet(context: EventContext): Promise<Response> {{
  try {{
    const db = getD1Database(context.env);
    const id = context.params.id as string;

    if (!db) {{
      return jsonResponse({{ success: true, data: {{ id, name: "Sample Detail" }} }});
    }}

    const row = await db.prepare('SELECT * FROM "{table}" WHERE "{pk}" = ?').bind(id).first();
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

    const updatedAt = new Date().toISOString();
    const updateSql = 'UPDATE "{table}" SET {", ".join(update_clauses)}, "updated_at" = ? WHERE "{pk}" = ?';
    const params = [{", ".join(update_vals)}, updatedAt, id];

    const res = await db.prepare(updateSql).bind(...params).run();
    return jsonResponse({{ success: true, data: {{ ...body, id, updated_at: updatedAt }} }});
  }} catch (err: any) {{
    return jsonResponse({{ success: false, error: err?.message || "Update error" }}, 500);
  }}
}}

// DELETE /api/{table}/:id
export async function onRequestDelete(context: EventContext): Promise<Response> {{
  try {{
    const db = getD1Database(context.env);
    const id = context.params.id as string;

    if (db) {{
      await db.prepare('DELETE FROM "{table}" WHERE "{pk}" = ?').bind(id).run();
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
    primary_entity = model.entities[0]
    editable_fields = primary_entity.user_editable_fields()

    form_inputs: list[str] = []
    for f in editable_fields[:4]:  # Show top 4 editable fields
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

    return f"""---
import Layout from '../layouts/Layout.astro';
---

<Layout title="{product_name} · Modern Full-Stack Platform">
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
                  <span class="text-xs text-zinc-500">${{date}} · <code class="text-zinc-600">${{item.id}}</code></span>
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
