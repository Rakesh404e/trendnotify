// Cloudflare Pages Function: /api/expenses
import { getD1Database, jsonResponse, type EventContext } from "../../src/server/db";

// Handle CORS preflight
export async function onRequestOptions(): Promise<Response> {
  return new Response(null, {
    status: 204,
    headers: {
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type, Authorization",
    },
  });
}

// GET /api/expenses - List records with optional filtering
export async function onRequestGet(context: EventContext): Promise<Response> {
  try {
    const db = getD1Database(context.env);
    const url = new URL(context.request.url);
    const search = url.searchParams.get("search")?.trim();

    if (!db) {
      // Fallback response for isolated previews without active D1 binding
      return jsonResponse({
        success: true,
        data: [],
        meta: { source: "preview-mock", total: 0 },
      });
    }

    let query = 'SELECT * FROM "expenses"';
    const params: any[] = [];

    if (search) {
      query += ' WHERE "title" LIKE ? OR "name" LIKE ?';
      params.push(`%${search}%`, `%${search}%`);
    }

    query += ' ORDER BY "created_at" DESC LIMIT 100';

    const stmt = db.prepare(query);
    const bound = params.length > 0 ? stmt.bind(...params) : stmt;
    const { results } = await bound.all();

    return jsonResponse({
      success: true,
      data: results || [],
      meta: { total: results?.length || 0 },
    });
  } catch (err: any) {
    return jsonResponse({ success: false, error: err?.message || "Internal server error" }, 500);
  }
}

// POST /api/expenses - Create record with validation
export async function onRequestPost(context: EventContext): Promise<Response> {
  try {
    const db = getD1Database(context.env);
    let body: any;
    try {
      body = await context.request.json();
    } catch {
      return jsonResponse({ success: false, error: "Malformed JSON payload" }, 400);
    }

    // Validation
    const missing: string[] = [];
  if (body.title === undefined || body.title === null || body.title === "") { missing.push("title"); }
  if (body.amount === undefined || body.amount === null || body.amount === "") { missing.push("amount"); }
  if (body.currency === undefined || body.currency === null || body.currency === "") { missing.push("currency"); }
  if (body.status === undefined || body.status === null || body.status === "") { missing.push("status"); }
  if (body.date === undefined || body.date === null || body.date === "") { missing.push("date"); }
    if (missing.length > 0) {
      return jsonResponse({
        success: false,
        error: "Validation failed",
        missing_fields: missing,
      }, 400);
    }

    const id = body.id || (typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID() : `item-${Date.now()}`);
    const createdAt = new Date().toISOString();

    if (!db) {
      // Echo created record for isolated preview mode
      const created = { ...body, id, created_at: createdAt, updated_at: createdAt };
      return jsonResponse({ success: true, data: created }, 201);
    }

    const cols = ['"id"', "title", "amount", "currency", "category_id", "status", "date", "notes", '"created_at"'];
    const placeholders = Array(cols.length).fill("?").join(", ");
    const values = [id, body.title, body.amount, body.currency, body.category_id, body.status, body.date, body.notes, createdAt];

    const insertSql = `INSERT INTO "expenses" (${cols.join(", ")}) VALUES (${placeholders})`;
    await db.prepare(insertSql).bind(...values).run();

    const created = { ...body, id, created_at: createdAt };
    return jsonResponse({ success: true, data: created }, 201);
  } catch (err: any) {
    return jsonResponse({ success: false, error: err?.message || "Database insert error" }, 500);
  }
}
