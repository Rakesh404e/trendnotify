// Client-side API Service for Cto Json Validation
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

// --- CtoJsonValidation API ---
export async function listCtoJsonValidations(search?: string): Promise<ApiResponse<any[]>> {
  const q = search ? `?search=${encodeURIComponent(search)}` : '';
  return request<any[]>(`/ctojsonvalidations${q}`);
}

export async function getCtoJsonValidation(id: string): Promise<ApiResponse<any>> {
  return request<any>(`/ctojsonvalidations/${id}`);
}

export async function createCtoJsonValidation(data: Record<string, any>): Promise<ApiResponse<any>> {
  return request<any>(`/ctojsonvalidations`, { method: 'POST', body: JSON.stringify(data) });
}

export async function updateCtoJsonValidation(id: string, data: Record<string, any>): Promise<ApiResponse<any>> {
  return request<any>(`/ctojsonvalidations/${id}`, { method: 'PUT', body: JSON.stringify(data) });
}

export async function deleteCtoJsonValidation(id: string): Promise<ApiResponse<any>> {
  return request<any>(`/ctojsonvalidations/${id}`, { method: 'DELETE' });
}
