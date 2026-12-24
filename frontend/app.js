/* ============================================================
   Readbot — 書籍看板（Vue 3）
   列 book/ 底下的書、顯示選定書 output/ 的產物；可建書／改任務／刪書。
   產物（本文、插圖、有聲書）都在對話裡由 skill 做（digitize-book、audiobook）；
   看板只做管理寫入（建／改任務／刪）、不寫 output 產物；資料 API 都在本地 server。
   ============================================================ */
const { createApp } = Vue;

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

// 還原數學佔位符 → KaTeX 渲染（沒載入 KaTeX 就還原成原文，不漏出佔位符）
function restoreMath(html, math) {
  return html.replace(/@@M(\d+)@@/g, (m, i) => {
    const [x, display] = math[i];
    const raw = display ? `$$${x}$$` : `$${x}$`;
    if (!window.katex) return raw;
    try {
      return katex.renderToString(x, { displayMode: display, throwOnError: false });
    } catch (e) {
      return raw;
    }
  });
}

// 把內文相對圖片路徑改寫成 server 的 output 端點（否則瀏覽器找不到插圖）。
function fixImgs(html, base) {
  return html.replace(
    /(<img\b[^>]*?\bsrc=")([^"]+)(")/gi,
    (m, p1, src, p3) => (/^(https?:|data:|\/)/i.test(src) ? m : p1 + base + src + p3),
  );
}

// 把 ``` 圍欄與行內 `code` 先換成佔位符——裡面的 $ 是字面值（shell/PHP 變數、LaTeX 範例…），
// 不是數學式。抽完數學式立刻還原，所以 marked 看到的文字跟沒遮過完全一樣。
function maskCode(text, store) {
  const lines = text.split('\n');
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const open = lines[i].match(/^[ \t]{0,3}(`{3,}|~{3,})/);
    if (!open) { out.push(lines[i]); i += 1; continue; }
    const ch = open[1][0], len = open[1].length;
    const buf = [lines[i]];
    i += 1;
    while (i < lines.length) {
      buf.push(lines[i]);
      const close = lines[i].match(/^[ \t]{0,3}(`{3,}|~{3,})[ \t]*$/);
      i += 1;
      if (close && close[1][0] === ch && close[1].length >= len) break;
    }
    out.push(`@@C${store.push(buf.join('\n')) - 1}@@`);
  }
  return out.join('\n').replace(/`+[^`\n]*`+/g, (m) => `@@C${store.push(m) - 1}@@`);
}

function unmaskCode(text, store) {
  return text.replace(/@@C(\d+)@@/g, (m, i) => store[i]);
}

// renderMd：① 先遮住程式碼（它們裡面的 $ 不是數學）② 把數學式抽出來用佔位符保護
// （避免 marked 把 _ ^ * \ 當 markdown 吃掉）③ 還原程式碼 ④ marked 轉散文
// ⑤ 用 KaTeX 把數學還原 ⑥ 改寫相對圖片路徑。
function renderMd(text, base) {
  const math = [];
  const code = [];
  text = maskCode(text, code);
  text = text.replace(/\$\$([\s\S]+?)\$\$/g, (m, x) => `@@M${math.push([x, true]) - 1}@@`);
  text = text.replace(/\$([^$\n]+?)\$/g, (m, x) => `@@M${math.push([x, false]) - 1}@@`);
  text = unmaskCode(text, code);
  return fixImgs(restoreMath(marked.parse(text), math), base);
}

// 把 .ipynb（JSON）渲染成 HTML：markdown cell 走 renderMd、code cell 包成 <pre>
// ⚠️ renderIpynb／renderMd 要保持全域、簽名不變：digitize-book 的渲染驗收用 CDP 在頁面上直接呼叫它們。
function renderIpynb(text, base) {
  let nb;
  try { nb = JSON.parse(text); } catch (e) { return '<p class="ds-muted">（無法解析的 ipynb）</p>'; }
  return (nb.cells || []).map((cell) => {
    const src = Array.isArray(cell.source) ? cell.source.join('') : (cell.source || '');
    if (cell.cell_type === 'markdown') return '<div class="nb-cell">' + renderMd(src, base) + '</div>';
    if (cell.cell_type === 'code') return '<div class="nb-cell nb-code"><pre><code class="language-python">' + escapeHtml(src) + '</code></pre></div>';
    return '';
  }).join('');
}

// 口語稿（audio/ch<n>/ch<n>.txt，audiobook skill 產）→ HTML：【標題】當段落標題、有音檔的段附播放器。
// 段號規則跟 skills/audiobook/colab/common.py（HEAD、merge_heads）一致：每個【標題】開一段（標題裡不能再有【】）、
// 只有標題沒內文的段併進下一段 → <ch>-NN.mp3；結尾只有標題沒內文的，接在最後一段後面顯示。
function renderAudio(text, base, ch, files) {
  const have = new Set(files || []);
  const raw = [];
  let cur = null;
  for (const line of text.split('\n')) {
    const s = line.trim();
    if (!s) continue;
    const m = s.match(/^【([^【】]+)】$/);
    if (m) { cur = { title: m[1], lines: [] }; raw.push(cur); continue; }
    if (!cur) { cur = { title: '', lines: [] }; raw.push(cur); }
    cur.lines.push(s);
  }
  const segs = [];
  let carry = [];
  for (const sg of raw) {
    const titles = carry.concat(sg.title ? [sg.title] : []);
    if (!sg.lines.length) { carry = titles; continue; }
    carry = [];
    segs.push({ titles, lines: sg.lines });
  }
  const tail = carry;   // 結尾只有標題、沒內文的
  const player = (f) => (have.has(f)
    ? `<audio controls preload="none" style="width:100%" src="${base}${encodeURIComponent(f)}"></audio>` : '');
  let html = have.has(ch + '.mp3') ? `<p class="ds-muted">整章連續播放</p>${player(ch + '.mp3')}` : '';
  segs.forEach((sg, k) => {
    sg.titles.forEach((t) => { html += `<h2>${escapeHtml(t)}</h2>`; });
    html += player(`${ch}-${String(k).padStart(2, '0')}.mp3`);
    sg.lines.forEach((l) => { html += `<p>${escapeHtml(l)}</p>`; });
  });
  tail.forEach((t) => { html += `<h2>${escapeHtml(t)}</h2>`; });
  return html || '<p class="ds-muted">（空的口語稿）</p>';
}

createApp({
  data() {
    return {
      books: [],          // /api/books → [{ id, title, author, cover, has_output }]
      selectedId: '',
      book: null,         // /api/books/<id> → { id, title, author, config, output: {lang:{fmt:{chapters}}} }
      loadingBook: false,
      lang: '', fmt: '', ch: '',   // 目前檢視的座標
      docHtml: '', docLoading: false,
      transFigs: [],      // 這章有譯圖的檔名（figX-Y.<語言碼>.png）；給 enhanceFigures 用
      chAudio: '',        // ipynb 模式：這章有整章音訊（audio/<ch>/<ch>.mp3）時的網址，沒有＝''（不顯示播放器）
      tasks: [{ v: 'translate', label: '翻譯' }, { v: 'transcribe', label: '原文照錄' }],
      libraryOpen: false,  // 書庫 modal（書卡列表）
      createBox: { show: false, name: '', error: '', busy: false },  // 新增書 modal
      deleteBox: { show: false, book: null, busy: false, error: '', pw: '' },  // 刪除書確認 modal（要輸入密碼防誤觸）
      configSaved: false,
    };
  },

  async mounted() {
    await this.loadBooks();
    this.libraryOpen = true;   // 進站直接開書庫，讓使用者從書卡挑書（不自動跳進第一本）
  },

  computed: {
    langs() { return Object.keys((this.book && this.book.output) || {}); },
    fmts() { return Object.keys((this.book && this.book.output && this.book.output[this.lang]) || {}); },
    chips() {
      const node = this.book && this.book.output && this.book.output[this.lang] && this.book.output[this.lang][this.fmt];
      if (!node) return [];
      return node.chapters || [];
    },
  },

  watch: {
    // docHtml 一變（載入新文件）→ 下個 tick：程式碼上色＋複製鈕、有譯圖的插圖加對照切換
    docHtml() { this.$nextTick(() => { this.enhanceCode(); this.enhanceFigures(); }); },
  },

  methods: {
    async loadBooks() {
      try {
        this.books = (await (await fetch('/api/books')).json()).books || [];
      } catch (e) {
        console.error('loadBooks', e);
      }
    },

    async selectBook(id) {
      this.selectedId = id;
      this.loadingBook = true;
      this.book = null;
      this._resetView();
      try {
        const data = await (await fetch('/api/books/' + encodeURIComponent(id))).json();
        if (this.selectedId !== id) return;  // 連點：過期回應丟棄
        this.book = data;
        // 預設展開：第一個語言 → 第一個格式 → 本文
        this.lang = this.langs[0] || '';
        this.fmt = this.defaultFmt();
      } catch (e) {
        console.error('selectBook', e);
      } finally {
        if (this.selectedId === id) this.loadingBook = false;
      }
    },

    pickBook(id) { this.libraryOpen = false; this.selectBook(id); },   // 從書庫卡片選書 → 關 modal
    defaultFmt() { return this.fmts.includes('ipynb') ? 'ipynb' : (this.fmts[0] || ''); },   // audio 排序在前，但預設仍看本文
    pickLang(l) { this.lang = l; this.fmt = this.defaultFmt(); this._resetDoc(); },
    pickFmt(f) { this.fmt = f; this._resetDoc(); },
    onChapterChange(c) { if (c) this.openDoc(c); else this._resetDoc(); },   // 下拉選章節

    async openDoc(c) {
      const req = (this._docReq = (this._docReq || 0) + 1);   // 只認最新一次請求
      this.ch = c;
      this.docLoading = true;
      this.docHtml = '';
      this.chAudio = '';
      if (this.fmt === 'ipynb') this._findChapterAudio(c, req);   // 另外查，不擋本文
      const q = new URLSearchParams({ lang: this.lang, fmt: this.fmt, ch: c });
      // 這份 doc 在 output/ 底下的目錄 → 用來把內文相對圖片路徑接成 server 端點
      const dir = `${this.lang}/${this.fmt}/${c}`;
      const base = '/api/books/' + encodeURIComponent(this.selectedId) + '/output/' + dir + '/';
      const id = encodeURIComponent(this.selectedId);
      try {
        // doc 與「這章有哪些譯圖」並行抓；figs 失敗不影響本文
        const [figData, r] = await Promise.all([
          fetch('/api/books/' + id + '/figs?' + q.toString()).then((x) => (x.ok ? x.json() : { translated: [] })).catch(() => ({ translated: [] })),
          fetch('/api/books/' + id + '/doc?' + q.toString()),
        ]);
        if (req !== this._docReq) return;  // 過期（之後又開了別的書／語言／格式／章）
        this.transFigs = figData.translated || [];
        if (!r.ok) { this.docHtml = '<p class="ds-muted">（讀取失敗：' + r.status + '）</p>'; return; }
        const text = await r.text();
        if (req !== this._docReq) return;  // 讀本文的這段時間裡又切到別章：不要蓋掉新的
        this.docHtml = this.fmt === 'audio' ? renderAudio(text, base, c, figData.audio) : renderIpynb(text, base);
      } catch (e) {
        if (req !== this._docReq) return;
        console.error('openDoc', e);
        this.docHtml = '<p class="ds-muted">（讀取失敗）</p>';
      } finally {
        if (req === this._docReq) this.docLoading = false;
      }
    },

    // ipynb 模式：同語言的 audio/<ch>/ 有整章 <ch>.mp3 → 設 chAudio，檢視器上方顯示跟著捲動的播放器；只有分段 mp3 不算。
    async _findChapterAudio(c, req) {
      const q = new URLSearchParams({ lang: this.lang, fmt: 'audio', ch: c });
      const id = encodeURIComponent(this.selectedId);
      try {
        const r = await fetch('/api/books/' + id + '/figs?' + q.toString());
        const files = r.ok ? ((await r.json()).audio || []) : [];
        if (req !== this._docReq || !files.includes(c + '.mp3')) return;   // 過期或沒有整章音訊
        this.chAudio = `/api/books/${id}/output/${this.lang}/audio/${c}/${encodeURIComponent(c + '.mp3')}`;
      } catch (e) {
        console.error('findChapterAudio', e);
      }
    },

    // ----- 新增書（server 直接建 src/、output/、config.json、progress.md）-----
    openCreate() { this.createBox = { show: true, name: '', error: '', busy: false }; },
    async createBook() {
      const name = (this.createBox.name || '').trim();
      if (!name) { this.createBox.error = '請輸入書名'; return; }
      this.createBox.busy = true; this.createBox.error = '';
      try {
        const r = await fetch('/api/books', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name }),
        });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) { this.createBox.error = d.error || ('建立失敗：' + r.status); return; }
        this.createBox.show = false;
        this.libraryOpen = false;
        await this.loadBooks();
        this.selectBook(d.id);
      } catch (e) {
        console.error('createBook', e);
        this.createBox.error = '建立失敗：' + e;
      } finally {
        this.createBox.busy = false;
      }
    },

    // ----- 每本書設定（task 任務）→ PUT 寫進 config.json -----
    async setConfig(key, val) {
      if (!this.book || !this.book.config || this.book.config[key] === val) return;
      const book = this.book, id = this.selectedId;   // 回應回來時可能已切到別本書
      book.config[key] = val;  // 樂觀更新
      try {
        const r = await fetch('/api/books/' + encodeURIComponent(id) + '/config', {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ [key]: val }),
        });
        if (r.ok) {
          book.config = await r.json();
          if (this.book !== book) return;
          this.configSaved = true;
          setTimeout(() => { this.configSaved = false; }, 1500);
        }
      } catch (e) {
        console.error('setConfig', e);
      }
    },

    // ----- 刪除書（DELETE 整個 book/<書>/ 資料夾，含 src/output；不可復原）-----
    deleteBook(b) {
      this.deleteBox = { show: true, book: b, busy: false, error: '', pw: '' };
      this.$nextTick(() => this.$refs.deletePw && this.$refs.deletePw.focus());
    },
    async confirmDelete() {
      const b = this.deleteBox.book;
      if (!b || this.deleteBox.busy) return;
      if (!this.deleteBox.pw) { this.deleteBox.error = '請輸入密碼'; return; }
      this.deleteBox.busy = true; this.deleteBox.error = '';
      try {
        const r = await fetch('/api/books/' + encodeURIComponent(b.id), {
          method: 'DELETE', headers: { 'X-Delete-Password': this.deleteBox.pw },
        });
        if (!r.ok) {
          const d = await r.json().catch(() => ({}));
          this.deleteBox.error = d.error || ('刪除失敗：' + r.status);
          if (r.status === 403) {   // 密碼錯：清空讓他重打
            this.deleteBox.pw = '';
            this.$nextTick(() => this.$refs.deletePw && this.$refs.deletePw.focus());
          }
          return;
        }
        this.deleteBox.show = false;
        this.books = this.books.filter((x) => x.id !== b.id);
        if (this.selectedId === b.id) {   // 刪到的是目前選的 → 清空，改選下一本
          this.selectedId = ''; this.book = null; this._resetView();
          if (this.books.length) this.selectBook(this.books[0].id);
        }
      } catch (e) {
        console.error('deleteBook', e);
        this.deleteBox.error = '刪除失敗：' + e;
      } finally {
        this.deleteBox.busy = false;
      }
    },

    // 對檢視器裡每塊程式碼：highlight.js 上色 ＋ 注入右上角「複製」鈕
    enhanceCode() {
      const root = this.$refs.viewer;
      if (!root) return;
      root.querySelectorAll('pre > code').forEach((code) => {
        const pre = code.parentElement;
        if (pre.dataset.enhanced) return;       // 同一塊不重複處理
        pre.dataset.enhanced = '1';
        if (window.hljs) window.hljs.highlightElement(code);
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'code-copy';
        btn.textContent = '複製';
        btn.addEventListener('click', async () => {
          const text = code.textContent;
          let ok = false;
          try { await navigator.clipboard.writeText(text); ok = true; }
          catch (e) {                                  // fallback：execCommand（免 clipboard 權限/安全性限制）
            const ta = document.createElement('textarea');
            ta.value = text; ta.style.position = 'fixed'; ta.style.top = '-9999px';
            document.body.appendChild(ta); ta.focus(); ta.select();
            try { ok = document.execCommand('copy'); } catch (e2) { /* ignore */ }
            document.body.removeChild(ta);
          }
          btn.textContent = ok ? '已複製' : '複製失敗';
          setTimeout(() => { btn.textContent = '複製'; }, 1200);
        });
        pre.appendChild(btn);
      });
    },

    // 對每張插圖：若這章有對照譯圖（figX-Y.<語言碼>.png，來自 /figs 清單）就加「譯圖／原圖」原地切換。
    // 副檔名用「目前語言資料夾名」推 → 切到哪個語言層就找那個語言的譯圖，永遠同步。
    enhanceFigures() {
      const root = this.$refs.viewer;
      if (!root || !this.transFigs.length || !this.lang) return;
      const suf = '.' + this.lang + '.png';
      root.querySelectorAll('img').forEach((img) => {
        if (img.dataset.figDone) return;
        const src = img.getAttribute('src') || '';
        const file = src.split('/').pop().split('?')[0];          // figX-Y.png
        if (!/\.png$/i.test(file)) return;
        const transFile = file.replace(/\.png$/i, suf);           // figX-Y.<lang>.png
        if (transFile === file || !this.transFigs.includes(transFile)) return;  // 這張沒譯圖 → 不動
        img.dataset.figDone = '1';
        this._mountFigToggle(img, src, src.replace(/\.png(\?|$)/i, suf + '$1'));
      });
    },
    _mountFigToggle(img, origSrc, transSrc) {
      if (!img.isConnected) return;
      const wrap = document.createElement('div');
      wrap.className = 'fig-compare';
      img.parentNode.insertBefore(wrap, img);
      const bar = document.createElement('div');
      bar.className = 'fig-toggle';
      const bO = document.createElement('button'); bO.type = 'button'; bO.textContent = '原圖';
      const bT = document.createElement('button'); bT.type = 'button'; bT.textContent = '譯圖';
      const hint = document.createElement('span'); hint.className = 'fig-hint';
      const setMode = (trans) => {
        img.src = trans ? transSrc : origSrc;
        bT.classList.toggle('active', trans);
        bO.classList.toggle('active', !trans);
        hint.textContent = trans ? '圖內文字已翻成中文，有疑問以原圖為準' : '書上原圖（點「譯圖」看翻譯版）';
      };
      bar.appendChild(bO); bar.appendChild(bT); bar.appendChild(hint);
      wrap.appendChild(bar);
      wrap.appendChild(img);          // 把 img 搬進 wrap（接在 bar 後面）
      bO.onclick = () => setMode(false);
      bT.onclick = () => setMode(true);
      setMode(false);                 // 預設顯示原裁切圖（忠實）；譯圖讓使用者自己點
    },

    _resetView() { this.lang = ''; this.fmt = ''; this._resetDoc(); },
    _resetDoc() { this.ch = ''; this.docHtml = ''; this.chAudio = ''; this.docLoading = false; this._docReq = (this._docReq || 0) + 1; },   // 序號 +1：還在路上的舊請求作廢
  },
}).mount('#app');
