/**
 * CampusPulse - Lightweight Client-Side Web Application
 * Self-contained demonstration product for campus student discovery.
 */
"use strict";

(function () {
  // State
  const state = {
    events: [
      {
        id: "evt-1",
        title: "Annual Hackathon 2026",
        category: "tech",
        date: "2026-10-14",
        time: "09:00 AM - 09:00 PM",
        location: "Engineering Atrium",
        description: "Join over 300 student hackers for a 12-hour build sprint. Mentorship, API workshops, free meals, and prizes provided.",
        organizer: "Computer Science Society"
      },
      {
        id: "evt-2",
        title: "Fall Career & Internship Fair",
        category: "academic",
        date: "2026-10-18",
        time: "10:00 AM - 03:00 PM",
        location: "Campus Sports Complex",
        description: "Connect with 50+ employers hiring for engineering, business, and creative summer internships and graduate roles.",
        organizer: "Career Development Office"
      },
      {
        id: "evt-3",
        title: "Inter-College Soccer Derby",
        category: "sports",
        date: "2026-10-21",
        time: "04:30 PM - 06:30 PM",
        location: "North Oval Field",
        description: "Come support the varsity soccer team in the seasonal rivalry derby match. Free merchandise for the first 100 students.",
        organizer: "Athletics Union"
      },
      {
        id: "evt-4",
        title: "Contemporary Student Art Exhibition",
        category: "arts",
        date: "2026-10-25",
        time: "05:00 PM - 08:00 PM",
        location: "Fine Arts Gallery, Building 4",
        description: "Showcasing student paintings, sculpture, photography, and interactive media. Opening night reception with refreshments.",
        organizer: "Visual Arts Collective"
      },
      {
        id: "evt-5",
        title: "Campus Acoustic Jam Session",
        category: "social",
        date: "2026-10-28",
        time: "06:00 PM - 09:00 PM",
        location: "Student Union Lounge",
        description: "Open mic acoustic music night. Bring your instrument or just relax and enjoy performances by fellow campus musicians.",
        organizer: "Music Appreciation Society"
      },
      {
        id: "evt-6",
        title: "AI & Society Ethics Roundtable",
        category: "academic",
        date: "2026-11-02",
        time: "02:00 PM - 04:00 PM",
        location: "Lecture Hall B",
        description: "Panel discussion with faculty and industry researchers exploring the societal and policy implications of autonomous systems.",
        organizer: "Philosophy & Computing Forum"
      }
    ],
    clubs: [
      {
        id: "clb-1",
        name: "Autonomous Robotics Club",
        category: "tech",
        meeting: "Tuesdays at 6:00 PM, Lab 302",
        contact: "robotics@campus.edu",
        description: "Hands-on projects covering microcontrollers, computer vision, ROS, and competitive rover design."
      },
      {
        id: "clb-2",
        name: "Campus Outdoors & Hiking",
        category: "sports",
        meeting: "Alternate Saturdays, 8:00 AM",
        contact: "outdoors@campus.edu",
        description: "Weekend trail hikes, bouldering trips, and camping getaways for students of all experience levels."
      },
      {
        id: "clb-3",
        name: "Debate & Public Policy Union",
        category: "academic",
        meeting: "Thursdays at 5:30 PM, Hall C",
        contact: "debate@campus.edu",
        description: "Parliamentary debate, competitive tournaments, and weekly discussions on public policy issues."
      },
      {
        id: "clb-4",
        name: "Campus Film Society",
        category: "arts",
        meeting: "Wednesdays at 7:00 PM, Cinema Room",
        contact: "films@campus.edu",
        description: "Weekly screenings of classic, indie, and international cinema followed by open discussion."
      }
    ],
    announcements: [
      {
        id: "anc-1",
        title: "Library 24/7 Extended Hours for Midterms",
        priority: "medium",
        date: "2026-10-10",
        content: "Starting next Monday, the Central Library will operate 24 hours daily with shuttle service running every 30 minutes until 3:00 AM."
      },
      {
        id: "anc-2",
        title: "Course Registration Deadline Approaching",
        priority: "high",
        date: "2026-10-12",
        content: "Deadline for adding or dropping second-half semester modules is this Friday at 5:00 PM. Please consult academic advisors if needed."
      },
      {
        id: "anc-3",
        title: "Student Health & Wellness Vaccinations",
        priority: "low",
        date: "2026-10-15",
        content: "Free seasonal flu vaccinations available for all enrolled students at the Student Health Center through November."
      }
    ],
    bookmarks: [],
    currentTab: "events",
    selectedCategory: "all",
    searchQuery: ""
  };

  // Storage
  function loadBookmarks() {
    try {
      const raw = localStorage.getItem("campuspulse_bookmarks");
      if (raw) {
        state.bookmarks = JSON.parse(raw);
      }
    } catch (e) {
      state.bookmarks = [];
    }
  }

  function saveBookmarks() {
    try {
      localStorage.setItem("campuspulse_bookmarks", JSON.stringify(state.bookmarks));
    } catch (e) {}
  }

  function toggleBookmark(id) {
    const idx = state.bookmarks.indexOf(id);
    if (idx >= 0) {
      state.bookmarks.splice(idx, 1);
    } else {
      state.bookmarks.push(id);
    }
    saveBookmarks();
    updateBookmarkBadge();
    renderCurrentTab();
  }

  function isBookmarked(id) {
    return state.bookmarks.includes(id);
  }

  function updateBookmarkBadge() {
    const el = document.getElementById("bookmark-count");
    if (el) {
      el.textContent = state.bookmarks.length.toString();
    }
  }

  // DOM Helpers (Safe sanitization)
  function createCard(item, type) {
    const card = document.createElement("div");
    card.className = "card";

    const header = document.createElement("div");
    header.className = "card-header";

    const title = document.createElement("h3");
    title.className = "card-title";
    title.textContent = item.title || item.name;
    header.appendChild(title);

    if (item.category) {
      const badge = document.createElement("span");
      badge.className = "badge";
      badge.textContent = item.category;
      header.appendChild(badge);
    }
    card.appendChild(header);

    const meta = document.createElement("div");
    meta.className = "card-meta";
    if (type === "events") {
      const d = document.createElement("span");
      d.textContent = `\u{1F4C5} ${item.date} \u2022 ${item.time}`;
      const loc = document.createElement("span");
      loc.textContent = `\u{1F4CD} ${item.location}`;
      meta.appendChild(d);
      meta.appendChild(loc);
    } else if (type === "clubs") {
      const meet = document.createElement("span");
      meet.textContent = `\u{1F552} ${item.meeting}`;
      const c = document.createElement("span");
      c.textContent = `\u2709 ${item.contact}`;
      meta.appendChild(meet);
      meta.appendChild(c);
    }
    card.appendChild(meta);

    const body = document.createElement("div");
    body.className = "card-body";
    body.textContent = item.description;
    card.appendChild(body);

    const footer = document.createElement("div");
    footer.className = "card-footer";

    if (type === "events") {
      const detailBtn = document.createElement("button");
      detailBtn.className = "btn-detail";
      detailBtn.textContent = "View Details";
      detailBtn.addEventListener("click", () => showEventModal(item));
      footer.appendChild(detailBtn);
    }

    const bookmarkBtn = document.createElement("button");
    bookmarkBtn.className = "btn-bookmark-icon" + (isBookmarked(item.id) ? " bookmarked" : "");
    bookmarkBtn.setAttribute("aria-label", "Toggle bookmark");
    bookmarkBtn.textContent = isBookmarked(item.id) ? "\u2605" : "\u2606";
    bookmarkBtn.addEventListener("click", () => toggleBookmark(item.id));
    footer.appendChild(bookmarkBtn);

    card.appendChild(footer);
    return card;
  }

  function renderEvents() {
    const list = document.getElementById("events-list");
    list.innerHTML = "";
    const filtered = state.events.filter(e => {
      const matchesCat = (state.selectedCategory === "all" || e.category === state.selectedCategory);
      const q = state.searchQuery.toLowerCase();
      const matchesSearch = !q || e.title.toLowerCase().includes(q) || e.description.toLowerCase().includes(q) || e.location.toLowerCase().includes(q);
      return matchesCat && matchesSearch;
    });

    toggleEmptyState(filtered.length === 0);
    filtered.forEach(e => list.appendChild(createCard(e, "events")));
  }

  function renderClubs() {
    const list = document.getElementById("clubs-list");
    list.innerHTML = "";
    const filtered = state.clubs.filter(c => {
      const matchesCat = (state.selectedCategory === "all" || c.category === state.selectedCategory);
      const q = state.searchQuery.toLowerCase();
      const matchesSearch = !q || c.name.toLowerCase().includes(q) || c.description.toLowerCase().includes(q);
      return matchesCat && matchesSearch;
    });

    toggleEmptyState(filtered.length === 0);
    filtered.forEach(c => list.appendChild(createCard(c, "clubs")));
  }

  function renderAnnouncements() {
    const list = document.getElementById("announcements-list");
    list.innerHTML = "";
    const q = state.searchQuery.toLowerCase();
    const filtered = state.announcements.filter(a => {
      return !q || a.title.toLowerCase().includes(q) || a.content.toLowerCase().includes(q);
    });

    toggleEmptyState(filtered.length === 0);
    filtered.forEach(a => {
      const card = document.createElement("div");
      card.className = `announcement-card priority-${a.priority}`;

      const h3 = document.createElement("h3");
      h3.textContent = a.title;
      card.appendChild(h3);

      const pDate = document.createElement("p");
      pDate.className = "card-meta";
      pDate.textContent = `Posted on ${a.date}`;
      card.appendChild(pDate);

      const pContent = document.createElement("p");
      pContent.className = "card-body";
      pContent.textContent = a.content;
      card.appendChild(pContent);

      list.appendChild(card);
    });
  }

  function renderBookmarks() {
    const list = document.getElementById("bookmarks-list");
    list.innerHTML = "";
    const bookmarkedEvents = state.events.filter(e => isBookmarked(e.id));
    const bookmarkedClubs = state.clubs.filter(c => isBookmarked(c.id));
    const all = [...bookmarkedEvents.map(e => ({ item: e, type: "events" })), ...bookmarkedClubs.map(c => ({ item: c, type: "clubs" }))];

    toggleEmptyState(all.length === 0);
    all.forEach(({ item, type }) => list.appendChild(createCard(item, type)));
  }

  function toggleEmptyState(isEmpty) {
    const emptyPanel = document.getElementById("empty-state");
    if (emptyPanel) {
      emptyPanel.style.display = isEmpty ? "block" : "none";
    }
  }

  function renderCurrentTab() {
    if (state.currentTab === "events") renderEvents();
    else if (state.currentTab === "clubs") renderClubs();
    else if (state.currentTab === "announcements") renderAnnouncements();
    else if (state.currentTab === "bookmarks") renderBookmarks();
  }

  // Modal
  let activeModalEvent = null;

  function showEventModal(event) {
    activeModalEvent = event;
    document.getElementById("modal-category").textContent = event.category;
    document.getElementById("modal-title").textContent = event.title;
    document.getElementById("modal-date").textContent = `\u{1F4C5} ${event.date}`;
    document.getElementById("modal-time").textContent = `\u{23F0} ${event.time}`;
    document.getElementById("modal-location").textContent = `\u{1F4CD} ${event.location}`;
    document.getElementById("modal-description").textContent = event.description;
    document.getElementById("modal-organizer").textContent = event.organizer;

    updateModalBookmarkBtn();
    document.getElementById("event-modal").style.display = "flex";
  }

  function closeEventModal() {
    document.getElementById("event-modal").style.display = "none";
    activeModalEvent = null;
  }

  function updateModalBookmarkBtn() {
    if (!activeModalEvent) return;
    const btn = document.getElementById("modal-bookmark-btn");
    const bookmarked = isBookmarked(activeModalEvent.id);
    btn.textContent = bookmarked ? "\u2605 Bookmarked" : "\u2606 Bookmark";
  }

  // Init
  function init() {
    loadBookmarks();
    updateBookmarkBadge();

    // Tabs
    document.querySelectorAll(".tab-btn").forEach(btn => {
      btn.addEventListener("click", e => {
        document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
        document.querySelectorAll(".tab-content").forEach(tc => tc.classList.remove("active"));

        btn.classList.add("active");
        state.currentTab = btn.dataset.tab;
        const target = document.getElementById(`${state.currentTab}-section`);
        if (target) target.classList.add("active");
        renderCurrentTab();
      });
    });

    // Categories
    document.querySelectorAll(".category-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".category-btn").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        state.selectedCategory = btn.dataset.category;
        renderCurrentTab();
      });
    });

    // Search
    const searchInput = document.getElementById("search-input");
    if (searchInput) {
      searchInput.addEventListener("input", e => {
        state.searchQuery = e.target.value.trim();
        renderCurrentTab();
      });
    }

    // Modal close
    const closeBtn = document.getElementById("modal-close-btn");
    if (closeBtn) closeBtn.addEventListener("click", closeEventModal);
    const modalBackdrop = document.getElementById("event-modal");
    if (modalBackdrop) {
      modalBackdrop.addEventListener("click", e => {
        if (e.target === modalBackdrop) closeEventModal();
      });
    }
    document.addEventListener("keydown", e => {
      if (e.key === "Escape") closeEventModal();
    });

    const modalBkm = document.getElementById("modal-bookmark-btn");
    if (modalBkm) {
      modalBkm.addEventListener("click", () => {
        if (activeModalEvent) {
          toggleBookmark(activeModalEvent.id);
          updateModalBookmarkBtn();
        }
      });
    }

    const resetBtn = document.getElementById("reset-filter-btn");
    if (resetBtn) {
      resetBtn.addEventListener("click", () => {
        state.selectedCategory = "all";
        state.searchQuery = "";
        if (searchInput) searchInput.value = "";
        document.querySelectorAll(".category-btn").forEach(b => {
          b.classList.toggle("active", b.dataset.category === "all");
        });
        renderCurrentTab();
      });
    }

    renderCurrentTab();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
