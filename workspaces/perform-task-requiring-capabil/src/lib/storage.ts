import type { TaskItem } from './types';

const STORAGE_KEY = 'trendnotify_perform-task-requiring-capabil_items';

/**
 * Type-safe storage abstraction for browser and server environments.
 */
export function getStoredTasks(): TaskItem[] {
  if (typeof window === 'undefined' || !window.localStorage) {
    return [];
  }
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed)) {
      return parsed as TaskItem[];
    }
  } catch (err) {
    console.error('Failed to parse items from localStorage:', err);
  }
  return [];
}

export function saveStoredTasks(tasks: TaskItem[]): boolean {
  if (typeof window === 'undefined' || !window.localStorage) {
    return false;
  }
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(tasks));
    return true;
  } catch (err) {
    console.error('Failed to persist items to localStorage:', err);
    return false;
  }
}
