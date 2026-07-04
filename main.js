
const navToggle = document.getElementById('navToggle');
const navLinks  = document.getElementById('navLinks');
if (navToggle) {
  navToggle.addEventListener('click', () => {
    navLinks.classList.toggle('open');
  });
}


setTimeout(() => {
  document.querySelectorAll('.flash').forEach(el => {
    el.style.animation = 'slideIn 0.3s ease reverse';
    setTimeout(() => el.remove(), 300);
  });
}, 5000);

function animateCounter(el) {
  const target = parseFloat(el.dataset.target);
  const isFloat = el.dataset.float === 'true';
  const suffix  = el.dataset.suffix || '';
  const duration = 1600;
  const step     = 16;
  const steps    = duration / step;
  let current    = 0;
  const increment = target / steps;

  const timer = setInterval(() => {
    current += increment;
    if (current >= target) {
      current = target;
      clearInterval(timer);
    }
    el.textContent = (isFloat ? current.toFixed(1) : Math.floor(current)) + suffix;
  }, step);
}

const counters = document.querySelectorAll('[data-target]');
if (counters.length) {
  const observer = new IntersectionObserver(entries => {
    entries.forEach(entry => {
      if (entry.isIntersecting) {
        animateCounter(entry.target);
        observer.unobserve(entry.target);
      }
    });
  }, { threshold: 0.3 });
  counters.forEach(c => observer.observe(c));
}

const starLabels = document.querySelectorAll('.star-rating label');
starLabels.forEach(label => {
  label.addEventListener('click', () => {
    const input = label.previousElementSibling;
    if (input && input.type === 'radio') input.checked = true;
  });
});


document.querySelectorAll('a[href^="#"]').forEach(a => {
  a.addEventListener('click', e => {
    const target = document.querySelector(a.getAttribute('href'));
    if (target) { e.preventDefault(); target.scrollIntoView({ behavior: 'smooth' }); }
  });
});

document.querySelectorAll('.result-card, .lawyer-card').forEach(card => {
  card.addEventListener('mousemove', e => {
    const rect = card.getBoundingClientRect();
    const x = ((e.clientX - rect.left) / rect.width  - 0.5) * 4;
    const y = ((e.clientY - rect.top)  / rect.height - 0.5) * -4;
    card.style.transform = `translateY(-4px) perspective(600px) rotateX(${y}deg) rotateY(${x}deg)`;
  });
  card.addEventListener('mouseleave', () => {
    card.style.transform = '';
  });
});

const filterSelects = document.querySelectorAll('.auto-submit');
filterSelects.forEach(sel => {
  sel.addEventListener('change', () => sel.closest('form').submit());
});

document.querySelectorAll('.progress-fill').forEach(bar => {
  const pct = bar.dataset.pct || 0;
  setTimeout(() => { bar.style.width = pct + '%'; }, 200);
});

window.copyText = (text, btn) => {
  navigator.clipboard.writeText(text).then(() => {
    const orig = btn.innerHTML;
    btn.innerHTML = '<i class="fas fa-check"></i> Copied';
    setTimeout(() => btn.innerHTML = orig, 2000);
  });
};


document.querySelectorAll('form[data-validate]').forEach(form => {
  form.addEventListener('submit', e => {
    let valid = true;
    form.querySelectorAll('[required]').forEach(field => {
      if (!field.value.trim()) {
        field.style.borderColor = 'var(--error)';
        valid = false;
      } else {
        field.style.borderColor = '';
      }
    });
    if (!valid) e.preventDefault();
  });
});