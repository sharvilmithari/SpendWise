(() => {
  if (window.spendwiseMotion) return;
  window.spendwiseMotion = true;
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const fine = matchMedia('(hover:hover) and (pointer:fine)');
  const format = new Intl.NumberFormat('en-IN', {minimumFractionDigits:2, maximumFractionDigits:2});
  let masked = false;

  function mask(button) {
    button.setAttribute('aria-pressed', String(masked));
    button.textContent = masked ? 'Show balance' : 'Hide balance';
    button.parentElement.querySelector('strong').setAttribute('aria-hidden', String(masked));
  }
  document.addEventListener('click', event => {
    if (event.target.matches('.account-landscape .privacy')) {
      masked = !masked;
      mask(event.target);
    }
  });

  function track() {
    const group = document.querySelector('.st-key-destination [role=radiogroup]');
    const label = group?.querySelector('input:checked')?.closest('label');
    if (!label || !label.offsetHeight) return;
    group.style.setProperty('--top', label.offsetTop + 'px');
    group.style.setProperty('--size', label.offsetHeight + 'px');
    group.classList.add('tracking');
  }
  document.addEventListener('change', () => requestAnimationFrame(track));
  window.addEventListener('resize', track);

  function count(node) {
    const original = node.textContent.trim();
    if (reduced.matches || !/^-?₹[\d,]+\.\d\d$/.test(original)) return;
    const amount = Number(original.replace(/[₹,]/g, ''));
    const start = performance.now();
    // Keep the actual value available to screen readers during the animation.
    node.setAttribute('aria-label', original);
    function tick(time) {
      if (!node.isConnected) return;
      const t = reduced.matches ? 1 : Math.max(0, Math.min(1, (time - start) / 960));
      node.textContent = t === 1 ? original : (amount < 0 ? '-₹' : '₹') + format.format(Math.abs(amount)*(1-(1-t)**3));
      if (t < 1) requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  }

  function typeReply(node) {
    if (reduced.matches) return;
    const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
    const parts = [];
    let length = 0;
    while (walker.nextNode()) {
      const text = walker.currentNode;
      parts.push({text, start:length, value:text.data});
      length += text.length;
    }
    const start = performance.now();
    function frame(now) {
      if (!node.isConnected) return;
      const end = reduced.matches ? length : Math.ceil(length * (now-start) / Math.min(1600, length*18));
      for (const part of parts) {
        const next = part.value.slice(0, Math.max(0,end-part.start));
        if (part.text.data !== next) part.text.data = next;
      }
      if (end < length) requestAnimationFrame(frame);
    }
    if (length) requestAnimationFrame(frame);
  }

  function highlight(chart, index) {
    chart.querySelectorAll('circle').forEach((ring,i) => ring.classList.toggle('active',i===index));
    chart.querySelectorAll('button').forEach((row,i) => row.classList.toggle('active',i===index));
  }
  function svgNode(name, attrs) {
    const shape = document.createElementNS("http://www.w3.org/2000/svg",name);
    for (const [key,value] of Object.entries(attrs)) shape.setAttribute(key,value);
    return shape;
  }
  function drawRings(chart) {
    const svg = svgNode("svg",{viewBox:"0 0 120 120","aria-hidden":true});
    let offset = 0;
    for (const row of chart.querySelectorAll("button")) {
      const share = Number(row.dataset.share ?? parseFloat(row.querySelector("small").textContent));
      svg.append(svgNode("circle",{cx:60,cy:60,r:50,pathLength:100,
        stroke:row.style.getPropertyValue("--slice"),"stroke-dasharray":share+" 100","stroke-dashoffset":-offset}));
      offset += share;
    }
    chart.querySelector(".wheel").prepend(svg);
  }
  function drawCurve(node) {
    const bars = [...node.querySelectorAll("button")];
    const width = bars.length * 120;
    const points = bars.map((bar,i) => {
      const height = parseFloat(bar.style.getPropertyValue("--height"));
      return (120*i+60)+","+(160-1.6*height);
    }).join(" ");
    const svg = svgNode("svg",{viewBox:"0 0 "+width+" 160",preserveAspectRatio:"none","aria-hidden":true});
    svg.append(svgNode("polyline",{points,pathLength:1}));
    node.firstElementChild.append(svg);
  }
  function mount() {
    track();
    if (!document.querySelector('.st-key-destination')) masked = false;
    document.querySelectorAll('.account-landscape strong,.metric-value,.privacy,.spending-plot,.breakdown:has(.wheel),.st-key-new_reply [data-testid=stMarkdownContainer]').forEach(node => {
      if (node.dataset.motion) return;
      node.dataset.motion = 'ready';
      if (node.matches('.privacy')) mask(node);
      else if (node.matches('.spending-plot')) drawCurve(node);
      else if (node.matches('.breakdown:has(.wheel)')) {
        drawRings(node);
        for (const selector of ['circle','button']) {
          node.querySelectorAll(selector).forEach((item,i) => {
            item.onpointerenter = item.onfocus = () => highlight(node,i);
            item.onpointerleave = item.onblur = () => highlight(node,-1);
          });
        }
      } else if (node.closest('.st-key-new_reply')) typeReply(node);
      else count(node);
    });
  }
  // Streamlit replaces individual elements during reruns.
  let scheduled = false;
  new MutationObserver(changes => {
    if (scheduled || !changes.some(c => [...c.addedNodes].some(n => n.nodeType === 1))) return;
    scheduled = true;
    requestAnimationFrame(() => {scheduled=false; mount()});
  }).observe(document.body,{subtree:true,childList:true});
  mount();

  const magnetic = '.st-key-hero_copy button,.st-key-quick_actions button,.stFormSubmitButton button';
  document.addEventListener('pointermove', event => {
    if (!fine.matches || reduced.matches) return;
    const el = event.target.closest('.metric-card,' + magnetic);
    if (!el) return;
    const box = el.getBoundingClientRect();
    const x = (event.clientX-box.left)/box.width-.5;
    const y = (event.clientY-box.top)/box.height-.5;
    if (el.matches('.metric-card')) {
      el.style.setProperty('--rx', -6*y+'deg');
      el.style.setProperty('--ry', 7*x+'deg');
    } else el.style.translate = x*7+'px '+y*6+'px';
  });
  document.addEventListener('pointerout', event => {
    const button = event.target.closest(magnetic);
    if (button && !button.contains(event.relatedTarget)) button.style.removeProperty('translate');
  });
})();