// Client-side API Service for ExpenseFlow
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

// --- Category API ---
export async function listCategorys(search?: string): Promise<ApiResponse<any[]>> {
  const q = search ? `?search=${encodeURIComponent(search)}` : '';
  return request<any[]>(`/categories${q}`);
}

export async function getCategory(id: string): Promise<ApiResponse<any>> {
  return request<any>(`/categories/${id}`);
}

export async function createCategory(data: Record<string, any>): Promise<ApiResponse<any>> {
  return request<any>(`/categories`, { method: 'POST', body: JSON.stringify(data) });
}

export async function updateCategory(id: string, data: Record<string, any>): Promise<ApiResponse<any>> {
  return request<any>(`/categories/${id}`, { method: 'PUT', body: JSON.stringify(data) });
}

export async function deleteCategory(id: string): Promise<ApiResponse<any>> {
  return request<any>(`/categories/${id}`, { method: 'DELETE' });
}

// --- Expense API ---
export async function listExpenses(search?: string): Promise<ApiResponse<any[]>> {
  const q = search ? `?search=${encodeURIComponent(search)}` : '';
  return request<any[]>(`/expenses${q}`);
}

export async function getExpense(id: string): Promise<ApiResponse<any>> {
  return request<any>(`/expenses/${id}`);
}

export async function createExpense(data: Record<string, any>): Promise<ApiResponse<any>> {
  return request<any>(`/expenses`, { method: 'POST', body: JSON.stringify(data) });
}

export async function updateExpense(id: string, data: Record<string, any>): Promise<ApiResponse<any>> {
  return request<any>(`/expenses/${id}`, { method: 'PUT', body: JSON.stringify(data) });
}

export async function deleteExpense(id: string): Promise<ApiResponse<any>> {
  return request<any>(`/expenses/${id}`, { method: 'DELETE' });
}
