// Client-side API Service for Taskboard
import type { ApiResponse } from './types';

const BASE_URL = '/api';

async function request<T>(path: string, options: RequestInit = {}): Promise<ApiResponse<T>> {
  try {
    const res = await fetch(`${BASE_URL}${path}`, {
      headers: { 'Content-Type': 'application/json', ...options.headers },
      ...options,
    });
    return await res.json();
  } catch (err: any) {
    return { success: false, error: err?.message || 'Network error' };
  }
}

// --- Taskboard API ---
export async function listTaskboards(search?: string): Promise<ApiResponse<any[]>> {
  const q = search ? `?search=${encodeURIComponent(search)}` : '';
  return request<any[]>(`/taskboards${q}`);
}

export async function getTaskboard(id: string): Promise<ApiResponse<any>> {
  return request<any>(`/taskboards/${id}`);
}

export async function createTaskboard(data: Record<string, any>): Promise<ApiResponse<any>> {
  return request<any>(`/taskboards`, { method: 'POST', body: JSON.stringify(data) });
}

export async function updateTaskboard(id: string, data: Record<string, any>): Promise<ApiResponse<any>> {
  return request<any>(`/taskboards/${id}`, { method: 'PUT', body: JSON.stringify(data) });
}

export async function deleteTaskboard(id: string): Promise<ApiResponse<any>> {
  return request<any>(`/taskboards/${id}`, { method: 'DELETE' });
}
