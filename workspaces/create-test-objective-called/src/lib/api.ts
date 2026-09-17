// Client-side API Service for Create Test Objective Called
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

// --- CreateTestObjectiveCalled API ---
export async function listCreateTestObjectiveCalleds(search?: string): Promise<ApiResponse<any[]>> {
  const q = search ? `?search=${encodeURIComponent(search)}` : '';
  return request<any[]>(`/createtestobjectivecalleds${q}`);
}

export async function getCreateTestObjectiveCalled(id: string): Promise<ApiResponse<any>> {
  return request<any>(`/createtestobjectivecalleds/${id}`);
}

export async function createCreateTestObjectiveCalled(data: Record<string, any>): Promise<ApiResponse<any>> {
  return request<any>(`/createtestobjectivecalleds`, { method: 'POST', body: JSON.stringify(data) });
}

export async function updateCreateTestObjectiveCalled(id: string, data: Record<string, any>): Promise<ApiResponse<any>> {
  return request<any>(`/createtestobjectivecalleds/${id}`, { method: 'PUT', body: JSON.stringify(data) });
}

export async function deleteCreateTestObjectiveCalled(id: string): Promise<ApiResponse<any>> {
  return request<any>(`/createtestobjectivecalleds/${id}`, { method: 'DELETE' });
}
