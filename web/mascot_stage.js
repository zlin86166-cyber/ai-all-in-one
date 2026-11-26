/**
 * Mascot Stage Interactive Controller for Web
 * Features pixel-snapped Codex (Black Cat) and Gemini (White Cat)
 * - Animated idle, walking, and fighting frames.
 * - Wanders right above the composer input box when doing tasks.
 * - Engages in a playful animated cat-fight when Codex and Gemini work together.
 */

(function () {
  const container = document.getElementById("mascot-stage-container");
  if (!container) return;

  const canvas = document.getElementById("mascot-stage-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");

  // Load animation images
  const frames = {};
  const catNames = ["codex", "gemini"];
  const actions = ["idle", "walk", "fight"];

  function getFrameSrc(name) {
    if (window.__CAT_ANIM_FRAMES__ && window.__CAT_ANIM_FRAMES__[name]) {
      return window.__CAT_ANIM_FRAMES__[name];
    }
    return `/assets/animations/${name}.png`;
  }

  catNames.forEach((cat) => {
    actions.forEach((act) => {
      for (let i = 0; i < 4; i++) {
        const keyR = `${cat}_${act}_right_${i}`;
        const keyL = `${cat}_${act}_left_${i}`;
        const imgR = new Image();
        imgR.src = getFrameSrc(`${cat}-${act}-${i}`);
        frames[keyR] = imgR;

        if (act === "idle") {
          frames[keyL] = imgR;
        } else {
          const imgL = new Image();
          imgL.src = getFrameSrc(`${cat}-${act}-flip-${i}`);
          frames[keyL] = imgL;
        }
      }
    });
  });

  const sparks = [];
  for (let i = 0; i < 4; i++) {
    const img = new Image();
    img.src = getFrameSrc(`fight-hit-${i}`);
    sparks.push(img);
  }

  let width = (canvas.width = container.clientWidth || 600);
  let height = (canvas.height = 48);

  window.addEventListener("resize", () => {
    width = canvas.width = container.clientWidth || 600;
  });

  const state = {
    codex: { x: 80, y: 24, vx: 1.4, action: "idle", dir: 1, timer: 0 },
    gemini: { x: 260, y: 24, vx: -1.2, action: "idle", dir: -1, timer: 0 },
  };

  let tick = 0;
  let fightFxActive = false;
  let fightFxPos = [170, 24];

  function step() {
    tick++;
    ctx.clearRect(0, 0, width, height);

    // Determine current AI state from global app state
    const appState = window.state || {};
    const selected = (appState.selectedProviders || []).filter((p) => ["codex", "gemini"].includes(p));
    const activeTasks = (appState.tasks || []).filter((t) => ["running", "queued", "active"].includes(t.status));
    const isBusy = activeTasks.length > 0 || Boolean(appState.isBusy);

    const isDualFight = isBusy && selected.includes("codex") && selected.includes("gemini");
    const activeCats = selected.length ? selected : ["codex", "gemini"];

    const minX = 35;
    const maxX = Math.max(width - 50, 160);

    const c = state.codex;
    const g = state.gemini;

    if (isDualFight) {
      const dist = g.x - c.x;
      if (dist > 65) {
        c.action = "walk";
        c.dir = 1;
        c.x += 3.6;
        g.action = "walk";
        g.dir = -1;
        g.x -= 3.6;
        fightFxActive = false;
      } else if (dist < 32) {
        c.x -= 2;
        g.x += 2;
      } else {
        c.action = "fight";
        c.dir = 1;
        g.action = "fight";
        g.dir = -1;
        fightFxActive = true;
        fightFxPos = [(c.x + g.x) / 2, 20 + Math.sin(tick * 0.7) * 4];

        if (tick % 36 === 0) {
          c.x -= 24;
          g.x += 24;
        }
      }
    } else if (isBusy) {
      fightFxActive = false;
      activeCats.forEach((id) => {
        const st = state[id];
        st.action = "walk";
        st.x += st.vx * 1.8;
        if (st.x > maxX) {
          st.x = maxX;
          st.vx = -Math.abs(st.vx);
          st.dir = -1;
        } else if (st.x < minX) {
          st.x = minX;
          st.vx = Math.abs(st.vx);
          st.dir = 1;
        }
      });
    } else {
      fightFxActive = false;
      ["codex", "gemini"].forEach((id) => {
        const st = state[id];
        st.timer--;
        if (st.timer <= 0) {
          st.timer = 30 + Math.floor(Math.random() * 40);
          if (Math.random() < 0.6) {
            st.action = "idle";
          } else {
            st.action = "walk";
            if (Math.random() < 0.5) {
              st.vx = -st.vx;
              st.dir = st.vx < 0 ? -1 : 1;
            }
          }
        }
        if (st.action === "walk") {
          st.x += st.vx * 0.8;
          if (st.x > maxX) {
            st.x = maxX;
            st.vx = -Math.abs(st.vx);
            st.dir = -1;
          } else if (st.x < minX) {
            st.x = minX;
            st.vx = Math.abs(st.vx);
            st.dir = 1;
          }
        }
      });
    }

    // Draw subtle dashed path
    ctx.strokeStyle = "rgba(180, 195, 190, 0.35)";
    ctx.setLineDash([3, 4]);
    ctx.beginPath();
    ctx.moveTo(15, 42);
    ctx.lineTo(width - 15, 42);
    ctx.stroke();
    ctx.setLineDash([]);

    // Draw active cats
    activeCats.forEach((id) => {
      const st = state[id];
      const frameIdx = Math.floor(tick / 2) % 4;
      const facing = st.dir >= 0 ? "right" : "left";
      const key = `${id}_${st.action}_${facing}_${frameIdx}`;
      const img = frames[key];

      // Draw shadow
      ctx.fillStyle = "rgba(160, 175, 170, 0.3)";
      ctx.beginPath();
      ctx.ellipse(st.x, 40, 14, 3, 0, 0, Math.PI * 2);
      ctx.fill();

      // Draw mascot
      if (img && img.complete && img.naturalWidth > 0) {
        const bob = frameIdx % 2 === 1 ? 1 : 0;
        const drawW = 38;
        const drawH = 38;
        if (st.action === "idle" && facing === "left") {
          ctx.save();
          ctx.translate(st.x, st.y + bob);
          ctx.scale(-1, 1);
          ctx.drawImage(img, -drawW / 2, -drawH / 2, drawW, drawH);
          ctx.restore();
        } else {
          ctx.drawImage(img, st.x - drawW / 2, st.y - drawH / 2 + bob, drawW, drawH);
        }
      }

      // Name badge when working
      if (isBusy) {
        ctx.fillStyle = id === "codex" ? "#2D5A4E" : "#395778";
        ctx.font = "bold 9px 'Cascadia Mono', monospace";
        ctx.textAlign = "center";
        ctx.fillText(id.toUpperCase(), st.x, st.y - 18);
      }
    });

    // Draw fight sparks / hit effects
    if (fightFxActive && sparks.length) {
      const fxImg = sparks[Math.floor(tick / 2) % sparks.length];
      if (fxImg && fxImg.complete && fxImg.naturalWidth > 0) {
        ctx.drawImage(fxImg, fightFxPos[0] - 16, fightFxPos[1] - 16, 32, 32);
      }
      const words = ["POW!", "CLASH!", "WHACK!", "MEOW!"];
      const word = words[Math.floor(tick / 4) % words.length];
      ctx.fillStyle = "#E04836";
      ctx.font = "bold 11px Impact, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(word, fightFxPos[0], fightFxPos[1] - 14);
    }

    requestAnimationFrame(step);
  }

  requestAnimationFrame(step);
})();
