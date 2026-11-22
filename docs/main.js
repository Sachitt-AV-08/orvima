/* orvima — site interactions. No framework, no build step. */

// ---- Install tab switching ----
(function () {
  const tabs = document.querySelectorAll('.install-tab');
  const panels = document.querySelectorAll('.install-panel');
  const currentCmd = document.getElementById('installcmd');

  const commands = {
    win: 'irm https://raw.githubusercontent.com/Sachitt-AV-08/orvima/main/install.ps1 | iex',
    unix: 'curl -fsSL https://raw.githubusercontent.com/Sachitt-AV-08/orvima/main/install.sh | bash',
    src: 'git clone https://github.com/Sachitt-AV-08/orvima\ncd orvima && uv sync'
  };

  tabs.forEach(tab => {
    tab.addEventListener('click', () => {
      const os = tab.dataset.os;

      tabs.forEach(t => {
        t.classList.remove('active');
        t.setAttribute('aria-selected', 'false');
      });
      tab.classList.add('active');
      tab.setAttribute('aria-selected', 'true');

      panels.forEach(p => {
        p.classList.remove('active');
      });
      document.getElementById('panel-' + os).classList.add('active');

      if (currentCmd && commands[os]) {
        const code = currentCmd.querySelector('code');
        if (code) code.textContent = commands[os];
      }
    });
  });
})();

// ---- Fetch and render transcript from transcript.json ----
(function () {
  const happy = document.getElementById('term-happy');
  const gate = document.getElementById('term-gate');

  function render(termEl, lines) {
    if (!termEl) return;
    lines.forEach(line => {
      const div = document.createElement('div');
      div.className = 'line';
      if (line.cls) {
        const span = document.createElement('span');
        span.className = line.cls;
        span.textContent = line.text;
        div.appendChild(span);
      } else {
        div.textContent = line.text;
      }
      termEl.appendChild(div);
    });
  }

  function fail(termEl, msg) {
    if (!termEl) return;
    termEl.textContent = '';
    const div = document.createElement('div');
    div.className = 'line fail';
    div.textContent = msg;
    termEl.appendChild(div);
  }

  fetch('transcript.json')
    .then(async (resp) => {
      if (!resp.ok) throw new Error('transcript unavailable');
      return resp.json();
    })
    .then((data) => {
      // Render happy path from the first goal's transcript
      const goals = data.goals || {};
      const happyKey = Object.keys(goals).find((k) => goals[k].goal === 'send a message to Acme support');
      if (happyKey && happy) {
        const transcript = goals[happyKey].transcript || '';
        const lines = [];
        for (const raw of transcript.split('\n')) {
          const trimmed = raw.trim();
          if (!trimmed) continue;
          if (trimmed.startsWith('transcript:')) continue;
          if (trimmed.startsWith('goal:')) {
            lines.push({ cls: 'meta', text: '[orvima] ' + trimmed });
            continue;
          }
          const m = trimmed.match(/^step (\d+): (browse_\w+)\(/);
          if (m) {
            lines.push({ cls: 'stepno', text: m[1] });
            lines.push({ cls: 'tool', text: ' ' + trimmed.slice(trimmed.indexOf(m[2])) });
            continue;
          }
          if (trimmed.startsWith('-> ok=True')) {
            const verified = trimmed.includes("'verified': True");
            lines.push({ cls: verified ? 'ok' : 'unverified', text: '  ' + trimmed });
            continue;
          }
          if (trimmed.startsWith('->')) {
            lines.push({ cls: 'meta', text: '  ' + trimmed });
            continue;
          }
          lines.push({ cls: 'meta', text: '  ' + trimmed });
        }
        render(happy, lines);
      }

      // Render gate refusal
      const gateData = data.gate || {};
      if (gate && gateData.transcript) {
        const glines = [];
        for (const raw of gateData.transcript.split('\n')) {
          const trimmed = raw.trim();
          if (!trimmed) continue;
          if (trimmed.startsWith('step 1:')) {
            const mm = trimmed.match(/browse_click\(/);
            if (mm) {
              glines.push({ cls: 'stepno', text: '1' });
              glines.push({ cls: 'tool', text: ' ' + trimmed.slice(trimmed.indexOf('browse_click')) });
              continue;
            }
          }
          if (trimmed.includes('allowed=False')) {
            glines.push({ cls: 'gate-warn', text: '  ' + trimmed });
            continue;
          }
          if (trimmed.includes('pending approval')) {
            glines.push({ cls: 'gate-info', text: '  ' + trimmed });
            continue;
          }
          if (trimmed.includes('risk shown')) {
            glines.push({ cls: 'gate-info', text: '  ' + trimmed });
            continue;
          }
          if (trimmed.includes('the click never ran')) {
            glines.push({ cls: 'fail', text: '  ' + trimmed });
            continue;
          }
          glines.push({ cls: 'meta', text: '  ' + trimmed });
        }
        render(gate, glines);
      }
    })
    .catch(() => {
      fail(happy, 'transcript unavailable');
      fail(gate, 'transcript unavailable');
    });
})();

// ---- Terminal animation for diff cards ----
(function () {
  const otherTerm = document.getElementById('term-other');
  const orvimaTerm = document.getElementById('term-orvima');
  if (!otherTerm || !orvimaTerm) return;

  const otherLines = [
    { cls: 'tool', text: '$ browse_click { selector: "button.delete" }' },
    { cls: 'ok', text: '{ "ok": true, "clicked": true }' },
    { cls: 'meta', text: '// never re-reads DOM' },
    { cls: 'meta', text: '// no verification' },
    { cls: 'fail', text: '// button was disabled → silent fail' }
  ];

  const orvimaLines = [
    { cls: 'tool', text: '$ browse_click { selector: "button.delete" }' },
    { cls: 'meta', text: 'click dispatched → re-reading DOM...' },
    { cls: 'ok', text: '{ "ok": true, "verified": true, "dom_changed": true }' },
    { cls: 'meta', text: '// verified: DOM mutation confirmed' },
    { cls: 'gate-warn', text: '// if gate triggers: verified: false, reason logged' }
  ];

  function animateTerm(term, lines, delay = 150) {
    let i = 0;
    function next() {
      if (i >= lines.length) return;
      const line = document.createElement('div');
      line.className = 'line';
      if (lines[i].cls) {
        const span = document.createElement('span');
        span.className = lines[i].cls;
        span.textContent = lines[i].text;
        line.appendChild(span);
      } else {
        line.textContent = lines[i].text;
      }
      term.appendChild(line);
      term.scrollTop = term.scrollHeight;
      i++;
      setTimeout(next, delay);
    }
    next();
  }

  const diffObserver = new IntersectionObserver((entries) => {
    entries.forEach(entry => {
      if (entry.isIntersecting) {
        const termEl = entry.target;
        if (termEl.id === 'term-other') animateTerm(otherTerm, otherLines);
        else if (termEl.id === 'term-orvima') animateTerm(orvimaTerm, orvimaLines);
        diffObserver.unobserve(entry.target);
      }
    });
  }, { threshold: 0.5 });

  diffObserver.observe(otherTerm);
  diffObserver.observe(orvimaTerm);
})();

// ---- Scroll reveal ----
(function () {
  const revealElements = document.querySelectorAll('[data-reveal]');
  if (!revealElements.length) return;

  const observer = new IntersectionObserver((entries) => {
    entries.forEach(entry => {
      if (entry.isIntersecting) {
        entry.target.classList.add('visible');
        observer.unobserve(entry.target);
      }
    });
  }, { threshold: 0.12, rootMargin: '0px 0px -40px 0px' });

  revealElements.forEach(el => observer.observe(el));
})();

// ---- Nav scroll state ----
(function () {
  const site = document.querySelector('.site');
  if (!site) return;

  let lastY = 0;
  function onScroll() {
    const y = window.scrollY;
    if (y > 20) site.classList.add('scrolled');
    else site.classList.remove('scrolled');
    lastY = y;
  }
  window.addEventListener('scroll', onScroll, { passive: true });
})();

// ---- Mobile menu toggle ----
(function () {
  const btn = document.querySelector('.mobile-menu-btn');
  const menu = document.getElementById('mobile-menu');
  if (!btn || !menu) return;

  btn.addEventListener('click', () => {
    const expanded = btn.getAttribute('aria-expanded') === 'true';
    btn.setAttribute('aria-expanded', String(!expanded));
    menu.hidden = expanded;
  });

  menu.querySelectorAll('a').forEach(link => {
    link.addEventListener('click', () => {
      btn.setAttribute('aria-expanded', 'false');
      menu.hidden = true;
    });
  });
})();

// ---- Canvas background ----
(function () {
  const canvas = document.getElementById('bg-canvas');
  if (!canvas) return;

  const ctx = canvas.getContext('2d');
  let width = 0, height = 0;
  let particles = [];
  let animationId = null;
  let reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function resize() {
    width = canvas.width = window.innerWidth;
    height = canvas.height = window.innerHeight;
  }

  function createParticles() {
    particles = [];
    const count = Math.min(60, Math.floor((width * height) / 18000));
    for (let i = 0; i < count; i++) {
      particles.push({
        x: Math.random() * width,
        y: Math.random() * height,
        r: Math.random() * 1.5 + 0.5,
        vx: (Math.random() - 0.5) * 0.3,
        vy: (Math.random() - 0.5) * 0.3,
        alpha: Math.random() * 0.4 + 0.1,
        hue: Math.random() > 0.7 ? 42 : 210 // accent gold or cyan
      });
    }
  }

  function draw() {
    if (reducedMotion) return;
    ctx.clearRect(0, 0, width, height);

    for (let i = 0; i < particles.length; i++) {
      const p1 = particles[i];
      for (let j = i + 1; j < particles.length; j++) {
        const p2 = particles[j];
        const dx = p2.x - p1.x;
        const dy = p2.y - p1.y;
        const dist = Math.sqrt(dx * dx + dy * dy);
        if (dist < 140) {
          const opacity = (1 - dist / 140) * 0.08;
          ctx.beginPath();
          ctx.moveTo(p1.x, p1.y);
          ctx.lineTo(p2.x, p2.y);
          ctx.strokeStyle = `rgba(245, 165, 36, ${opacity})`;
          ctx.lineWidth = 0.5;
          ctx.stroke();
        }
      }
    }

    particles.forEach(p => {
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
      ctx.fillStyle = p.hue === 42
        ? `rgba(245, 165, 36, ${p.alpha})`
        : `rgba(78, 201, 160, ${p.alpha * 0.6})`;
      ctx.fill();

      p.x += p.vx;
      p.y += p.vy;

      if (p.x < 0) p.x = width;
      if (p.x > width) p.x = 0;
      if (p.y < 0) p.y = height;
      if (p.y > height) p.y = 0;
    });

    animationId = requestAnimationFrame(draw);
  }

  function init() {
    resize();
    createParticles();
    if (!reducedMotion) draw();
  }

  window.addEventListener('resize', () => {
    cancelAnimationFrame(animationId);
    resize();
    createParticles();
    if (!reducedMotion) draw();
  }, { passive: true });

  document.addEventListener('visibilitychange', () => {
    if (document.hidden) cancelAnimationFrame(animationId);
    else if (!reducedMotion) draw();
  });

  init();
})();

// ---- Smooth scroll for anchor links ----
document.querySelectorAll('a[href^="#"]').forEach(anchor => {
  anchor.addEventListener('click', function (e) {
    const targetId = this.getAttribute('href');
    if (targetId === '#') return;
    const target = document.querySelector(targetId);
    if (target) {
      e.preventDefault();
      target.scrollIntoView({ behavior: 'smooth', block: 'start' });
      target.focus({ preventScroll: true });
    }
  });
});

// ---- Copy-to-clipboard for code blocks ----
(function () {
  function makeClip() {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'copy-btn';
    btn.textContent = 'Copy';
    btn.addEventListener('click', () => {
      const pre = btn.closest('pre') || btn.parentElement;
      const code = (pre && pre.querySelector('code')) || pre;
      navigator.clipboard.writeText(code ? code.textContent : '').then(() => {
        btn.textContent = 'Copied';
        setTimeout(() => (btn.textContent = 'Copy'), 1600);
      });
    });
    return btn;
  }
  document.querySelectorAll('pre').forEach(pre => {
    if (pre.querySelector('.copy-btn')) return;
    pre.style.position = 'relative';
    const btn = makeClip();
    pre.appendChild(btn);
  });
})();
