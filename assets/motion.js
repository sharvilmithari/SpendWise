(function startTour(attempt = 0) {
  const tour = document.querySelector('#tour');
  const hero = document.querySelector('.st-key-landing_hero');
  if (!hero || !tour || !hero.querySelector('.sw-plot') || !hero.querySelector('.st-key-hero_copy')) {
    if (attempt < 50) setTimeout(() => startTour(attempt + 1), 75);
    return;
  }
  if (tour.dataset.ready) return;
  tour.dataset.ready = 'true';
  const find = selector => tour.querySelector(selector);
  const money = value => '₹' + value.toLocaleString('en-IN');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const categories = [
    ['Food', '#ff836b', [2100, 1900, 2600, 2800, 2400, 3000]],
    ['Travel', '#9497ff', [900, 1500, 800, 1900, 1300, 1800]],
    ['Shopping', '#e6c77b', [2200, 950, 1850, 1100, 2000, 1600]],
    ['Rent', '#34d399', [5400, 5400, 5400, 6000, 6000, 6000]]
  ];
  function tabs(selector, select) {
    const buttons = [...find(selector).querySelectorAll('button')];
    function activate(index) {
      buttons.forEach((b, i) => b.setAttribute('aria-pressed', i === index));
      select(index);
    }
    buttons.forEach((button, index) => button.onclick = () => activate(index));
    activate(0);
  }
  tabs('#flow', income => {
    const entries = income ? [['Salary', 35000], ['Freelance', 5000]] :
      categories.map(([label, , values]) => [label, values.at(-1)]);
    find('.wallet').classList.toggle('incoming', !!income);
    find('#streams').innerHTML = entries.map(([name, amount]) =>
      '\x3cdiv>\x3ci>\x3c/i>' + name + '\x3cb>' + (income ? '+' : '−') + money(amount) + '\x3c/b>\x3c/div>').join('');
  });
  const total = categories.reduce((sum, row) => sum + row[2].at(-1), 0);
  find('#categories').innerHTML = categories.map(([label, color, values]) =>
    '\x3cbutton style="--tint:' + color + '">' + label + '\x3cb>' + money(values.at(-1)) + '\x3c/b>\x3c/button>').join('');
  tabs('#categories', index => {
    const [label, color, values] = categories[index];
    let start = 0;
    const stops = categories.map(([, tint, series], i) => {
      const end = start + series.at(-1) / total * 100;
      const stop = tint + (i === index ? '' : '70') + ' ' + start + '% ' + end + '%';
      start = end;
      return stop;
    });
    find('#donut').style.background = 'conic-gradient(' + stops.join(',') + ')';
    find('#slice').innerHTML = label + '\x3cstrong>' + Math.round(values.at(-1) / total * 100) + '%\x3c/strong>';
    find('#months').innerHTML = values.map((amount,i) =>
      '\x3cdiv>' + money(amount) + '\x3ci style="background:' + color + ';height:' +
      amount / Math.max(...values) * 70 + '%">\x3c/i>' + ['Jan','Feb','Mar','Apr','May','Jun'][i] + '\x3c/div>').join('');
  });
  const limit = find('#limit');
  limit.oninput = () => {
    const left = Number(limit.value) - total;
    find('#budget-left').textContent = money(Number(limit.value)) + ' limit · ' +
      money(Math.abs(left)) + (left < 0 ? ' over budget' : ' left');
  };
  limit.oninput();
  const saved = find('#saved');
  const ring = find('#savings-ring');
  saved.oninput = () => {
    const amount = Number(saved.value);
    find('#progress').textContent = money(amount) + ' saved';
    ring.style.setProperty('--fill', amount/1000+'%');
    ring.firstElementChild.textContent = amount/1000+'%';
  };
  saved.oninput();
  const people = find('#people');
  people.oninput = () => {
    const count = Number(people.value);
    const share = 2400 / count;
    find('#friends').innerHTML = ['Dev','Mira','Jay','Tara'].slice(0, count - 1).map(name =>
      '\x3cdiv>\x3cb>' + name[0] + '\x3c/b>' + name + '\x3cspan>' + money(share) + '\x3c/span>\x3c/div>').join('');
    find('#owed').textContent = count + ' people · Asha gets back ' + money(2400 - share);
  };
  people.oninput();
  let typing;
  function reply() {
    const answer = find('#answer span');
    const message = answer.dataset.message || answer.textContent;
    answer.dataset.message = message;
    cancelAnimationFrame(typing);
    if (reduced.matches) {
      answer.textContent = message;
      return;
    }
    const start = performance.now();
    function tick(now) {
      if (!answer.isConnected) return;
      const count = reduced.matches ? message.length : Math.floor((now-start)/14);
      answer.textContent = message.slice(0,count);
      if (count < message.length) typing = requestAnimationFrame(tick);
    }
    typing = requestAnimationFrame(tick);
  }
  tabs('#questions', index => {
    find('#question').textContent = find('#questions').children[index].textContent;
    find('#answer').innerHTML = '\x3cspan>' + [
      'You spent ₹12,400 of your ₹20,000 budget. That leaves ₹7,600 for the rest of June.',
      'Rent was your largest expense at ₹6,000, about 48% of your June spending. Food came next at ₹3,000.'
    ][index] + '\x3c/span>';
    if (find('#copilot').classList.contains('visible')) reply();
  });
  const observer = new IntersectionObserver(entries => entries.forEach(entry => {
    entry.target.classList.toggle('visible', entry.isIntersecting);
    if (entry.target.id === 'copilot' && entry.isIntersecting) reply();
  }), { threshold: .08 });
  tour.querySelectorAll('section').forEach(section => observer.observe(section));

  const scene = hero.querySelector('.sw-scene');
  const plot = scene.querySelector('.sw-plot');
  const points = [95100,118500,111800,141200,154470,173625];
  const line = 'M0 131 C25 133 38 95 60 100 S81 82 100 80 S128 112 155 101 S183 90 200 94 S235 62 259 69 S284 37 300 36 S342 56 360 43 S383 14 400 24 S424 48 450 30 S476 4 500 0';
  function svg(tag,attributes,parent) {
    const node = document.createElementNS('http://www.w3.org/2000/svg',tag);
    for (const [key,value] of Object.entries(attributes)) node.setAttribute(key,value);
    parent.append(node);
    return node;
  }
  const chart = svg('svg',{viewBox:'0 0 500 165',preserveAspectRatio:'none','aria-hidden':true},plot);
  const gradient = svg('linearGradient',{id:'sw-haze',x1:0,y1:0,x2:0,y2:1},svg('defs',{},chart));
  svg('stop',{offset:0,'stop-color':'#8c7bff','stop-opacity':.55},gradient);
  svg('stop',{offset:1,'stop-color':'#8564ff','stop-opacity':0},gradient);
  svg('path',{d:line+' V165 H0 Z',fill:'url(#sw-haze)'},chart);
  svg('path',{d:line,fill:'none',stroke:'#b29aff','stroke-width':3,'vector-effect':'non-scaling-stroke',pathLength:1},chart);
  ['Jan','Feb','Mar','Apr','May','Jun'].forEach((month,i)=>{
    const button = document.createElement('button');
    button.type = 'button';
    button.style.left = i*20+'%';
    button.style.setProperty('--y',[131,80,94,36,24,0][i]/165*100+'%');
    button.textContent = month;
    button.dataset.value = money(points[i]);
    button.setAttribute('aria-label',month+' balance '+money(points[i]));
    plot.append(button);
  });
  scene.onpointermove = e => {
    if (reduced.matches || e.pointerType !== 'mouse') return;
    const box = scene.getBoundingClientRect();
    scene.style.setProperty('--pitch', (0.5-(e.clientY-box.top)/box.height)*7+'deg');
    scene.style.setProperty('--yaw', ((e.clientX-box.left)/box.width-0.5)*9+'deg');
  };
  scene.onpointerleave = () => {
    scene.style.removeProperty('--pitch');
    scene.style.removeProperty('--yaw');
  };
  const nav = hero.querySelector('.st-key-hero_nav');
  const jump = e => {
    const link = e.target.closest('a[href^="#"]');
    if (!link) return;
    const target = document.getElementById(link.hash.slice(1));
    if (!target) return;
    e.preventDefault();
    target.scrollIntoView({behavior:reduced.matches?'instant':'smooth'});
  };
  nav.onclick = tour.onclick = jump;
  const cleanup = new MutationObserver(() => {
    if (!tour.isConnected) {
      observer.disconnect();
      cleanup.disconnect();
    }
  });
  cleanup.observe(document.body,{childList:true,subtree:true});
})();
