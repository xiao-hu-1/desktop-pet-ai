// 精确约束版 script.js（二分查找射线投射 + 瞳孔半径余量）
// .eye 容器 90×70，瞳孔 15px 黑点，mask 可选
// 若 mask 不存在或加载失败，回退到椭圆约束（rx/ry）

const MAX_OFFSET_X = 15;
const MAX_OFFSET_Y = 11;
const SMOOTH = 0.18;
const MAX_EFFECT_DISTANCE = 260;

// --- 二分查找射线约束参数 ---
const PUPIL_RADIUS = 7.5;         // CSS .pupil width/2
const MARGIN = Math.ceil(PUPIL_RADIUS) + 1;  // 8px，确保整个瞳孔圆不越界
const THRESHOLD = 0.5;            // mask 亮度阈值
const BINARY_ITERATIONS = 12;     // 二分精度 ~0.01px
const IRIS_RADIUS = 15.5;         // 角色虹膜半径（px），max偏移 = 15.5 - 7.5 = 8px

const BLINK_MIN = 2500;
const BLINK_MAX = 6500;

const stage = document.getElementById('stage');

const eyeEls = Array.from(document.querySelectorAll('.eye')).map((el, idx) => {
  return {
    el,
    pupil: el.querySelector('.pupil'),
    lidImg: el.querySelector('.lid-img'),
    relX: parseFloat(el.dataset.relx) || 0.5,
    relY: parseFloat(el.dataset.rely) || 0.5,
    center: { x: 0, y: 0 },
    current: { x: 0, y: 0 },
    maskImage: null,
    maskCanvas: null,
    maskData: null,
    maskW: 0,
    maskH: 0,
    rx: null,
    ry: null
  };
});

let pointer = { x: window.innerWidth / 2, y: window.innerHeight / 2 };

function updateEyeCenters(){
  const rect = stage.getBoundingClientRect();
  eyeEls.forEach((e, i) => {
    e.center.x = rect.left + rect.width * e.relX;
    e.center.y = rect.top  + rect.height * e.relY;
    e.el.style.left = (rect.width * e.relX) + 'px';
    e.el.style.top  = (rect.height * e.relY) + 'px';

    const eyeRect = e.el.getBoundingClientRect();
    const pupilRect = e.pupil.getBoundingClientRect();
    const pupW = pupilRect.width || parseFloat(getComputedStyle(e.pupil).width) || 22;
    const pupH = pupilRect.height || parseFloat(getComputedStyle(e.pupil).height) || 22;
    e.rx = Math.max(0, eyeRect.width / 2 - pupW / 2);
    e.ry = Math.max(0, eyeRect.height / 2 - pupH / 2);

    if (e.maskImage && e.maskImage.complete) {
      prepareMaskCanvasForEye(e, eyeRect.width, eyeRect.height);
    }
  });
}
updateEyeCenters();
window.addEventListener('resize', updateEyeCenters);

window.addEventListener('pointermove', ev => { pointer.x = ev.clientX; pointer.y = ev.clientY; });
window.addEventListener('pointerdown', ev => { pointer.x = ev.clientX; pointer.y = ev.clientY; });
stage.addEventListener('click', () => triggerBlink());

function lerp(a,b,t){ return a + (b-a) * t; }

// -------- mask loading --------
const debugEl = document.getElementById('debug');
function debug(msg){ if(debugEl){ debugEl.style.opacity='1'; debugEl.textContent = msg; if(msg.includes('2/2')){ setTimeout(()=>{debugEl.style.opacity='0.3';},3000); } } console.log(msg); }

function tryLoadMasks(){
  let loaded = 0, failed = 0;
  const leftMaskSrc = 'mask-left.png';
  const rightMaskSrc = 'mask-right.png';
  [ [0, leftMaskSrc], [1, rightMaskSrc] ].forEach(([idx, src]) => {
    const e = eyeEls[idx];
    if (!e) return;
    const img = new Image();
    img.onload = () => {
      e.maskImage = img;
      const eyeRect = e.el.getBoundingClientRect();
      prepareMaskCanvasForEye(e, eyeRect.width || 90, eyeRect.height || 70);
      loaded++;
      debug('✅ mask-'+(['left','right'][idx])+'.png 加载成功 ('+e.maskW+'x'+e.maskH+') ['+loaded+'/2 loaded, '+failed+'/2 failed]');
    };
    img.onerror = () => {
      failed++;
      e.maskImage = null;
      debug('❌ mask-'+(['left','right'][idx])+'.png 未找到 — 回退椭圆约束 ['+loaded+'/2 loaded, '+failed+'/2 failed]');
    };
    img.src = src + '?t=' + Date.now(); // cache-bust + set src AFTER handlers
  });
}

function prepareMaskCanvasForEye(e, eyeW, eyeH){
  if (!e.maskImage) return;
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.round(eyeW));
  canvas.height = Math.max(1, Math.round(eyeH));
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  ctx.clearRect(0,0,canvas.width,canvas.height);
  ctx.drawImage(e.maskImage, 0,0, e.maskImage.width, e.maskImage.height, 0,0, canvas.width, canvas.height);
  try {
    const id = ctx.getImageData(0,0,canvas.width,canvas.height);
    e.maskCanvas = canvas;
    e.maskData = id.data;
    e.maskW = canvas.width;
    e.maskH = canvas.height;
  } catch (err) {
    console.warn('Unable to read mask image data (CORS?).', err);
    e.maskCanvas = null;
    e.maskData = null;
  }
}

tryLoadMasks();

// -------- mask sampling --------
// sample mask luminance at pixel coords, returns 0..1 (1=bright=allowed, 0=dark=forbidden)
function maskLuminance(e, mx, my){
  if (!e.maskData) return 1;
  const x = Math.max(0, Math.min(e.maskW - 1, Math.round(mx)));
  const y = Math.max(0, Math.min(e.maskH - 1, Math.round(my)));
  const idx = (y * e.maskW + x) * 4;
  const r = e.maskData[idx], g = e.maskData[idx+1], b = e.maskData[idx+2];
  return (0.2126*r + 0.7152*g + 0.0722*b) / 255;
}

/* 旧版约束：终点采样 + 等比例缩放，保留用于回退 */
function findAllowedScaleByMask(e, tx, ty){
  if (!e.maskData || e.maskW === 0 || e.maskH === 0) return 1;
  const eyeRect = e.el.getBoundingClientRect();
  const eyeW = eyeRect.width, eyeH = eyeRect.height;
  const halfW = eyeW / 2, halfH = eyeH / 2;
  // Sample mask luminance at target position — soft continuous constraint
  const mx = halfW + tx;
  const my = halfH + ty;
  const maskX = (mx / eyeW) * e.maskW;
  const maskY = (my / eyeH) * e.maskH;
  const lum = maskLuminance(e, maskX, maskY);
  // Smooth mapping: lum 1.0 → scale 1.0 (free), lum 0.0 → scale 0.0 (blocked)
  // Use smoothstep-like curve for natural feel at boundaries
  return lum; // linear scale — mask blur already provides smooth gradient
}

// -------- 新版：二分查找射线投射约束 --------
// 沿瞳孔中心→目标方向发射射线，二分查找 mask 边界，减去瞳孔半径余量
function constrainByRay(e, tx, ty) {
  const dist = Math.hypot(tx, ty);
  if (dist < 0.5) return [tx, ty];  // 几乎不动，无需约束

  const eyeRect = e.el.getBoundingClientRect();
  const halfW = eyeRect.width / 2, halfH = eyeRect.height / 2;

  // 守卫：瞳孔中心必须在 mask 允许区域
  const centerLum = maskLuminance(e, halfW, halfH);
  if (centerLum < THRESHOLD) {
    console.warn('瞳孔中心在 mask 暗区，眼位可能偏差，回退无约束');
    return [tx, ty];
  }

  const angle = Math.atan2(ty, tx);
  const cosA = Math.cos(angle), sinA = Math.sin(angle);

  let lo = 0, hi = dist;
  for (let i = 0; i < BINARY_ITERATIONS; i++) {
    const mid = (lo + hi) / 2;
    const mx = halfW + mid * cosA;
    const my = halfH + mid * sinA;
    if (maskLuminance(e, mx, my) > THRESHOLD) lo = mid;
    else                                        hi = mid;
  }

  const maxDist = Math.max(0, lo - MARGIN);
  return [maxDist * cosA, maxDist * sinA];
}

// -------- animate loop --------
function animate(){
  eyeEls.forEach(e => {
    const dx = pointer.x - e.center.x;
    const dy = pointer.y - e.center.y;
    const dist = Math.hypot(dx, dy);
    const angle = Math.atan2(dy, dx);
    const t = Math.min(dist, MAX_EFFECT_DISTANCE) / MAX_EFFECT_DISTANCE;
    let tx = Math.cos(angle) * MAX_OFFSET_X * t;
    let ty = Math.sin(angle) * MAX_OFFSET_Y * t;

    if (e.maskData) {
      [tx, ty] = constrainByRay(e, tx, ty);
    } else {
      const rx = (e.rx != null && e.rx > 0) ? e.rx : MAX_OFFSET_X;
      const ry = (e.ry != null && e.ry > 0) ? e.ry : MAX_OFFSET_Y;
      if (rx > 0 && ry > 0) {
        const norm = (tx*tx)/(rx*rx) + (ty*ty)/(ry*ry);
        if (norm > 1) {
          const scale = 1 / Math.sqrt(norm);
          tx *= scale;
          ty *= scale;
        }
      } else {
        tx = Math.max(-MAX_OFFSET_X, Math.min(MAX_OFFSET_X, tx));
        ty = Math.max(-MAX_OFFSET_Y, Math.min(MAX_OFFSET_Y, ty));
      }
    }

    // --- 虹膜圆约束：瞳孔必须保持在蓝色虹膜区域内 ---
    const maxIrisDist = Math.max(0, IRIS_RADIUS - PUPIL_RADIUS);
    const irisDist = Math.hypot(tx, ty);
    if (irisDist > maxIrisDist && irisDist > 0.01) {
      const s = maxIrisDist / irisDist;
      tx *= s;
      ty *= s;
    }

    e.current.x = lerp(e.current.x, tx, SMOOTH);
    e.current.y = lerp(e.current.y, ty, SMOOTH);

    // --- 方向性挤压：近虹膜边界时沿运动方向压扁 ---
    const curDist = Math.hypot(e.current.x, e.current.y);
    const ratio = maxIrisDist > 0 ? curDist / maxIrisDist : 0;  // 0=中心, 1=边界
    if (ratio > 0.7) {
      const strength = (ratio - 0.7) / 0.3;                       // 0→1
      const sx = 1 - strength * 0.22;                             // 运动方向压扁 1→0.78
      const sy = 1 + strength * 0.10;                             // 垂直方向微胀 1→1.10
      const pushAngle = Math.atan2(ty, tx);                       // 鼠标推动方向
      e.pupil.style.transform = `translate(-50%,-50%) translate(${e.current.x}px, ${e.current.y}px) rotate(${pushAngle}rad) scale(${sx}, ${sy}) rotate(${-pushAngle}rad)`;
    } else {
      e.pupil.style.transform = `translate(-50%,-50%) translate(${e.current.x}px, ${e.current.y}px)`;
    }
  });
  requestAnimationFrame(animate);
}
requestAnimationFrame(animate);

// -------- blink --------
let blinkTimeout = null;
function scheduleNextBlink(){
  clearTimeout(blinkTimeout);
  const next = BLINK_MIN + Math.random() * (BLINK_MAX - BLINK_MIN);
  blinkTimeout = setTimeout(() => {
    triggerBlink();
    scheduleNextBlink();
  }, next);
}
scheduleNextBlink();

function triggerBlink(){
  eyeEls.forEach(e => {
    if (!e.lidImg) return;
    if (e.lidImg.classList.contains('blinking')) return;
    e.pupil.classList.add('shrink');
    e.lidImg.classList.add('blinking');
    const onAnimEnd = () => {
      e.lidImg.classList.remove('blinking');
      e.pupil.classList.remove('shrink');
      e.lidImg.removeEventListener('animationend', onAnimEnd);
    };
    e.lidImg.addEventListener('animationend', onAnimEnd);
  });
}

const petImg = document.getElementById('pet');
petImg.addEventListener('load', updateEyeCenters);
new ResizeObserver(updateEyeCenters).observe(stage);

window.addEventListener('pointerleave', () => {
  const rect = stage.getBoundingClientRect();
  pointer.x = rect.left + rect.width * 0.5;
  pointer.y = rect.top  + rect.height * 0.33;
});
