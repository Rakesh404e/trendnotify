"use strict";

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
