// Cloudflare Pages Function: /api/performtaskrequiringcapabils/[id]
import { getD1Database, jsonResponse, type EventContext } from "../../../src/server/db";

export async function onRequestOptions(): Promise<Response> {
  return new Response(null, {
    status: 204,
    headers: {
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, PUT, DELETE, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type, Authorization",
    },
  });
}

// GET /api/performtaskrequiringcapabils/:id
export async function onRequestGet(context: EventContext): Promise<Response> {
  try {
    const db = getD1Database(context.env);
    const id = context.params.id as string;

    if (!db) {
      return jsonResponse({ success: true, data: { id, name: "Sample Detail" } });
    }

    const row = await db.prepare('SELECT * FROM "performtaskrequiringcapabils" WHERE "id" = ?').bind(id).first();
    if (!row) {
      return jsonResponse({ success: false, error: "Record not found" }, 404);
    }

    return jsonResponse({ success: true, data: row });
  } catch (err: any) {
    return jsonResponse({ success: false, error: err?.message || "Lookup error" }, 500);
  }
}

// PUT /api/performtaskrequiringcapabils/:id
export async function onRequestPut(context: EventContext): Promise<Response> {
  try {
    const db = getD1Database(context.env);
    const id = context.params.id as string;
    let body: any;
    try {
      body = await context.request.json();
    } catch {
      return jsonResponse({ success: false, error: "Malformed JSON payload" }, 400);
    }

    if (!db) {
      return jsonResponse({ success: true, data: { ...body, id } });
    }

    const updatedAt = new Date().toISOString();
    const updateSql = 'UPDATE "performtaskrequiringcapabils" SET "title" = ?, "description" = ?, "status" = ?, "priority" = ?, "updated_at" = ? WHERE "id" = ?';
    const params = [body.title, body.description, body.status, body.priority, updatedAt, id];

    const res = await db.prepare(updateSql).bind(...params).run();
    return jsonResponse({ success: true, data: { ...body, id, updated_at: updatedAt } });
  } catch (err: any) {
    return jsonResponse({ success: false, error: err?.message || "Update error" }, 500);
  }
}

// DELETE /api/performtaskrequiringcapabils/:id
export async function onRequestDelete(context: EventContext): Promise<Response> {
  try {
    const db = getD1Database(context.env);
    const id = context.params.id as string;

    if (db) {
      await db.prepare('DELETE FROM "performtaskrequiringcapabils" WHERE "id" = ?').bind(id).run();
    }

    return jsonResponse({ success: true, message: "Record deleted", id });
  } catch (err: any) {
    return jsonResponse({ success: false, error: err?.message || "Delete error" }, 500);
  }
}
