from __future__ import annotations

import math
import random
import sys
import tkinter as tk
from pathlib import Path
from typing import Any, Callable


class MascotStage(tk.Canvas):
    """
    Interactive pixel mascot animation strip that sits right above the prompt box.
    Features:
    - Pixel-snapped animated frames for Codex (Black Cat) and Gemini (White Cat).
    - Wanders around above the input box during single or dual AI tasks.
    - When dual AIs work simultaneously (Codex + Gemini), the two cats engage in playful
      cat-fight animations (lunging, swatting, paw clashing, recoil, animated hit spark stars, and particles).
    - Interactive: Reacts to mouse clicks (jumping & hearts), mouse hover, and user typing.
    - Dynamic particle system: Stars, hearts, dust puffs, sleeping Zzz bubbles, and clash sparks.
    """

    def __init__(self, master: tk.Misc, bg_color: str = "#F7F8FA", **kwargs: Any) -> None:
        kwargs.setdefault("height", 50)
        kwargs.setdefault("bg", bg_color)
        kwargs.setdefault("highlightthickness", 0)
        kwargs.setdefault("borderwidth", 0)
        super().__init__(master, **kwargs)

        self._running = True
        self._active_providers: list[str] = []
        self._is_busy = False
        self._is_typing = False
        self._typing_cooldown = 0

        # Load animation frames
        self._frames: dict[str, list[tk.PhotoImage]] = {}
        self._load_frames()

        # State tracking for codex and gemini cats
        self._cat_states = {
            "codex": {
                "x": 90.0,
                "y": 25.0,
                "base_y": 25.0,
                "vx": 1.4,
                "vy": 0.0,
                "state": "idle",
                "frame": 0,
                "dir": 1,
                "timer": 0,
                "bubble": None,
                "bubble_timer": 0,
            },
            "gemini": {
                "x": 260.0,
                "y": 25.0,
                "base_y": 25.0,
                "vx": -1.2,
                "vy": 0.0,
                "state": "idle",
                "frame": 0,
                "dir": -1,
                "timer": 0,
                "bubble": None,
                "bubble_timer": 0,
            },
        }

        self._particles: list[dict[str, Any]] = []
        self._fight_effect_frame = 0
        self._fight_effect_active = False
        self._fight_effect_pos = (160, 25)

        self._mouse_x: float | None = None
        self._mouse_y: float | None = None
        self._tick_count = 0
        self._width = 600

        self.bind("<Configure>", self._on_resize)
        self.bind("<Button-1>", self._on_click)
        self.bind("<Motion>", self._on_mouse_move)
        self.bind("<Leave>", lambda _e: self._clear_mouse())

        # Start animation loop (approx 20 fps for fluid dynamics + pixel art rhythm)
        self._anim_timer_id: str | None = None
        self._schedule_next_frame()

    def _load_frames(self) -> None:
        bundle_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
        anim_dir = bundle_root / "assets" / "cli-mascots" / "animations"
        if not anim_dir.exists():
            anim_dir = Path("assets/cli-mascots/animations").resolve()

        cat_names = ["codex", "gemini"]
        actions = ["idle", "walk", "fight"]

        for cat in cat_names:
            for act in actions:
                frames_normal: list[tk.PhotoImage] = []
                frames_flip: list[tk.PhotoImage] = []
                for idx in range(4):
                    fn = anim_dir / f"{cat}-{act}-{idx}.png"
                    fn_flip = anim_dir / f"{cat}-{act}-flip-{idx}.png"
                    try:
                        im = tk.PhotoImage(master=self, file=str(fn)).subsample(4, 4)
                        frames_normal.append(im)
                    except Exception:
                        pass
                    try:
                        im_f = tk.PhotoImage(master=self, file=str(fn_flip)).subsample(4, 4)
                        frames_flip.append(im_f)
                    except Exception:
                        pass
                self._frames[f"{cat}_{act}_right"] = frames_normal
                self._frames[f"{cat}_{act}_left"] = frames_flip if frames_flip else frames_normal

        # Hit spark effects
        self._frames["hit_spark"] = []
        for idx in range(4):
            fn = anim_dir / f"fight-hit-{idx}.png"
            try:
                im = tk.PhotoImage(master=self, file=str(fn))
                self._frames["hit_spark"].append(im)
            except Exception:
                pass

    def _on_resize(self, event: tk.Event) -> None:
        self._width = max(event.width, 240)

    def _on_mouse_move(self, event: tk.Event) -> None:
        self._mouse_x = float(event.x)
        self._mouse_y = float(event.y)

    def _clear_mouse(self) -> None:
        self._mouse_x = None
        self._mouse_y = None

    def _on_click(self, event: tk.Event) -> None:
        """User clicked on the stage: trigger playful cat jump and hearts!"""
        cx, cy = float(event.x), float(event.y)
        # Spawn floating heart particles
        for _ in range(3):
            self._add_particle(
                cx + random.uniform(-8, 8),
                cy + random.uniform(-4, 4),
                vx=random.uniform(-0.8, 0.8),
                vy=random.uniform(-1.8, -0.6),
                life=24,
                text=random.choice(["❤️", "💖", "✨", "🐾"]),
                color="#E11D48",
                size=random.choice([10, 12]),
            )

        # Make the nearest cat jump with joy
        best_cat = None
        min_dist = 9999.0
        for cat_id, st in self._cat_states.items():
            d = abs(st["x"] - cx)
            if d < min_dist:
                min_dist = d
                best_cat = cat_id

        if best_cat and min_dist < 120:
            st = self._cat_states[best_cat]
            st["vy"] = -4.5  # jump upward
            st["state"] = "walk"
            phrases = ["喵！", "呼嚕嚕~", "嗨！", "準備好囉！", "(^•ω•^)"]
            st["bubble"] = random.choice(phrases)
            st["bubble_timer"] = 35

    def notify_typing(self, is_typing: bool = True) -> None:
        """Called when user types in the prompt box."""
        self._is_typing = is_typing
        self._typing_cooldown = 40  # stays active for ~2 seconds
        # Wake up any cat and perk up attention
        for cat_id, st in self._cat_states.items():
            if st["bubble"] is None and random.random() < 0.4:
                st["bubble"] = "收到！" if cat_id == "codex" else "聆聽中..."
                st["bubble_timer"] = 30

    def set_activity(self, is_busy: bool, active_providers: list[str]) -> None:
        """Called by desktop when tasks are running or prompt is sent."""
        self._is_busy = is_busy
        self._active_providers = [str(p).lower() for p in active_providers if str(p).lower() in {"codex", "gemini"}]
        if is_busy:
            for cat_id in (self._active_providers or ["codex", "gemini"]):
                if cat_id in self._cat_states:
                    st = self._cat_states[cat_id]
                    st["bubble"] = "努力運算中..." if cat_id == "codex" else "深入分析中..."
                    st["bubble_timer"] = 45

    def _add_particle(self, x: float, y: float, vx: float, vy: float, life: int, text: str, color: str = "#888888", size: int = 9) -> None:
        self._particles.append({
            "x": x, "y": y, "vx": vx, "vy": vy,
            "life": life, "max_life": life,
            "text": text, "color": color, "size": size,
        })

    def _schedule_next_frame(self) -> None:
        if not self._running:
            return
        self._step_animation()
        self._anim_timer_id = self.after(50, self._schedule_next_frame)

    def destroy(self) -> None:
        self._running = False
        if self._anim_timer_id is not None:
            try:
                self.after_cancel(self._anim_timer_id)
            except Exception:
                pass
        super().destroy()

    def _step_animation(self) -> None:
        self._tick_count += 1
        self.delete("all")

        # Typing cooldown
        if self._typing_cooldown > 0:
            self._typing_cooldown -= 1
            if self._typing_cooldown <= 0:
                self._is_typing = False

        active_cats = self._active_providers
        if not active_cats:
            active_cats = ["codex", "gemini"]

        is_dual_fight = self._is_busy and ("codex" in active_cats and "gemini" in active_cats)

        max_x = max(self._width - 45, 140)
        min_x = 35

        codex_st = self._cat_states["codex"]
        gemini_st = self._cat_states["gemini"]

        # Dual AI fight simulation!
        if is_dual_fight:
            dist = gemini_st["x"] - codex_st["x"]
            if dist > 60:
                codex_st["state"] = "walk"
                codex_st["dir"] = 1
                codex_st["x"] += 4.2
                gemini_st["state"] = "walk"
                gemini_st["dir"] = -1
                gemini_st["x"] -= 4.2
                self._fight_effect_active = False
                # Dust puff particles behind running cats
                if self._tick_count % 3 == 0:
                    self._add_particle(codex_st["x"] - 14, 40, -1.0, -0.4, 12, "💨", "#9CA3AF", 8)
                    self._add_particle(gemini_st["x"] + 14, 40, 1.0, -0.4, 12, "💨", "#9CA3AF", 8)
            elif dist < 30:
                codex_st["x"] -= 2.5
                gemini_st["x"] += 2.5
            else:
                # Swatting / paw clashing fight
                codex_st["state"] = "fight"
                codex_st["dir"] = 1
                gemini_st["state"] = "fight"
                gemini_st["dir"] = -1
                self._fight_effect_active = True
                mid_x = (codex_st["x"] + gemini_st["x"]) / 2.0
                self._fight_effect_pos = (
                    int(mid_x),
                    int(20 + math.sin(self._tick_count * 0.8) * 4),
                )
                self._fight_effect_frame = (self._fight_effect_frame + 1) % max(len(self._frames.get("hit_spark", [])), 1)

                # Clashing sparks particles
                if self._tick_count % 4 == 0:
                    self._add_particle(
                        mid_x + random.uniform(-10, 10),
                        20 + random.uniform(-6, 6),
                        random.uniform(-1.2, 1.2),
                        random.uniform(-1.5, -0.2),
                        14,
                        random.choice(["💥", "⚡", "✨", "⭐"]),
                        "#F59E0B",
                        10,
                    )

                if self._tick_count % 32 == 0:
                    codex_st["x"] -= 24
                    gemini_st["x"] += 24
                    codex_st["vy"] = -3.0
                    gemini_st["vy"] = -3.0

        elif self._is_busy:
            # Active working / wandering
            self._fight_effect_active = False
            for cat_id in active_cats:
                st = self._cat_states[cat_id]
                st["state"] = "walk"
                st["x"] += st["vx"] * 2.0
                if st["x"] > max_x:
                    st["x"] = max_x
                    st["vx"] = -abs(st["vx"])
                    st["dir"] = -1
                    self._add_particle(st["x"], 38, -0.6, -0.4, 12, "💨", "#CBD5E1", 8)
                elif st["x"] < min_x:
                    st["x"] = min_x
                    st["vx"] = abs(st["vx"])
                    st["dir"] = 1
                    self._add_particle(st["x"], 38, 0.6, -0.4, 12, "💨", "#CBD5E1", 8)

                # Working brain sparks
                if self._tick_count % 16 == 0:
                    self._add_particle(st["x"], st["y"] - 14, random.uniform(-0.4, 0.4), -0.8, 18, "💡", "#EAB308", 9)

        elif self._is_typing:
            # Alert / attentive while user types
            self._fight_effect_active = False
            for cat_id in ["codex", "gemini"]:
                st = self._cat_states[cat_id]
                st["state"] = "walk" if abs(st["vy"]) > 0 else "idle"
                # Move towards the center where user is typing
                target_x = (self._width * 0.38) if cat_id == "codex" else (self._width * 0.62)
                dx = target_x - st["x"]
                if abs(dx) > 10:
                    st["x"] += (1.2 if dx > 0 else -1.2)
                    st["dir"] = 1 if dx > 0 else -1
                else:
                    st["dir"] = 1 if cat_id == "codex" else -1

                if self._tick_count % 25 == 0 and random.random() < 0.4:
                    self._add_particle(st["x"], st["y"] - 16, 0.0, -0.6, 16, "🐾", "#94A3B8", 8)

        else:
            # Gentle idle wandering & lounging
            self._fight_effect_active = False
            for cat_id in ["codex", "gemini"]:
                st = self._cat_states[cat_id]
                st["timer"] -= 1
                if st["timer"] <= 0:
                    st["timer"] = random.randint(30, 80)
                    r = random.random()
                    if r < 0.5:
                        st["state"] = "idle"
                    else:
                        st["state"] = "walk"
                        if random.random() < 0.5:
                            st["vx"] = -st["vx"]
                            st["dir"] = -1 if st["vx"] < 0 else 1

                # If idle for a long time, snooze
                if st["state"] == "idle" and self._tick_count % 40 == 0 and random.random() < 0.4:
                    self._add_particle(st["x"] + 10, st["y"] - 8, 0.3, -0.7, 24, "z", "#94A3B8", 9)

                # Look towards mouse cursor if nearby
                if self._mouse_x is not None and st["state"] == "idle":
                    mdx = self._mouse_x - st["x"]
                    if abs(mdx) > 15:
                        st["dir"] = 1 if mdx > 0 else -1

                if st["state"] == "walk":
                    st["x"] += st["vx"] * 0.9
                    if st["x"] > max_x:
                        st["x"] = max_x
                        st["vx"] = -abs(st["vx"])
                        st["dir"] = -1
                    elif st["x"] < min_x:
                        st["x"] = min_x
                        st["vx"] = abs(st["vx"])
                        st["dir"] = 1

        # Apply gravity / jump physics for both cats
        for st in self._cat_states.values():
            if st["y"] < st["base_y"] or st["vy"] < 0:
                st["y"] += st["vy"]
                st["vy"] += 0.55  # gravity
                if st["y"] >= st["base_y"]:
                    st["y"] = st["base_y"]
                    st["vy"] = 0.0
                    # landing dust
                    self._add_particle(st["x"], 40, 0, -0.3, 10, "💨", "#CBD5E1", 7)

        # Draw stage floor / shadow guideline
        self.create_line(15, 43, self._width - 15, 43, fill="#E2E8F0", width=1, dash=(3, 3))

        # Update and draw particles
        alive_particles = []
        for p in self._particles:
            p["x"] += p["vx"]
            p["y"] += p["vy"]
            p["life"] -= 1
            if p["life"] > 0:
                self.create_text(
                    p["x"], p["y"],
                    text=p["text"],
                    fill=p["color"],
                    font=("Segoe UI Emoji", p["size"]),
                )
                alive_particles.append(p)
        self._particles = alive_particles

        # Render Cats
        for cat_id in active_cats:
            st = self._cat_states[cat_id]
            st["frame"] = (self._tick_count // 2) % 4
            facing = "right" if st["dir"] >= 0 else "left"
            key = f"{cat_id}_{st['state']}_{facing}"
            frames = self._frames.get(key) or self._frames.get(f"{cat_id}_idle_right", [])
            if frames:
                img = frames[st["frame"] % len(frames)]
                # Subtle walk bobbing
                bob_y = st["y"] + (1 if (st["state"] == "walk" and st["frame"] % 2 == 1) else 0)

                # Ground Shadow (scales with jump height)
                shadow_scale = max(0.4, 1.0 - (st["base_y"] - st["y"]) / 30.0)
                sw = 14 * shadow_scale
                self.create_oval(
                    st["x"] - sw, 40, st["x"] + sw, 44,
                    fill="#E2E8F0", outline=""
                )

                # Cat sprite
                self.create_image(st["x"], bob_y, image=img, anchor=tk.CENTER)

                # Name badge or active status
                badge_text = "CODEX" if cat_id == "codex" else "GEMINI"
                if self._is_busy:
                    badge_color = "#059669" if cat_id == "codex" else "#2563EB"
                    self.create_text(
                        st["x"], bob_y - 21,
                        text=f"● {badge_text}",
                        fill=badge_color,
                        font=("Segoe UI", 7, "bold"),
                    )

                # Speech / Thought Bubble
                if st.get("bubble") and st.get("bubble_timer", 0) > 0:
                    st["bubble_timer"] -= 1
                    b_text = st["bubble"]
                    bx, by = st["x"], bob_y - 25
                    # Bubble rectangle
                    tw = len(b_text) * 9 + 12
                    self.create_rectangle(
                        bx - tw / 2, by - 12, bx + tw / 2, by + 4,
                        fill="#FFFFFF", outline="#CBD5E1", width=1,
                    )
                    # Bubble tail
                    self.create_polygon(
                        bx - 3, by + 4, bx + 3, by + 4, bx, by + 8,
                        fill="#FFFFFF", outline="#CBD5E1",
                    )
                    self.create_text(
                        bx, by - 4,
                        text=b_text,
                        fill="#1E293B",
                        font=("Microsoft JhengHei UI", 8, "bold"),
                    )

        # Draw fight hit stars / sparks when cats clash
        if self._fight_effect_active and self._frames.get("hit_spark"):
            sparks = self._frames["hit_spark"]
            fx_img = sparks[self._fight_effect_frame % len(sparks)]
            fx_x, fx_y = self._fight_effect_pos
            self.create_image(fx_x, fx_y, image=fx_img, anchor=tk.CENTER)

            fight_words = ["POW!", "CLASH!", "WHACK!", "MEOW!", "BAM!"]
            word = fight_words[(self._tick_count // 3) % len(fight_words)]
            self.create_text(
                fx_x, fx_y - 15,
                text=word,
                fill="#DC2626",
                font=("Impact", 10, "bold"),
            )
