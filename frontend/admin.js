
const API = '';
const TOKEN_KEY = 'vms_admin_token';

// ── Auth ──
// Auto-logout saat token expired (401) + toast rate limit (429) — audit 2026-08-04
// Interceptor fetch: admin token kedaluwarsa (TTL 12 jam) → hapus token + reload ke login
// 429 rate limit → toast informatif (backend kirim Retry-After header), tanpa reload
let _rateToastTimer = null;
function showRateToast(seconds) {
  const el = document.getElementById('rate-toast');
  if (!el) return;
  el.textContent = `⚠️ Terlalu banyak permintaan — coba lagi dalam ${seconds} detik`;
  el.classList.add('show');
  clearTimeout(_rateToastTimer);
  _rateToastTimer = setTimeout(() => el.classList.remove('show'), Math.min(seconds * 1000, 10000));
}
(function() {
  const _origFetch = window.fetch;
  window.fetch = async (...args) => {
    const res = await _origFetch(...args);
    if (res.status === 401) {
      const url = String(args[0] || '');
      if (url.includes('/api/admin/') && !url.includes('/login') && !url.includes('/logout') && !url.includes('/sso')) {
        localStorage.removeItem(TOKEN_KEY);
        // Tampilkan pesan sesi berakhir tanpa infinite reload
        sessionStorage.setItem('vms_session_expired', '1');
        location.href = 'admin.html?expired=1';
      }
    } else if (res.status === 429) {
      // Rate limit: tampilkan toast dengan waktu tunggu dari header Retry-After
      const retryAfter = parseInt(res.headers.get('Retry-After') || '60', 10);
      showRateToast(Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter : 60);
    }
    return res;
  };
})();

function getToken() {
  return localStorage.getItem(TOKEN_KEY) || '';
}
function setToken(t) {
  localStorage.setItem(TOKEN_KEY, t);
}

// Check if already logged in; jika belum → coba SSO Zitadel (2026-10-24), PIN = cadangan
const SSO_KEY = 'vms_admin_sso';
(async function() {
  if (getToken()) {
    showDashboard();
    return;
  }
  try {
    const res = await fetch(API + '/api/admin/sso', { credentials: 'same-origin' });
    if (res.ok) {
      const d = await res.json();
      if (d.token) {
        setToken(d.token);
        localStorage.setItem(SSO_KEY, d.email || '1');
        showDashboard();
        return;
      }
    } else if (res.status === 403) {
      const el = document.getElementById('login-error');
      el.textContent = 'Akun SSO Anda tidak terdaftar sebagai admin VMS';
      el.style.display = 'block';
    }
  } catch (e) { /* SSO tidak tersedia → form PIN */ }
})();

document.getElementById('btn-login').addEventListener('click', async () => {
  const pin = document.getElementById('pin-input').value.trim();
  if (!pin) return;

  const btn = document.getElementById('btn-login');
  btn.disabled = true;
  btn.textContent = 'Memeriksa...';

  // Login → session token (PIN tidak lagi disimpan sebagai token)
  try {
    const res = await fetch(API + '/api/admin/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ pin })
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok && data.token) {
      setToken(data.token);
      showDashboard();
    } else {
      document.getElementById('login-error').style.display = 'block';
    }
  } catch(e) {
    document.getElementById('login-error').style.display = 'block';
  }

  btn.disabled = false;
  btn.textContent = 'Masuk';
});

// Enter key to login
document.getElementById('pin-input').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') document.getElementById('btn-login').click();
});

function logout() {
  const token = getToken();
  if (token) {
    fetch(API + '/api/admin/logout', { method: 'POST', headers: { 'X-Token': token } }).catch(() => {});
  }
  localStorage.removeItem(TOKEN_KEY);
  if (localStorage.getItem(SSO_KEY)) {
    localStorage.removeItem(SSO_KEY);
    location.href = '/oauth2/sign_out?rd=' + encodeURIComponent('/');
    return;
  }
  location.reload();
}

// ── Load Stats ──
async function loadStats() {
  const ranges = ['daily', 'weekly', 'monthly'];
  const ids = ['stat-daily', 'stat-weekly', 'stat-monthly'];
  const token = getToken();

  for (const r of ranges) {
    try {
      const res = await fetch(`${API}/api/admin/stats?range=${r}`, {
        headers: { 'X-Token': token }
      });
      const d = await res.json();

      const card = document.getElementById(ids[ranges.indexOf(r)]);
      card.querySelector('.number').textContent = d.total;

      if (r === 'daily') {
        document.getElementById('stat-daily-date').textContent = d.label;
      } else if (r === 'weekly') {
        document.getElementById('stat-weekly-range').textContent = d.label;
      } else if (r === 'monthly') {
        document.getElementById('stat-monthly-range').textContent = d.label;
      }

      // Update all-time from first response that has it
      if (d.all_time !== undefined) {
        document.getElementById('stat-all').querySelector('.number').textContent = d.all_time;
      }
    } catch(e) {
      console.error('stats error:', r, e);
    }
  }
}

// ── Load Visitors ──
async function loadVisitors(tanggal) {
  const tbody = document.getElementById('table-body');
  const loading = document.getElementById('table-loading');
  const table = document.getElementById('visitor-table');
  const empty = document.getElementById('table-empty');
  const badge = document.getElementById('count-badge');
  const token = getToken();

  loading.style.display = 'block';
  table.style.display = 'none';
  empty.style.display = 'none';

  try {
    let url = `${API}/api/admin/visitors?limit=200`;
    if (tanggal) url += `&tanggal=${tanggal}`;

    const res = await fetch(url, { headers: { 'X-Token': token } });
    const d = await res.json();

    loading.style.display = 'none';

    if (!res.ok || !d.data) {
      loading.textContent = '⚠️ Gagal memuat data';
      return;
    }

    if (d.data.length === 0) {
      empty.style.display = 'block';
      badge.textContent = '';
    } else {
      table.style.display = 'table';
      badge.textContent = `Menampilkan ${d.data.length} dari ${d.total} data`;

      tbody.innerHTML = d.data.map((v, i) => `
        <tr>
          <td>${v.id}</td>
          <td><strong>${esc(v.nama)}</strong></td>
          <td>${esc(v.institusi)}</td>
          <td>${esc(v.no_hp)}</td>
          <td><span class="kat-badge kat-${esc((v.kategori||'Lainnya').toLowerCase())}">${esc(v.kategori||'Lainnya')}</span></td>
          <td style="max-width:140px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="${esc(v.tujuan)}">${esc(v.tujuan)}</td>
          <td>${v.jam_masuk}</td>
          <td>${v.jam_keluar || '-'}</td>
          <td style="font-size:0.7rem;color:var(--text-light)">${(v.created_at || '').slice(0,16)}</td>
          <td><button data-action="showEditModal" data-id="${v.id}" class="edit-btn">✏️ Edit</button><button data-action="openWaModal" data-id="${v.id}" data-nama="${esc(v.nama)}" data-nohp="${esc(v.no_hp)}" class="wa-btn">💬 WA</button><button data-action="deleteVisitor" data-id="${v.id}" data-nama="${esc(v.nama)}" style="background:#c62828;color:#fff;border:none;border-radius:6px;padding:3px 10px;font-size:0.7rem;font-weight:600;cursor:pointer;margin-left:4px">🗑️ Hapus</button></td>
        </tr>
      `).join('');
    }
  } catch(e) {
    loading.textContent = '⚠️ Gagal memuat data';
    console.error(e);
  }
}

function filterByDate() {
  const date = document.getElementById('filter-date').value;
  if (date) loadVisitors(date);
}
function clearFilter() {
  document.getElementById('filter-date').value = '';
  loadVisitors();
}

function exportCSV() {
  const token = getToken();
  fetch(`${API}/api/admin/export`, { headers: { 'X-Token': token } })
      .then(r => r.blob())
      .then(blob => {
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = 'vms-visitors.csv';
        a.click();
        URL.revokeObjectURL(url);
      });
}

function esc(s) {
  if (s === null || s === undefined) return '';
  return String(s).replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
}

async function deleteVisitor(id, nama) {
  if (!confirm(`Hapus permanen kunjungan #${id} — ${nama}?`)) return;
  try {
    const res = await fetch(`${API}/api/admin/visitors/${id}`, {
      method: 'DELETE',
      headers: { 'X-Token': getToken() }
    });
    if (res.ok) {
      const date = document.getElementById('filter-date').value;
      loadVisitors(date || undefined);
      loadStats();
    } else {
      const err = await res.json();
      alert(err.detail || 'Gagal menghapus');
    }
  } catch(e) { alert('Gagal terhubung'); }
}

// ── Edit Visitor ──
let _editCategoriesCache = [];

async function showEditModal(id) {
  const token = getToken();
  const overlay = document.getElementById('edit-modal-overlay');

  // Load categories if not cached
  if (_editCategoriesCache.length === 0) {
    try {
      const res = await fetch(`${API}/api/admin/categories`, { headers: { 'X-Token': token } });
      const d = await res.json();
      _editCategoriesCache = d.data || [];
    } catch(e) { console.error('gagal load kategori', e); }
  }

  // Fetch visitor data
  try {
    const res = await fetch(`${API}/api/admin/visitors?limit=1000`, { headers: { 'X-Token': token } });
    const d = await res.json();
    const v = (d.data || []).find(r => r.id === id);
    if (!v) { alert('Data tidak ditemukan'); return; }
    fillEditForm(v, id);
  } catch(e) {
    alert('Gagal memuat data');
    return;
  }

  overlay.classList.add('show');
}

function fillEditForm(v, id) {
  document.getElementById('edit-id').value = id;
  document.getElementById('edit-nama').value = v.nama || '';
  document.getElementById('edit-institusi').value = v.institusi || '';
  document.getElementById('edit-tujuan').value = v.tujuan || '';
  document.getElementById('edit-nohp').value = v.no_hp || '';
  document.getElementById('edit-tanggal').value = v.tanggal || '';
  document.getElementById('edit-jam').value = v.jam_masuk || '';

  const sel = document.getElementById('edit-kategori');
  sel.innerHTML = _editCategoriesCache.map(c =>
    `<option value="${esc(c.nama)}" ${c.nama === (v.kategori || '') ? 'selected' : ''}>${esc(c.nama)}</option>`
  ).join('');
}

function closeEditModal() {
  document.getElementById('edit-modal-overlay').classList.remove('show');
}

async function saveVisitorEdit() {
  const id = document.getElementById('edit-id').value;
  const btn = document.getElementById('btn-edit-save');
  const token = getToken();

  const data = {
    nama: document.getElementById('edit-nama').value.trim(),
    institusi: document.getElementById('edit-institusi').value.trim(),
    kategori: document.getElementById('edit-kategori').value,
    tujuan: document.getElementById('edit-tujuan').value.trim(),
    no_hp: document.getElementById('edit-nohp').value.trim(),
    tanggal: document.getElementById('edit-tanggal').value,
    jam_masuk: document.getElementById('edit-jam').value
  };

  if (!data.nama || !data.institusi || !data.tujuan) {
    alert('Nama, Institusi, dan Tujuan wajib diisi');
    return;
  }

  btn.disabled = true;
  btn.textContent = 'Menyimpan...';

  try {
    const res = await fetch(`${API}/api/admin/visitors/${id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json', 'X-Token': token },
      body: JSON.stringify(data)
    });

    if (res.ok) {
      closeEditModal();
      const date = document.getElementById('filter-date').value;
      loadVisitors(date || undefined);
      loadStats();
    } else {
      const err = await res.json();
      alert(err.detail || 'Gagal menyimpan');
    }
  } catch(e) {
    alert('Gagal terhubung ke server');
  }

  btn.disabled = false;
  btn.textContent = '💾 Simpan';
}

// Close modal on overlay click
document.getElementById('edit-modal-overlay').addEventListener('click', function(e) {
  if (e.target === this) closeEditModal();
});

// ── WA Modal ──
let _waVisitorId = null;

function openWaModal(id, nama, nohp) {
  _waVisitorId = id;
  document.getElementById('wa-nama').textContent = nama;
  const nohpDisplay = nohp || '(tidak ada nomor)';
  document.getElementById('wa-nohp').textContent = nohpDisplay;

  const textarea = document.getElementById('wa-message');
  textarea.value = '';
  document.getElementById('wa-counter').textContent = '0';
  document.getElementById('wa-counter').parentElement.classList.remove('over');

  const sendBtn = document.getElementById('btn-wa-send');
  if (!nohp) {
    textarea.disabled = true;
    textarea.placeholder = 'Tamu ini tidak memiliki nomor WhatsApp';
    sendBtn.disabled = true;
  } else {
    textarea.disabled = false;
    textarea.placeholder = 'Tulis pesan untuk pengunjung...';
    sendBtn.disabled = false;
  }

  document.getElementById('wa-modal-overlay').classList.add('show');
}

function closeWaModal() {
  document.getElementById('wa-modal-overlay').classList.remove('show');
  _waVisitorId = null;
}

function updateWaCounter() {
  const len = document.getElementById('wa-message').value.length;
  const counter = document.getElementById('wa-counter');
  counter.textContent = len;
  if (len > 1000) {
    counter.parentElement.classList.add('over');
    document.getElementById('btn-wa-send').disabled = true;
  } else if (document.getElementById('wa-nohp').textContent !== '(tidak ada nomor)') {
    counter.parentElement.classList.remove('over');
    document.getElementById('btn-wa-send').disabled = false;
  }
}

async function sendWaMessage() {
  const msg = document.getElementById('wa-message').value.trim();
  if (!msg) { alert('Pesan tidak boleh kosong'); return; }
  if (msg.length > 1000) { alert('Pesan maksimal 1000 karakter'); return; }
  if (!_waVisitorId) return;

  const btn = document.getElementById('btn-wa-send');
  const token = getToken();
  btn.disabled = true;
  btn.textContent = 'Mengirim...';

  try {
    const res = await fetch(`${API}/api/admin/visitors/${_waVisitorId}/wa-send`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Token': token },
      body: JSON.stringify({ message: msg })
    });

    const data = await res.json();
    if (res.ok) {
      closeWaModal();
      alert('✅ ' + data.message);
    } else {
      alert('❌ ' + (data.detail || 'Gagal mengirim'));
    }
  } catch(e) {
    alert('❌ Gagal terhubung ke server');
  }

  btn.disabled = false;
  btn.textContent = '📨 Kirim';
}

// Close WA modal on overlay click
document.getElementById('wa-modal-overlay').addEventListener('click', function(e) {
  if (e.target === this) closeWaModal();
});

// ── Auto-refresh every 30s ──
setInterval(() => {
  if (getToken()) {
    loadStats();
    const date = document.getElementById('filter-date').value;
    loadVisitors(date || undefined);
  }
}, 30000);

// ── Chart ──
let _chartInstance = null;

async function loadChart(range) {
  const token = getToken();
  if (!token) return;

  // Update button states
  document.querySelectorAll('.cht-btn').forEach(b => b.classList.remove('active'));
  document.getElementById('cht-' + range)?.classList.add('active');

  try {
    const res = await fetch(`${API}/api/admin/chart?range=${range}`, {
      headers: { 'X-Token': token }
    });
    if (!res.ok) { console.error('chart error:', res.status); return; }
    const d = await res.json();
    if (d.labels && d.values) renderChart(d.labels, d.values, range);
  } catch(e) {
    console.error('chart error:', e);
  }
}

function renderChart(labels, values, range) {
  const ctx = document.getElementById('visitor-chart')?.getContext('2d');
  const emptyEl = document.getElementById('chart-empty');
  if (!ctx) return;

  const hasData = values.some(v => v > 0);

  if (_chartInstance) { _chartInstance.destroy(); _chartInstance = null; }

  if (!hasData) {
    emptyEl.style.display = 'flex';
    return;
  }

  emptyEl.style.display = 'none';

  const colors = {
    daily: 'rgba(27,94,32,0.7)',
    weekly: 'rgba(21,101,192,0.7)',
    monthly: 'rgba(230,81,0,0.7)'
  };

  _chartInstance = new Chart(ctx, {
    type: 'bar',
    data: {
      labels: labels,
      datasets: [{
        data: values,
        backgroundColor: colors[range] || colors.daily,
        borderRadius: 6,
        borderSkipped: false,
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: (c) => `${c.raw} tamu` } }
      },
      scales: {
        y: {
          beginAtZero: true,
          ticks: { stepSize: 1, font: { size: 10 } },
          grid: { color: '#f0ede6' }
        },
        x: {
          ticks: { font: { size: 9 } },
          grid: { display: false }
        }
      }
    }
  });
}

// Load chart on dashboard show
function showDashboard() {
  document.getElementById('login-screen').style.display = 'none';
  document.getElementById('dashboard-screen').style.display = 'block';
  document.getElementById('filter-date').value = new Date().toISOString().split('T')[0];
  loadStats();
  loadVisitors();
  loadChart('daily');
  loadCategories();
}

// ── Categories CRUD ──
async function loadCategories() {
  try {
    const res = await fetch(`${API}/api/admin/categories`, { headers: { 'X-Token': getToken() } });
    if (!res.ok) { console.error('categories error:', res.status); return; }
    const d = await res.json();
    const list = document.getElementById('cat-list');
    if (!d.data) return;
    list.innerHTML = d.data.map(c => `
      <span style="display:inline-flex;align-items:center;gap:4px;padding:4px 10px;background:#e8f5e9;border-radius:14px;font-size:0.78rem">
        ${esc(c.nama)}
        <span data-action="editCat" data-id="${c.id}" data-nama="${esc(c.nama)}" style="cursor:pointer;font-size:0.7rem;opacity:0.6">✏️</span>
        <span data-action="delCat" data-id="${c.id}" data-nama="${esc(c.nama)}" style="cursor:pointer;font-size:0.7rem;opacity:0.6">🗑️</span>
      </span>
    `).join('');
  } catch(e) { console.error(e); }
}

function showAddCat() {
  document.getElementById('cat-form').style.display = 'block';
  document.getElementById('cat-input').value = '';
  document.getElementById('cat-edit-id').value = '';
  document.getElementById('cat-input').focus();
}

function hideCatForm() {
  document.getElementById('cat-form').style.display = 'none';
}

function editCat(id, nama) {
  document.getElementById('cat-form').style.display = 'block';
  document.getElementById('cat-input').value = nama;
  document.getElementById('cat-edit-id').value = id;
  document.getElementById('cat-input').focus();
}

async function saveCat() {
  const nama = document.getElementById('cat-input').value.trim();
  if (!nama) return;
  const editId = document.getElementById('cat-edit-id').value;
  const token = getToken();
  try {
    const url = editId
      ? `${API}/api/admin/categories/${editId}`
      : `${API}/api/admin/categories`;
    const method = editId ? 'PUT' : 'POST';
    const res = await fetch(url, {
      method,
      headers: { 'Content-Type': 'application/json', 'X-Token': token },
      body: JSON.stringify({ nama })
    });
    if (res.ok) {
      hideCatForm();
      loadCategories();
    } else {
      const err = await res.json();
      alert(err.detail || 'Gagal menyimpan');
    }
  } catch(e) { alert('Gagal terhubung'); }
}

async function delCat(id, nama) {
  if (!confirm(`Hapus kategori "${nama}"?`)) return;
  try {
    const res = await fetch(`${API}/api/admin/categories/${id}`, {
      method: 'DELETE',
      headers: { 'X-Token': getToken() }
    });
    if (res.ok) {
      loadCategories();
    } else {
      const err = await res.json();
      alert(err.detail || 'Gagal menghapus');
    }
  } catch(e) { alert('Gagal terhubung'); }
}


// ── CSP strict delegation (2026-08-04): data-action → handler ──
document.addEventListener('click', function(e) {
  var btn = e.target.closest('[data-action]');
  if (!btn) return;
  var a = btn.getAttribute('data-action');
  if (a === 'logout') { logout(); }
  else if (a === 'loadChart') { loadChart(btn.getAttribute('data-period')); }
  else if (a === 'showAddCat') { showAddCat(); }
  else if (a === 'saveCat') { saveCat(); }
  else if (a === 'hideCatForm') { hideCatForm(); }
  else if (a === 'filterByDate') { filterByDate(); }
  else if (a === 'clearFilter') { clearFilter(); }
  else if (a === 'exportCSV') { exportCSV(); }
  else if (a === 'saveVisitorEdit') { saveVisitorEdit(); }
  else if (a === 'closeEditModal') { closeEditModal(); }
  else if (a === 'sendWaMessage') { sendWaMessage(); }
  else if (a === 'closeWaModal') { closeWaModal(); }
  else if (a === 'showEditModal') { showEditModal(btn.getAttribute('data-id')); }
  else if (a === 'openWaModal') { openWaModal(btn.getAttribute('data-id'), btn.getAttribute('data-nama'), btn.getAttribute('data-nohp')); }
  else if (a === 'deleteVisitor') { deleteVisitor(btn.getAttribute('data-id'), btn.getAttribute('data-nama')); }
  else if (a === 'editCat') { editCat(btn.getAttribute('data-id'), btn.getAttribute('data-nama')); }
  else if (a === 'delCat') { delCat(btn.getAttribute('data-id'), btn.getAttribute('data-nama')); }
});

// ── CSP strict: input delegation (oninput → data-action) 2026-08-04 ──
document.addEventListener('input', function(e) {
  var el = e.target.closest('[data-action="updateWaCounter"]');
  if (el) { updateWaCounter(); }
});
