"""Reusable Production-Grade Web Application Template for Astro + TypeScript + Tailwind.

Provides a clean, accessible, type-safe foundation for web products generated
by TrendNotify CTO.
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)


LAYOUT_ASTRO = """---
interface Props {
  title: string;
  description?: string;
}

const { title, description = "Production-style web application built autonomously with TrendNotify CTO." } = Astro.props;
---

<!DOCTYPE html>
<html lang="en" class="h-full bg-slate-900 text-slate-100">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="description" content={description} />
  <meta http-equiv="Content-Security-Policy" content="default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; img-src 'self' data:;" />
  <title>{title}</title>
  <link rel="stylesheet" href="/styles/global.css" />
</head>
<body class="flex flex-col min-h-screen">
  <header class="border-b border-slate-800 bg-slate-950/80 backdrop-blur sticky top-0 z-40">
    <div class="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between">
      <div class="flex items-center gap-3">
        <span class="text-2xl font-bold bg-gradient-to-r from-blue-400 to-indigo-400 bg-clip-text text-transparent">
          ⚡ TaskBoard
        </span>
        <span class="text-xs px-2 py-0.5 rounded-full bg-blue-500/10 text-blue-400 border border-blue-500/20 font-mono">
          Astro + TS + Tailwind
        </span>
      </div>
      <div class="flex items-center gap-4">
        <div id="connection-status" class="flex items-center gap-2 text-xs text-emerald-400">
          <span class="w-2 h-2 rounded-full bg-emerald-500 animate-pulse"></span>
          Operational
        </div>
      </div>
    </div>
  </header>

  <main class="flex-1 max-w-6xl w-full mx-auto px-4 sm:px-6 lg:px-8 py-8">
    <slot />
  </main>

  <footer class="border-t border-slate-800 bg-slate-950/50 py-6 text-center text-xs text-slate-500">
    <div class="max-w-6xl mx-auto px-4">
      Built autonomously by TrendNotify CTO &middot; Staged &amp; Preview Ready
    </div>
  </footer>
</body>
</html>
"""

INDEX_ASTRO = """---
import Layout from '../layouts/Layout.astro';
---

<Layout title="TaskBoard — Modern Task Orchestration">
  <div class="space-y-8">
    <!-- Top Action / Stats Bar -->
    <div class="bg-slate-800/60 border border-slate-700/60 rounded-xl p-6 shadow-sm">
      <div class="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
        <div>
          <h1 class="text-2xl font-semibold text-white tracking-tight">Project Tasks</h1>
          <p class="text-sm text-slate-400 mt-1">Manage, organize, and execute product deliverables with full type safety.</p>
        </div>
        <div class="flex items-center gap-3 w-full sm:w-auto">
          <button id="btn-open-modal" class="w-full sm:w-auto px-4 py-2 bg-blue-600 hover:bg-blue-500 text-white text-sm font-medium rounded-lg shadow-sm transition flex items-center justify-center gap-2">
            <span>+</span> Create Task
          </button>
        </div>
      </div>

      <!-- Filter Controls -->
      <div class="mt-6 pt-6 border-t border-slate-700/60 flex flex-wrap items-center justify-between gap-4">
        <div class="flex flex-wrap items-center gap-2" id="filter-buttons">
          <button class="filter-btn active px-3 py-1.5 rounded-lg text-xs font-medium bg-blue-600 text-white transition" data-filter="all">All Tasks (<span id="count-all">0</span>)</button>
          <button class="filter-btn px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-700/60 text-slate-300 hover:bg-slate-700 transition" data-filter="pending">Pending (<span id="count-pending">0</span>)</button>
          <button class="filter-btn px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-700/60 text-slate-300 hover:bg-slate-700 transition" data-filter="in_progress">In Progress (<span id="count-in_progress">0</span>)</button>
          <button class="filter-btn px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-700/60 text-slate-300 hover:bg-slate-700 transition" data-filter="completed">Completed (<span id="count-completed">0</span>)</button>
        </div>
        <div class="w-full sm:w-64">
          <input type="text" id="task-search" placeholder="Search tasks..." class="w-full px-3 py-1.5 bg-slate-900 border border-slate-700 rounded-lg text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500" />
        </div>
      </div>
    </div>

    <!-- State Panels -->
    <div id="loading-state" class="hidden text-center py-12">
      <div class="inline-block animate-spin w-8 h-8 border-4 border-blue-500 border-t-transparent rounded-full mb-3"></div>
      <p class="text-sm text-slate-400">Loading tasks...</p>
    </div>

    <div id="empty-state" class="hidden text-center py-16 bg-slate-800/30 border border-dashed border-slate-700 rounded-xl">
      <span class="text-4xl mb-3 block">📋</span>
      <h3 class="text-base font-medium text-slate-300">No tasks found</h3>
      <p class="text-xs text-slate-500 mt-1 max-w-sm mx-auto">Get started by creating your first product task, or adjust your active search and filter criteria.</p>
    </div>

    <div id="error-state" class="hidden p-4 rounded-xl bg-red-500/10 border border-red-500/20 text-red-400 text-sm flex items-center justify-between">
      <span id="error-message">An error occurred while managing tasks.</span>
      <button id="btn-dismiss-error" class="text-xs underline hover:text-red-300">Dismiss</button>
    </div>

    <!-- Task Cards Grid -->
    <div id="tasks-grid" class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4"></div>
  </div>

  <!-- Create Task Modal -->
  <div id="task-modal" class="hidden fixed inset-0 z-50 bg-slate-950/80 backdrop-blur-sm flex items-center justify-center p-4">
    <div class="bg-slate-800 border border-slate-700 rounded-xl max-w-md w-full p-6 shadow-2xl space-y-4">
      <div class="flex items-center justify-between">
        <h3 class="text-lg font-semibold text-white">Create New Task</h3>
        <button id="btn-close-modal" class="text-slate-400 hover:text-white">&times;</button>
      </div>
      <form id="create-task-form" class="space-y-4">
        <div>
          <label for="input-title" class="block text-xs font-medium text-slate-300 mb-1">Task Title *</label>
          <input type="text" id="input-title" required class="w-full px-3 py-2 bg-slate-900 border border-slate-700 rounded-lg text-sm text-white focus:outline-none focus:border-blue-500" placeholder="e.g. Implement user authentication" />
        </div>
        <div>
          <label for="input-desc" class="block text-xs font-medium text-slate-300 mb-1">Description</label>
          <textarea id="input-desc" rows="3" class="w-full px-3 py-2 bg-slate-900 border border-slate-700 rounded-lg text-sm text-white focus:outline-none focus:border-blue-500" placeholder="Details and acceptance criteria..."></textarea>
        </div>
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label for="input-priority" class="block text-xs font-medium text-slate-300 mb-1">Priority</label>
            <select id="input-priority" class="w-full px-3 py-2 bg-slate-900 border border-slate-700 rounded-lg text-sm text-white focus:outline-none focus:border-blue-500">
              <option value="low">Low</option>
              <option value="medium" selected>Medium</option>
              <option value="high">High</option>
              <option value="critical">Critical</option>
            </select>
          </div>
          <div>
            <label for="input-category" class="block text-xs font-medium text-slate-300 mb-1">Category</label>
            <select id="input-category" class="w-full px-3 py-2 bg-slate-900 border border-slate-700 rounded-lg text-sm text-white focus:outline-none focus:border-blue-500">
              <option value="engineering" selected>Engineering</option>
              <option value="qa">QA / Testing</option>
              <option value="security">Security</option>
              <option value="architecture">Architecture</option>
            </select>
          </div>
        </div>
        <div class="pt-2 flex items-center justify-end gap-3">
          <button type="button" id="btn-cancel-task" class="px-4 py-2 rounded-lg text-sm font-medium bg-slate-700 text-slate-300 hover:bg-slate-600 transition">Cancel</button>
          <button type="submit" class="px-4 py-2 rounded-lg text-sm font-medium bg-blue-600 hover:bg-blue-500 text-white transition">Save Task</button>
        </div>
      </form>
    </div>
  </div>

  <script src="/scripts/app.js" type="module"></script>
</Layout>
"""

GLOBAL_CSS = """@tailwind base;
@tailwind components;
@tailwind utilities;

:root {
  --color-primary: #3b82f6;
  --color-surface: #1e293b;
  --color-bg: #0f172a;
}

body {
  margin: 0;
  font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  -webkit-font-smoothing: antialiased;
}
"""

APP_JS = """"use strict";

// TaskBoard Client Controller & Local Persistence
const STORAGE_KEY = "trendnotify_taskboard_items";

const DEFAULT_TASKS = [
  {
    id: "task-1",
    title: "Configure Strict TypeScript & Tailwind Architecture",
    description: "Initialize workspace with Astro tsconfig strict rules and Tailwind plugins.",
    status: "completed",
    priority: "high",
    category: "architecture",
    created_at: new Date(Date.now() - 3600000).toISOString()
  },
  {
    id: "task-2",
    title: "Implement Accessible Component Hierarchy",
    description: "Build semantic Layout, FilterBar, and TaskCard components with ARIA tags.",
    status: "in_progress",
    priority: "medium",
    category: "engineering",
    created_at: new Date(Date.now() - 1800000).toISOString()
  },
  {
    id: "task-3",
    title: "Validate Cloudflare Pages Preview Integration",
    description: "Ensure Wrangler configuration is verified and preview endpoint returns 200.",
    status: "pending",
    priority: "critical",
    category: "qa",
    created_at: new Date().toISOString()
  }
];

class TaskBoardApp {
  constructor() {
    this.tasks = this.loadTasks();
    this.currentFilter = "all";
    this.searchQuery = "";
    this.initElements();
    this.bindEvents();
    this.render();
  }

  loadTasks() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed) && parsed.length > 0) return parsed;
      }
    } catch (err) {
      console.warn("Could not load tasks from localStorage:", err);
    }
    return [...DEFAULT_TASKS];
  }

  saveTasks() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(this.tasks));
    } catch (err) {
      console.warn("Could not save tasks:", err);
    }
  }

  initElements() {
    this.grid = document.getElementById("tasks-grid");
    this.emptyState = document.getElementById("empty-state");
    this.loadingState = document.getElementById("loading-state");
    this.errorState = document.getElementById("error-state");
    this.modal = document.getElementById("task-modal");
    this.form = document.getElementById("create-task-form");
    this.searchInput = document.getElementById("task-search");
    this.countAll = document.getElementById("count-all");
    this.countPending = document.getElementById("count-pending");
    this.countInProgress = document.getElementById("count-in_progress");
    this.countCompleted = document.getElementById("count-completed");
  }

  bindEvents() {
    document.getElementById("btn-open-modal")?.addEventListener("click", () => this.openModal());
    document.getElementById("btn-close-modal")?.addEventListener("click", () => this.closeModal());
    document.getElementById("btn-cancel-task")?.addEventListener("click", () => this.closeModal());

    this.form?.addEventListener("submit", (e) => this.handleCreateTask(e));
    this.searchInput?.addEventListener("input", (e) => {
      this.searchQuery = e.target.value.toLowerCase();
      this.render();
    });

    document.querySelectorAll(".filter-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".filter-btn").forEach((b) => {
          b.classList.remove("active", "bg-blue-600", "text-white");
          b.classList.add("bg-slate-700/60", "text-slate-300");
        });
        btn.classList.add("active", "bg-blue-600", "text-white");
        btn.classList.remove("bg-slate-700/60", "text-slate-300");
        this.currentFilter = btn.getAttribute("data-filter") || "all";
        this.render();
      });
    });

    document.getElementById("btn-dismiss-error")?.addEventListener("click", () => {
      this.errorState?.classList.add("hidden");
    });
  }

  openModal() {
    this.modal?.classList.remove("hidden");
  }

  closeModal() {
    this.modal?.classList.add("hidden");
    this.form?.reset();
  }

  handleCreateTask(e) {
    e.preventDefault();
    const title = document.getElementById("input-title")?.value.trim();
    const description = document.getElementById("input-desc")?.value.trim() || "";
    const priority = document.getElementById("input-priority")?.value || "medium";
    const category = document.getElementById("input-category")?.value || "engineering";

    if (!title) return;

    const newTask = {
      id: "task-" + Date.now(),
      title,
      description,
      status: "pending",
      priority,
      category,
      created_at: new Date().toISOString()
    };

    this.tasks.unshift(newTask);
    this.saveTasks();
    this.closeModal();
    this.render();
  }

  toggleTaskStatus(id) {
    const task = this.tasks.find((t) => t.id === id);
    if (!task) return;

    if (task.status === "pending") task.status = "in_progress";
    else if (task.status === "in_progress") task.status = "completed";
    else task.status = "pending";

    this.saveTasks();
    this.render();
  }

  deleteTask(id) {
    this.tasks = this.tasks.filter((t) => t.id !== id);
    this.saveTasks();
    this.render();
  }

  render() {
    const filtered = this.tasks.filter((task) => {
      const matchesFilter = this.currentFilter === "all" || task.status === this.currentFilter;
      const matchesSearch = !this.searchQuery ||
        task.title.toLowerCase().includes(this.searchQuery) ||
        task.description.toLowerCase().includes(this.searchQuery);
      return matchesFilter && matchesSearch;
    });

    // Update Counts
    if (this.countAll) this.countAll.textContent = this.tasks.length;
    if (this.countPending) this.countPending.textContent = this.tasks.filter((t) => t.status === "pending").length;
    if (this.countInProgress) this.countInProgress.textContent = this.tasks.filter((t) => t.status === "in_progress").length;
    if (this.countCompleted) this.countCompleted.textContent = this.tasks.filter((t) => t.status === "completed").length;

    if (!this.grid) return;
    this.grid.innerHTML = "";

    if (filtered.length === 0) {
      this.emptyState?.classList.remove("hidden");
    } else {
      this.emptyState?.classList.add("hidden");
      filtered.forEach((task) => {
        const card = document.createElement("div");
        card.className = "bg-slate-800/80 border border-slate-700/80 rounded-xl p-5 flex flex-col justify-between transition hover:border-slate-600";

        const priorityColors = {
          low: "bg-slate-500/10 text-slate-400 border-slate-500/20",
          medium: "bg-blue-500/10 text-blue-400 border-blue-500/20",
          high: "bg-amber-500/10 text-amber-400 border-amber-500/20",
          critical: "bg-rose-500/10 text-rose-400 border-rose-500/20",
        };

        const statusBadges = {
          pending: "text-slate-400 bg-slate-700/40",
          in_progress: "text-amber-300 bg-amber-500/20",
          completed: "text-emerald-300 bg-emerald-500/20",
        };

        const priClass = priorityColors[task.priority] || priorityColors.medium;
        const statClass = statusBadges[task.status] || statusBadges.pending;

        card.innerHTML = `
          <div>
            <div class="flex items-center justify-between gap-2 mb-2">
              <span class="text-xs font-mono uppercase px-2 py-0.5 rounded border ${priClass}">
                ${escapeHtml(task.priority)}
              </span>
              <span class="text-xs px-2 py-0.5 rounded ${statClass}">
                ${escapeHtml(task.status.replace("_", " "))}
              </span>
            </div>
            <h4 class="text-base font-semibold text-white mb-1.5">${escapeHtml(task.title)}</h4>
            <p class="text-xs text-slate-400 leading-relaxed mb-4">${escapeHtml(task.description)}</p>
          </div>
          <div class="pt-4 border-t border-slate-700/60 flex items-center justify-between gap-2 text-xs">
            <span class="text-slate-500 font-mono text-[11px]">${escapeHtml(task.category)}</span>
            <div class="flex items-center gap-2">
              <button class="btn-toggle text-blue-400 hover:text-blue-300 font-medium" data-id="${task.id}">
                ${task.status === "completed" ? "Reopen" : "Advance"}
              </button>
              <button class="btn-delete text-rose-400 hover:text-rose-300 font-medium" data-id="${task.id}">Delete</button>
            </div>
          </div>
        `;

        card.querySelector(".btn-toggle")?.addEventListener("click", () => this.toggleTaskStatus(task.id));
        card.querySelector(".btn-delete")?.addEventListener("click", () => this.deleteTask(task.id));

        this.grid.appendChild(card);
      });
    }
  }
}

function escapeHtml(str) {
  const div = document.createElement("div");
  div.textContent = str;
  return div.innerHTML;
}

document.addEventListener("DOMContentLoaded", () => {
  new TaskBoardApp();
});
"""

TYPES_TS = """/**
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
"""

STORAGE_TS = """import type { TaskItem } from './types';

const STORAGE_KEY = 'trendnotify_taskboard_items';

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
    console.error('Failed to parse tasks from localStorage:', err);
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
    console.error('Failed to persist tasks to localStorage:', err);
    return false;
  }
}
"""


def render_layout_astro(product_name: str = "TaskBoard", product_id: str = "taskboard") -> str:
    if product_id == "taskboard":
        return LAYOUT_ASTRO
    return f"""---
interface Props {{
  title: string;
  description?: string;
}}

const {{ title, description = "Production-style web application built autonomously with TrendNotify CTO." }} = Astro.props;
---

<!DOCTYPE html>
<html lang="en" class="h-full bg-slate-900 text-slate-100">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="description" content={{description}} />
  <meta http-equiv="Content-Security-Policy" content="default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; img-src 'self' data:;" />
  <title>{{title}}</title>
  <link rel="stylesheet" href="/styles/global.css" />
</head>
<body class="flex flex-col min-h-screen">
  <header class="border-b border-slate-800 bg-slate-950/80 backdrop-blur sticky top-0 z-40">
    <div class="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between">
      <div class="flex items-center gap-3">
        <span class="text-2xl font-bold bg-gradient-to-r from-blue-400 to-indigo-400 bg-clip-text text-transparent">
          ⚡ {product_name}
        </span>
        <span class="text-xs px-2 py-0.5 rounded-full bg-blue-500/10 text-blue-400 border border-blue-500/20 font-mono">
          Astro + TS + Tailwind
        </span>
      </div>
      <div class="flex items-center gap-4">
        <div id="connection-status" class="flex items-center gap-2 text-xs text-emerald-400">
          <span class="w-2 h-2 rounded-full bg-emerald-500 animate-pulse"></span>
          Operational
        </div>
      </div>
    </div>
  </header>

  <main class="flex-1 max-w-6xl w-full mx-auto px-4 sm:px-6 lg:px-8 py-8">
    <slot />
  </main>

  <footer class="border-t border-slate-800 bg-slate-950/50 py-6 text-center text-xs text-slate-500">
    <div class="max-w-6xl mx-auto px-4">
      Built autonomously by TrendNotify CTO &middot; Staged &amp; Preview Ready
    </div>
  </footer>
</body>
</html>
"""


def render_index_astro(product_name: str = "TaskBoard", mission: str = "", product_id: str = "taskboard") -> str:
    if product_id == "taskboard":
        return INDEX_ASTRO
    clean_desc = mission or f"Production-grade {product_name} service built with Astro, Tailwind, and TypeScript."
    return f"""---
import Layout from '../layouts/Layout.astro';
---

<Layout title="{product_name} — Modern Web Application">
  <div class="space-y-8">
    <!-- Top Action / Stats Bar -->
    <div class="bg-slate-800/60 border border-slate-700/60 rounded-xl p-6 shadow-sm">
      <div class="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
        <div>
          <h1 class="text-2xl font-semibold text-white tracking-tight">{product_name}</h1>
          <p class="text-sm text-slate-400 mt-1">{clean_desc}</p>
        </div>
        <div class="flex items-center gap-3 w-full sm:w-auto">
          <button id="btn-open-modal" class="w-full sm:w-auto px-4 py-2 bg-blue-600 hover:bg-blue-500 text-white text-sm font-medium rounded-lg shadow-sm transition flex items-center justify-center gap-2">
            <span>+</span> Create Item
          </button>
        </div>
      </div>

      <!-- Filter Controls -->
      <div class="mt-6 pt-6 border-t border-slate-700/60 flex flex-wrap items-center justify-between gap-4">
        <div class="flex flex-wrap items-center gap-2" id="filter-buttons">
          <button class="filter-btn active px-3 py-1.5 rounded-lg text-xs font-medium bg-blue-600 text-white transition" data-filter="all">All Items (<span id="count-all">0</span>)</button>
          <button class="filter-btn px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-700/60 text-slate-300 hover:bg-slate-700 transition" data-filter="pending">Pending (<span id="count-pending">0</span>)</button>
          <button class="filter-btn px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-700/60 text-slate-300 hover:bg-slate-700 transition" data-filter="in_progress">In Progress (<span id="count-in_progress">0</span>)</button>
          <button class="filter-btn px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-700/60 text-slate-300 hover:bg-slate-700 transition" data-filter="completed">Completed (<span id="count-completed">0</span>)</button>
        </div>
        <div class="w-full sm:w-64">
          <input type="text" id="task-search" placeholder="Search items..." class="w-full px-3 py-1.5 bg-slate-900 border border-slate-700 rounded-lg text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500" />
        </div>
      </div>
    </div>

    <!-- State Panels -->
    <div id="loading-state" class="hidden text-center py-12">
      <div class="inline-block animate-spin w-8 h-8 border-4 border-blue-500 border-t-transparent rounded-full mb-3"></div>
      <p class="text-sm text-slate-400">Loading items...</p>
    </div>

    <div id="empty-state" class="hidden text-center py-16 bg-slate-800/30 border border-dashed border-slate-700 rounded-xl">
      <span class="text-4xl mb-3 block">📋</span>
      <h3 class="text-base font-medium text-slate-300">No items found</h3>
      <p class="text-xs text-slate-500 mt-1 max-w-sm mx-auto">Get started by creating your first entry, or adjust your active search and filter criteria.</p>
    </div>

    <div id="error-state" class="hidden p-4 rounded-xl bg-red-500/10 border border-red-500/20 text-red-400 text-sm flex items-center justify-between">
      <span id="error-message">An error occurred while managing items.</span>
      <button id="btn-dismiss-error" class="text-xs underline hover:text-red-300">Dismiss</button>
    </div>

    <!-- Cards Grid -->
    <div id="tasks-grid" class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4"></div>
  </div>

  <!-- Create Modal -->
  <div id="task-modal" class="hidden fixed inset-0 z-50 bg-slate-950/80 backdrop-blur-sm flex items-center justify-center p-4">
    <div class="bg-slate-800 border border-slate-700 rounded-xl max-w-md w-full p-6 shadow-2xl space-y-4">
      <div class="flex items-center justify-between">
        <h3 class="text-lg font-semibold text-white">Create New Item</h3>
        <button id="btn-close-modal" class="text-slate-400 hover:text-white">&times;</button>
      </div>
      <form id="create-task-form" class="space-y-4">
        <div>
          <label for="input-title" class="block text-xs font-medium text-slate-300 mb-1">Title *</label>
          <input type="text" id="input-title" required class="w-full px-3 py-2 bg-slate-900 border border-slate-700 rounded-lg text-sm text-white focus:outline-none focus:border-blue-500" placeholder="e.g. Primary deliverable" />
        </div>
        <div>
          <label for="input-desc" class="block text-xs font-medium text-slate-300 mb-1">Description</label>
          <textarea id="input-desc" rows="3" class="w-full px-3 py-2 bg-slate-900 border border-slate-700 rounded-lg text-sm text-white focus:outline-none focus:border-blue-500" placeholder="Details and specifications..."></textarea>
        </div>
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label for="input-priority" class="block text-xs font-medium text-slate-300 mb-1">Priority</label>
            <select id="input-priority" class="w-full px-3 py-2 bg-slate-900 border border-slate-700 rounded-lg text-sm text-white focus:outline-none focus:border-blue-500">
              <option value="low">Low</option>
              <option value="medium" selected>Medium</option>
              <option value="high">High</option>
              <option value="critical">Critical</option>
            </select>
          </div>
          <div>
            <label for="input-category" class="block text-xs font-medium text-slate-300 mb-1">Category</label>
            <select id="input-category" class="w-full px-3 py-2 bg-slate-900 border border-slate-700 rounded-lg text-sm text-white focus:outline-none focus:border-blue-500">
              <option value="general">General</option>
              <option value="operations">Operations</option>
              <option value="engineering">Engineering</option>
              <option value="feature">Feature</option>
            </select>
          </div>
        </div>
        <div class="pt-2 flex items-center justify-end gap-3">
          <button type="button" id="btn-cancel-modal" class="px-4 py-2 text-sm text-slate-400 hover:text-white transition">Cancel</button>
          <button type="submit" class="px-4 py-2 bg-blue-600 hover:bg-blue-500 text-white text-sm font-medium rounded-lg shadow-sm transition">Create</button>
        </div>
      </form>
    </div>
  </div>

  <script is:inline src="/scripts/app.js"></script>
</Layout>
"""


def render_storage_ts(product_id: str = "taskboard") -> str:
    if product_id == "taskboard":
        return STORAGE_TS
    key = f"trendnotify_{product_id}_items"
    return f"""import type {{ TaskItem }} from './types';

const STORAGE_KEY = '{key}';

/**
 * Type-safe storage abstraction for browser and server environments.
 */
export function getStoredTasks(): TaskItem[] {{
  if (typeof window === 'undefined' || !window.localStorage) {{
    return [];
  }}
  try {{
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed)) {{
      return parsed as TaskItem[];
    }}
  }} catch (err) {{
    console.error('Failed to parse items from localStorage:', err);
  }}
  return [];
}}

export function saveStoredTasks(tasks: TaskItem[]): boolean {{
  if (typeof window === 'undefined' || !window.localStorage) {{
    return false;
  }}
  try {{
    localStorage.setItem(STORAGE_KEY, JSON.stringify(tasks));
    return true;
  }} catch (err) {{
    console.error('Failed to persist items to localStorage:', err);
    return false;
  }}
}}
"""


def write_web_astro_template(
    workspace_dir: Path | str,
    product_name: str = "TaskBoard",
    mission: str = "",
    product_id: str = "taskboard",
) -> list[str]:
    """Writes the full Astro + TypeScript + Tailwind template into the workspace."""
    ws = Path(workspace_dir)
    ws.mkdir(parents=True, exist_ok=True)

    created_files = []

    files_to_write = {
        ws / "src" / "layouts" / "Layout.astro": render_layout_astro(product_name, product_id),
        ws / "src" / "pages" / "index.astro": render_index_astro(product_name, mission, product_id),
        ws / "src" / "styles" / "global.css": GLOBAL_CSS,
        ws / "src" / "lib" / "types.ts": TYPES_TS,
        ws / "src" / "lib" / "storage.ts": render_storage_ts(product_id),
        ws / "public" / "styles" / "global.css": GLOBAL_CSS,
        ws / "public" / "scripts" / "app.js": APP_JS,
    }

    for p, content in files_to_write.items():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        rel = str(p.relative_to(ws))
        created_files.append(rel)

    return created_files
