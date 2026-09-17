// Client-side API Service for Perform Task Requiring Capabil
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

// --- PerformTaskRequiringCapabil API ---
export async function listPerformTaskRequiringCapabils(search?: string): Promise<ApiResponse<any[]>> {
  const q = search ? `?search=${encodeURIComponent(search)}` : '';
  return request<any[]>(`/performtaskrequiringcapabils${q}`);
}

export async function getPerformTaskRequiringCapabil(id: string): Promise<ApiResponse<any>> {
  return request<any>(`/performtaskrequiringcapabils/${id}`);
}

export async function createPerformTaskRequiringCapabil(data: Record<string, any>): Promise<ApiResponse<any>> {
  return request<any>(`/performtaskrequiringcapabils`, { method: 'POST', body: JSON.stringify(data) });
}

export async function updatePerformTaskRequiringCapabil(id: string, data: Record<string, any>): Promise<ApiResponse<any>> {
  return request<any>(`/performtaskrequiringcapabils/${id}`, { method: 'PUT', body: JSON.stringify(data) });
}

export async function deletePerformTaskRequiringCapabil(id: string): Promise<ApiResponse<any>> {
  return request<any>(`/performtaskrequiringcapabils/${id}`, { method: 'DELETE' });
}
