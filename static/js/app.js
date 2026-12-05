document.addEventListener('DOMContentLoaded', () => {
  const top = document.getElementById('top');
  const onScroll = () => top.classList.toggle('s', scrollY > 10);
  onScroll(); addEventListener('scroll', onScroll, { passive: true });

  const burger = document.querySelector('.burger'), nav = document.querySelector('.nav');
  burger.addEventListener('click', () => burger.setAttribute('aria-expanded', nav.classList.toggle('open')));

  // reveal on scroll (cards, sections, steps get tagged automatically)
  document.querySelectorAll('.card,.shead,.facts div,.stats div').forEach(el => el.classList.add('rv'));
  const io = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); } }), { threshold: .12 });
  document.querySelectorAll('.rv').forEach(el => io.observe(el));

  // confirm destructive admin actions
  document.querySelectorAll('form[data-confirm]').forEach(f =>
    f.addEventListener('submit', e => { if (!confirm(f.dataset.confirm)) e.preventDefault(); }));
});
