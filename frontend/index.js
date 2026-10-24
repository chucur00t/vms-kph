
// ── Set today's date & time ──
const now = new Date();
const todayStr = now.toISOString().split('T')[0];
const timeStr = now.toTimeString().slice(0,5);

document.getElementById('tanggal').value = todayStr;
document.getElementById('jam_masuk').value = timeStr;

// ── Load kategori dari API ──
async function loadCategories() {
  try {
    const res = await fetch('/api/categories');
    const d = await res.json();
    const sel = document.getElementById('kategori');
    sel.innerHTML = '<option value="">-- Pilih kategori --</option>';
    d.data.forEach(c => {
      sel.innerHTML += `<option value="${c.nama}">${c.nama}</option>`;
    });
  } catch(e) {
    document.getElementById('kategori').innerHTML = '<option value="">-- Gagal memuat --</option>';
  }
}
loadCategories();

// ── Load today & all count ──
async function loadCounts() {
  try {
    const todayRes = await fetch('/api/visitor/today');
    const todayData = await todayRes.json();
    document.getElementById('today-count').textContent = todayData.total;
  } catch(e) { /* ignore */ }

  try {
    // Gunakan endpoint publik — tanpa token
    const allRes = await fetch('/api/visitor/total');
    const allData = await allRes.json();
    document.getElementById('all-count').textContent = allData.total;
  } catch(e) {
    document.getElementById('all-count').textContent = '-';
  }
}
loadCounts();

// ── Form Submit ──
document.getElementById('visitor-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const btn = document.getElementById('btn-submit');

  const nama = document.getElementById('nama').value.trim();
  const institusi = document.getElementById('institusi').value.trim();
  const tujuan = document.getElementById('tujuan').value.trim();
  const kategori = document.getElementById('kategori').value;

  if (!nama || !institusi || !tujuan || !kategori) {
    showToast('Mohon isi Nama, Institusi, Kategori, dan Tujuan', 'error');
    return;
  }

  btn.disabled = true;
  btn.innerHTML = 'Mengirim...<span class="spinner"></span>';

  try {
    const res = await fetch('/api/visitor', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        nama,
        institusi,
        tujuan,
        kategori,
        no_hp: document.getElementById('no_hp').value.trim(),
        tanggal: document.getElementById('tanggal').value,
        jam_masuk: document.getElementById('jam_masuk').value
      })
    });

    if (res.ok) {
      const result = await res.json();
      // Tampilkan pesan dari server (termasuk info duplikasi)
      const msgEl = document.getElementById('success-msg');
      if (msgEl && result.message) {
        msgEl.innerHTML = result.message.replace(/\n/g, '<br>');
      }
      document.getElementById('success-overlay').classList.add('show');
      document.getElementById('visitor-form').reset();
      document.getElementById('tanggal').value = todayStr;
      document.getElementById('jam_masuk').value = timeStr;
      loadCounts(); // refresh counts
    } else {
      const err = await res.json();
      showToast(err.detail || 'Gagal menyimpan data', 'error');
    }
  } catch(err) {
    showToast('Gagal terhubung ke server', 'error');
  }

  btn.disabled = false;
  btn.innerHTML = '📝 Catat Kunjungan';
});

function closeSuccess() {
  document.getElementById('success-overlay').classList.remove('show');
}

// ── Toast ──
function showToast(msg, type) {
  const existing = document.querySelector('.toast');
  if (existing) existing.remove();

  const t = document.createElement('div');
  t.className = 'toast ' + (type || '');
  t.textContent = msg;
  document.body.appendChild(t);
  setTimeout(() => t.remove(), 3000);
}

// ── Check-out ──
let _activeVisitors = [];

async function loadActiveVisitors() {
  try {
    const res = await fetch('/api/visitor/active');
    const d = await res.json();
    _activeVisitors = d.data;
    searchCheckout();
  } catch(e) { /* ignore */ }
}

function searchCheckout() {
  const q = (document.getElementById('checkout-search')?.value || '').toLowerCase();
  const list = document.getElementById('checkout-list');
  if (!list) return;

  const filtered = q
    ? _activeVisitors.filter(v => v.nama.toLowerCase().includes(q) || v.institusi.toLowerCase().includes(q))
    : _activeVisitors;

  if (filtered.length === 0) {
    list.innerHTML = q
      ? '<p style="text-align:center;color:var(--text-light);font-size:0.8rem;padding:12px">Tidak ada tamu dengan nama tersebut</p>'
      : '<p style="text-align:center;color:var(--text-light);font-size:0.8rem;padding:12px">Semua tamu sudah check-out ✅</p>';
    return;
  }

  list.innerHTML = filtered.map(v => `
    <div style="display:flex;align-items:center;justify-content:space-between;padding:10px 8px;border-bottom:1px solid var(--border)">
      <div>
        <strong>${esc(v.nama)}</strong>
        <div style="font-size:0.75rem;color:var(--text-light)">${esc(v.institusi)} · ${v.tanggal?.slice(5) || ''} · Masuk ${v.jam_masuk}</div>
      </div>
      <button data-action="doCheckout" data-id="${v.id}" data-nama="${esc(v.nama)}" style="padding:10px 16px;background:#c62828;color:#fff;border:none;border-radius:8px;font-size:0.85rem;font-weight:600;cursor:pointer;white-space:nowrap;min-height:44px">Saya Pulang</button>
    </div>
  `).join('');
}

async function doCheckout(id, nama) {
  if (!confirm(`Check-out: ${nama}?`)) return;
  try {
    const res = await fetch(`/api/visitor/${id}/checkout`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ nama })
    });
    const d = await res.json();
    if (res.ok) {
      showToast(`✅ ${d.message}`, 'ok');
      loadActiveVisitors();
      loadCounts();
    } else {
      showToast(d.detail || 'Gagal check-out', 'error');
    }
  } catch(e) {
    showToast('Gagal terhubung', 'error');
  }
}

function esc(s) { if (s === null || s === undefined) return ''; return String(s).replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch])); }

// Load active visitors on page load
loadActiveVisitors();


// ── CSP strict delegation (2026-08-04): data-action → handler ──
document.addEventListener('click', function(e) {
  var btn = e.target.closest('[data-action]');
  if (!btn) return;
  var a = btn.getAttribute('data-action');
  if (a === 'closeSuccess') { closeSuccess(); }
  else if (a === 'doCheckout') { doCheckout(btn.getAttribute('data-id'), btn.getAttribute('data-nama')); }
});

// ── CSP strict: input delegation (oninput → data-action) 2026-08-04 ──
document.addEventListener('input', function(e) {
  var el = e.target.closest('[data-action="searchCheckout"]');
  if (el) { searchCheckout(); }
});
