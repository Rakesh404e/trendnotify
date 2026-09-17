/**
 * Core type definitions for TaskBoard web application.
 * Enforces strict type safety across components, state, and storage.
 */

export type TaskStatus = 'pending' | 'in_progress' | 'completed';
export type TaskPriority = 'low' | 'medium' | 'high' | 'critical';
export type TaskCategory = 'engineering' | 'qa' | 'security' | 'architecture';

export interface TaskItem {
  id: string;
  title: string;
  description: string;
  status: TaskStatus;
  priority: TaskPriority;
  category: TaskCategory;
  created_at: string;
  updated_at?: string;
}

export interface TaskFilterOptions {
  status?: TaskStatus | 'all';
  category?: TaskCategory;
  searchQuery?: string;
}

export interface ProjectStats {
  total: number;
  pending: number;
  inProgress: number;
  completed: number;
}
