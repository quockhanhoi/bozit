(function () {
  // ─── Global Sidebar Configuration ──────────────────────────────────────
  const GLOBAL_CONFIG = {
    title: 'Minato',
    adminTitle: 'Admin',
    logoUrl: 'https://i.pinimg.com/originals/a5/5e/c1/a55ec17beeccf146477ae275d75f9156.gif'
  };

  const isAdmin = window.location.pathname.includes('/admin') || (typeof window.IS_ADMIN_PAGE !== 'undefined' && window.IS_ADMIN_PAGE);

  function initSidebar() {
    const container = document.getElementById('sidebar-container');
    if (!container) {
      console.warn('[Sidebar] Container #sidebar-container not found!');
      return;
    }

    const adminToken = localStorage.getItem('adminToken');
    const sessionToken = localStorage.getItem('session_token');

    if (isAdmin && !adminToken) {
      container.innerHTML = ''; 
      return;
    }

    const navLinks = isAdmin ? `
      <div class="sb-label">Navigation</div>
      <a href="#" class="sb-link active" data-tab="dashboard"><i class="fa-solid fa-gauge-high"></i> <span>Dashboard</span></a>
      <a href="#" class="sb-link" data-tab="users"><i class="fa-solid fa-users-gear"></i> <span>Manage Users</span></a>
      <a href="#" class="sb-link" data-tab="tokens"><i class="fa-solid fa-key"></i> <span>Token Pool</span></a>
      <a href="#" class="sb-link" data-tab="sessions"><i class="fa-solid fa-bolt"></i> <span>Active Sessions</span></a>
      <a href="#" class="sb-link" data-tab="keys"><i class="fa-solid fa-id-badge"></i> <span>API Keys</span></a>
      <a href="#" class="sb-link" data-tab="packages"><i class="fa-solid fa-boxes-stacked"></i> <span>Packages</span></a>
      <a href="#" class="sb-link" data-tab="announcements"><i class="fa-solid fa-bullhorn"></i> <span>Announcements</span></a>
      <a href="#" class="sb-link" data-tab="activity"><i class="fa-solid fa-list-check"></i> <span>Audit Logs</span></a>
    ` : `
      <div class="sb-label">Navigation</div>
      <a href="/dashboard" class="sb-link" data-path="/dashboard"><i class="fa-solid fa-house"></i> <span>Home</span></a>
      <a href="/user" class="sb-link" data-path="/user"><i class="fa-solid fa-id-card"></i> <span>Profiles</span></a>
      <a href="/fb-tool" class="sb-link" data-path="/fb-tool"><i class="fa-brands fa-facebook"></i> <span>Bot Tool</span></a>
    `;

    const getLogoHTML = (isMobile = false) => {
      const src = GLOBAL_CONFIG.logoUrl;
      const fallbackIcon = isAdmin ? 'fa-user-shield' : 'fa-crown';
      const fallbackColor = isAdmin ? 'inherit' : '#fbbf24';
      return `
        <img src="${src}" alt="Logo" onerror="this.style.display='none'; this.nextElementSibling.style.display='grid';">
        <div style="display:none; width:100%; height:100%; place-items:center; background:rgba(255,255,255,0.05);">
          <i class="fa-solid ${fallbackIcon}" style="color:${fallbackColor}"></i>
        </div>
      `;
    };

    const sidebarHTML = `
      <!-- MOBILE HEADER -->
      <header class="mobile-header">
        <button class="m-toggle-btn" id="sb-toggle-btn-mobile"><i class="fa-solid fa-bars-staggered"></i></button>
        <div class="m-brand">
          <div class="m-brand-icon">${getLogoHTML(true)}</div>
          <span>${isAdmin ? GLOBAL_CONFIG.adminTitle : GLOBAL_CONFIG.title} <span style="color:var(--sb-primary)">${isAdmin ? 'ADMIN' : 'Tool'}</span></span>
        </div>
        <div style="width:36px"></div> <!-- Spacer -->
      </header>

      <aside class="sb-wrapper" id="unified-sidebar">
        <button class="sb-toggle" id="sb-toggle-btn"><i class="fa-solid fa-chevron-left"></i></button>
        <div class="sb-head">
          <div class="sb-logo">${getLogoHTML()}</div>
          <div class="sb-brand">${isAdmin ? GLOBAL_CONFIG.adminTitle : GLOBAL_CONFIG.title} <span style="color:var(--sb-primary)">${isAdmin ? 'ADMIN' : 'Tool'}</span></div>
        </div>

        <nav class="sb-nav">
          ${navLinks}
          <div class="sb-label">Settings</div>
          ${isAdmin ? '<a href="/dashboard" class="sb-link"><i class="fa-solid fa-arrow-left"></i> <span>Exit Admin</span></a>' : ''}
          <a href="#" class="sb-link" id="sb-logout-btn"><i class="fa-solid fa-power-off"></i> <span>Logout</span></a>
        </nav>

        <div class="sb-user" id="sb-user-panel" style="opacity: 0; transition: opacity 0.5s;">
          <div class="sb-user-info">
            <div class="sb-avatar">${isAdmin ? '👷' : '👤'}</div>
            <div class="sb-details">
              <div class="sb-name" id="sb-display-name">---</div>
              <div class="sb-tier" id="sb-display-tier">${isAdmin ? 'OWNER' : 'GUEST'}</div>
            </div>
          </div>
        </div>
      </aside>

      <nav class="floating-bar">
        ${isAdmin ? `
          <a href="#" class="f-item active" data-tab="dashboard"><i class="fa-solid fa-house"></i><span>Home</span></a>
          <a href="#" class="f-item" data-tab="tokens"><i class="fa-solid fa-key"></i><span>Tokens</span></a>
          <a href="#" class="f-item" data-tab="sessions"><i class="fa-solid fa-bolt"></i><span>Live</span></a>
        ` : `
          <a href="/dashboard" class="f-item" data-path="/dashboard"><i class="fa-solid fa-house"></i><span>Home</span></a>
          <a href="/user" class="f-item" data-path="/user"><i class="fa-solid fa-id-card"></i><span>Profiles</span></a>
          <a href="/fb-tool" class="f-item" data-path="/fb-tool"><i class="fa-brands fa-facebook"></i><span>Bot</span></a>
        `}
      </nav>
    `;

    container.innerHTML = sidebarHTML;

    const sidebar = document.getElementById('unified-sidebar');
    const toggleBtn = document.getElementById('sb-toggle-btn');
    if (localStorage.getItem('sb_collapsed') === 'true' && sidebar) sidebar.classList.add('collapsed');

    if (toggleBtn) {
      toggleBtn.onclick = () => requestAnimationFrame(() => {
        if (sidebar) {
          sidebar.classList.toggle('collapsed');
          localStorage.setItem('sb_collapsed', sidebar.classList.contains('collapsed'));
        }
      });
    }

    const mobileToggle = document.getElementById('sb-toggle-btn-mobile');
    if (mobileToggle && sidebar) {
      mobileToggle.onclick = () => requestAnimationFrame(() => {
        sidebar.classList.toggle('collapsed');
      });
    }

    if (isAdmin) {
      document.querySelectorAll('[data-tab]').forEach(el => {
        el.onclick = (e) => {
          e.preventDefault();
          const tabName = el.getAttribute('data-tab');
          if (window.showTab) window.showTab(tabName);
        };
      });
      renderSidebarUser({ username: 'Administrator', tier: 'SYSTEM OWNER' });
    } else if (sessionToken) {
      fetch('/auth/me', { headers: { 'X-Session-Token': sessionToken } })
        .then(r => r.ok ? r.json() : null)
        .then(data => data && renderSidebarUser(data))
        .catch(() => { });

      const currentPath = window.location.pathname;
      document.querySelectorAll('.sb-link, .f-item').forEach(link => {
        const path = link.getAttribute('data-path');
        if (path && (currentPath === path || (path !== '/' && currentPath.startsWith(path)))) {
          link.classList.add('active');
        }
      });
    }

    function renderSidebarUser(data) {
      const nameEl = document.getElementById('sb-display-name');
      const tierEl = document.getElementById('sb-display-tier');
      const panelEl = document.getElementById('sb-user-panel');
      if (nameEl) nameEl.textContent = data.username || 'User';
      if (tierEl) tierEl.textContent = (data.tier || 'FREE').toUpperCase();
      if (panelEl) panelEl.style.opacity = '1';
    }

    if (document.getElementById('sb-logout-btn')) {
      document.getElementById('sb-logout-btn').onclick = async (e) => {
        e.preventDefault();
        if (isAdmin) {
          localStorage.removeItem('adminToken');
          window.location.reload();
        } else {
          try { await fetch('/auth/logout', { method: 'POST', headers: { 'X-Session-Token': sessionToken } }); } catch (err) { }
          localStorage.removeItem('session_token');
          window.location.href = '/';
        }
      };
    }
  }

  window.reinitSidebar = initSidebar;

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initSidebar);
  } else {
    initSidebar();
  }

  // ─── Global Popup / Announcement System ──────────────────────────────────
  function renderPopup(ann) {
    if (document.getElementById('global-announcement-popup')) return;

    const overlay = document.createElement('div');
    overlay.id = 'global-announcement-popup';
    overlay.style.position = 'fixed';
    overlay.style.inset = '0';
    overlay.style.zIndex = '999999';
    overlay.style.display = 'flex';
    overlay.style.alignItems = 'center';
    overlay.style.justifyContent = 'center';
    overlay.style.background = 'rgba(0,0,0,0.7)';
    overlay.style.backdropFilter = 'blur(12px)';
    overlay.style.WebkitBackdropFilter = 'blur(12px)';
    overlay.style.opacity = '0';
    overlay.style.transition = 'opacity 0.4s ease';

    const box = document.createElement('div');
    box.style.background = ann.bg_color || '#1a1a2e';
    box.style.color = ann.text_color || '#e2e8f0';
    box.style.width = '90%';
    box.style.maxWidth = '420px';
    box.style.padding = '32px';
    box.style.borderRadius = '24px';
    box.style.boxShadow = `0 25px 50px -12px rgba(0,0,0,0.8), 0 0 40px ${ann.accent_color || '#7c5cff'}40`;
    box.style.border = '1px solid rgba(255,255,255,0.1)';
    box.style.textAlign = 'center';
    box.style.transform = 'scale(0.9) translateY(20px)';
    box.style.transition = 'all 0.5s cubic-bezier(0.16, 1, 0.3, 1)';
    box.style.position = 'relative';

    const iconBg = ann.accent_color || '#7c5cff';
    const hasIcon = ann.icon ? `<div style="width:64px;height:64px;background:linear-gradient(135deg, ${iconBg}, #fff);border-radius:50%;display:flex;align-items:center;justify-content:center;margin:0 auto 24px auto;box-shadow:0 10px 20px ${iconBg}60;color:#000;font-size:28px;"><i class="fa-solid fa-${ann.icon}"></i></div>` : '';

    const titleHtml = ann.title ? `<h2 style="font-family:'Outfit',sans-serif;font-size:22px;font-weight:800;margin:0 0 12px 0;">${ann.title}</h2>` : '';
    const contentHtml = ann.content ? `<p style="font-size:15px;line-height:1.6;opacity:0.9;margin:0 0 28px 0;white-space:pre-wrap;">${ann.content}</p>` : '';

    let btnHtml = '';
    if (ann.button_text) {
      btnHtml = `<button id="ann-close-btn" style="width:100%;height:52px;border:none;border-radius:14px;background:${iconBg};color:#fff;font-family:'Outfit',sans-serif;font-weight:700;font-size:15px;cursor:pointer;box-shadow:0 8px 20px ${iconBg}50;transition:0.3s;">${ann.button_text}</button>`;
    }

    box.innerHTML = `
      <div style="position:absolute;top:0;left:0;right:0;height:4px;background:linear-gradient(90deg, transparent, ${iconBg}, transparent);opacity:0.6;"></div>
      ${hasIcon}
      ${titleHtml}
      ${contentHtml}
      ${btnHtml}
    `;

    overlay.appendChild(box);
    document.body.appendChild(overlay);

    // Animate in
    requestAnimationFrame(() => {
      overlay.style.opacity = '1';
      box.style.transform = 'scale(1) translateY(0)';
    });

    const closePopup = () => {
      overlay.style.opacity = '0';
      box.style.transform = 'scale(0.95) translateY(-10px)';
      setTimeout(() => overlay.remove(), 400);
      
      // Mark as read
      let readIds = [];
      try { readIds = JSON.parse(localStorage.getItem('read_announcements') || '[]'); } catch(e){}
      if (!readIds.includes(ann.id)) {
        readIds.push(ann.id);
        localStorage.setItem('read_announcements', JSON.stringify(readIds));
      }
      
      // Check if there are more
      checkNextAnnouncement();
    };

    const btn = box.querySelector('#ann-close-btn');
    if (btn) {
      btn.onclick = () => {
        if (ann.button_url && ann.button_url.trim() !== '') {
          window.open(ann.button_url, '_blank');
        }
        closePopup();
      };
    }

    if (ann.auto_close_sec > 0) {
      let timeLeft = ann.auto_close_sec;
      if (btn) btn.innerHTML = `${ann.button_text} <span style="font-size:12px;opacity:0.7">(${timeLeft}s)</span>`;
      
      const timer = setInterval(() => {
        timeLeft--;
        if (btn) btn.innerHTML = `${ann.button_text} <span style="font-size:12px;opacity:0.7">(${timeLeft}s)</span>`;
        if (timeLeft <= 0) {
          clearInterval(timer);
          closePopup();
        }
      }, 1000);
    }
  }

  let popupQueue = [];
  
  function checkNextAnnouncement() {
    if (popupQueue.length > 0) {
      const nextAnn = popupQueue.shift();
      setTimeout(() => renderPopup(nextAnn), 500);
    }
  }

  async function fetchAnnouncements() {
    // Only fetch if on a normal page or logged in
    const isPublic = window.location.pathname === '/';
    const sessionToken = localStorage.getItem('session_token');
    if (!isPublic && !sessionToken && !isAdmin) return;

    try {
      const headers = sessionToken ? { 'X-Session-Token': sessionToken } : {};
      const res = await fetch('/api/announcements/active', { headers });
      if (!res.ok) return;
      const data = await res.json();
      
      let readIds = [];
      try { readIds = JSON.parse(localStorage.getItem('read_announcements') || '[]'); } catch(e){}

      // Filter out already read announcements
      const unread = data.announcements.filter(a => !readIds.includes(a.id));
      
      if (unread.length > 0) {
        popupQueue = unread;
        checkNextAnnouncement();
      }
    } catch (e) {
      console.warn("Failed to fetch popups", e);
    }
  }

  // Expose for Admin preview
  window.showPopupAnnouncement = renderPopup;

  // Run on startup
  setTimeout(fetchAnnouncements, 1500);

})();