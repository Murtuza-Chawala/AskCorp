// Draw the masthead as a reproducible ink landscape at device resolution.
function drawLandscape(canvas) {
  const ctx = canvas.getContext('2d'),
    ratio = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = 600 * ratio;
  canvas.height = 190 * ratio;
  ctx.scale(ratio, ratio);
  let seed = 271;
  const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const { sin, cos, PI } = Math;
  ctx.fillStyle = '#ff702e';
  ctx.beginPath();
  ctx.arc(401, 75, 44, 0, 2 * PI);
  ctx.fill();
  function pine(x, y, h) {
    ctx.beginPath();
    ctx.moveTo(x, y - h);
    for (const side of [-1, 1]) {
      for (let j = 1; j <= 11; j++) {
        const d = (h * j) / 11,
          w = d * (0.11 + random() * 0.12);
        ctx.lineTo(x + side * w, y - h + d);
        ctx.lineTo(x + side * w * 0.35, y - h + d * 0.92);
      }
      ctx.lineTo(x, y);
      ctx.lineTo(x, y - h);
    }
    ctx.fill();
  }
  function ridge(points, color, roughness, trees) {
    const heights = [];
    let segment = 1;
    for (let x = 0; x <= 600; x++) {
      if (points[segment][0] < x) segment++;
      const [x0, y0] = points[segment - 1],
        [x1, y1] = points[segment];
      const noise = sin(x * 0.08) * 2 + sin(x * 0.21) + sin(x * 0.45) * 0.5 + random() * 1.8;
      heights.push(y0 + ((y1 - y0) * (x - x0)) / (x1 - x0) + noise * roughness);
    }
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.moveTo(0, 190);
    heights.forEach((y, x) => ctx.lineTo(x, y));
    ctx.lineTo(600, 190);
    ctx.fill();
    if (trees) {
      for (let x = 3; x < 600; x += 1 + random() * 3) {
        const h = trees * (0.12 + random() ** 3) * (0.55 + 0.35 * cos(x * 0.07) + 0.25 * sin(x * 0.13));
        pine(x, heights[x | 0] + 3, h + 3);
      }
    }
    ctx.fillStyle = '#faf8ec';
    for (let x = 2; x < 600; x += 1.6) {
      const y = heights[x | 0],
        length = 5 + 24 * random();
      ctx.globalAlpha = 0.1 + 0.16 * (1 + sin(x * 0.075));
      for (let j = 0; j < length; j++) if (random() > 0.29) ctx.fillRect(x - j * 0.65, y + j + 0.5, 0.8, 0.8);
    }
    ctx.globalAlpha = 1;
  }
  ridge(
    [
      [0, 188],
      [100, 162],
      [180, 126],
      [216, 131],
      [296, 92],
      [320, 97],
      [382, 72],
      [430, 91],
      [510, 51],
      [600, 92],
    ],
    '#a6d9df',
    1.3,
    0,
  );
  ridge(
    [
      [0, 188],
      [130, 171],
      [221, 148],
      [292, 120],
      [350, 138],
      [430, 104],
      [500, 111],
      [600, 62],
    ],
    '#6dc5b6',
    1,
    6,
  );
  ridge(
    [
      [0, 190],
      [120, 166],
      [211, 129],
      [245, 135],
      [340, 159],
      [425, 177],
      [600, 116],
    ],
    '#21a594',
    0.62,
    11,
  );
  ridge(
    [
      [0, 200],
      [240, 190],
      [340, 159],
      [440, 122],
      [504, 116],
      [600, 82],
    ],
    '#057c76',
    0.65,
    25,
  );
  ridge(
    [
      [0, 196],
      [70, 186],
      [190, 163],
      [250, 166],
      [342, 185],
      [450, 165],
      [535, 136],
      [600, 130],
    ],
    '#004c51',
    0.38,
    21,
  );
  ctx.fillStyle = '#004c51';
  for (const [x, y, h] of [
    [485, 171, 50],
    [510, 168, 81],
    [527, 158, 55],
    [558, 168, 114],
    [580, 160, 87],
    [171, 175, 37],
    [184, 175, 47],
    [203, 180, 31],
  ])
    pine(x, y, h);
  ctx.strokeStyle = '#064a56';
  ctx.lineWidth = 1.45;
  for (const [x, y, w] of [
    [231, 66, 10],
    [263, 46, 7],
    [283, 60, 6],
  ]) {
    ctx.beginPath();
    ctx.moveTo(x - w, y - 3);
    ctx.quadraticCurveTo(x - 4, y - 3, x, y + 2);
    ctx.quadraticCurveTo(x + 3, y - 4, x + w, y - 5);
    ctx.stroke();
  }
  ctx.globalCompositeOperation = 'source-atop';
  for (let i = 0; i < 51000; i++) {
    ctx.fillStyle = random() < 0.55 ? '#fbfaef' : '#153c34';
    ctx.globalAlpha = random() * 0.22;
    ctx.fillRect(random() * 600, random() * 190, 1.2, 1.2);
  }
}
document.querySelectorAll('.landscape').forEach(drawLandscape);
