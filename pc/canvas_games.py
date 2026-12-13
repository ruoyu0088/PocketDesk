"""
Python-side real-time game & animation engines for KY-42C Desk `remote_canvas`.
All game logic, physics, AI pathfinding, and particle effects run in Python.
Each frame outputs a compact list of vector drawing commands streamed over
HTTP persistent connection (/api/canvas_stream?app=<name>&fps=30) to Android
and Web Studio clients, which purely execute the draw commands on Canvas.

Command opcodes (coordinates relative to widget 0..w, 0..h):
  ["bg", "#hex"]                              - fill widget background
  ["g", x, y, w, h, step, "#hex"]             - cyber grid
  ["r", x, y, w, h, "#hex"]                   - filled rect
  ["rr", x, y, w, h, rad, "#fill", "#stroke"] - rounded rect
  ["c", cx, cy, r, "#hex"]                    - filled circle
  ["l", x1, y1, x2, y2, width, "#hex"]        - line
  ["t", x, y, size, "#hex", "L|C|R", "text"]  - text
"""

from __future__ import annotations

import collections
import json
import math
import os
import random
import re
import threading
import time
import traceback


class _Particle:
    __slots__ = ("x", "y", "vx", "vy", "r", "color", "life")

    def __init__(self, x: float, y: float, vx: float, vy: float, r: float, color: str, life: float):
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy
        self.r = r
        self.color = color
        self.life = life


class PyBreakoutGame:
    """Cyber Neon Breakout — Python physics, particles, power-ups & predictive AI."""

    W = 456.0
    H = 720.0
    HUD_H = 54.0
    ROW_COLORS = ["#FF375F", "#FF9F0A", "#FFD60A", "#30D158", "#00E5FF", "#7DD3FC", "#BF5AF2"]

    def __init__(self):
        self._lock = threading.Lock()
        self.score = 0
        self.best = 0
        self.level = 1
        self.combo = 0
        self.manual_until = 0.0
        self.last_t = time.perf_counter()
        self.particles: list[_Particle] = []
        self.powerups: list[dict] = []
        self.bricks: list[dict] = []
        self.balls: list[dict] = []
        self.paddle_x = self.W / 2.0
        self.paddle_w = 96.0
        self.wide_until = 0.0
        self.ai_bias = 0.0
        self._init_level(1, reset_score=True)

    def _init_level(self, level: int, reset_score: bool = False):
        if reset_score:
            self.score = 0
            self.combo = 0
        self.level = level
        self.paddle_x = self.W / 2.0
        self.paddle_w = 96.0
        self.wide_until = 0.0
        self.powerups.clear()
        self.bricks.clear()

        cols = 8
        rows = 7
        margin_x = 16.0
        gap = 6.0
        bw = (self.W - margin_x * 2 - gap * (cols - 1)) / cols
        bh = 22.0
        top_y = self.HUD_H + 26.0
        for r in range(rows):
            col = self.ROW_COLORS[r % len(self.ROW_COLORS)]
            hp = 2 if (r < 2 and level >= 1) else 1
            for c in range(cols):
                # Slight cyber pattern gap on higher levels
                if level % 2 == 0 and (r + c) % 5 == 0 and r >= 2:
                    continue
                self.bricks.append({
                    "x": margin_x + c * (bw + gap),
                    "y": top_y + r * (bh + gap),
                    "w": bw,
                    "h": bh,
                    "color": col,
                    "hp": hp,
                    "flash": 0.0,
                })
        self.balls = [self._make_ball(self.W / 2.0, self.H - 120.0, random.choice([-1, 1]) * 185.0, -310.0)]

    def _make_ball(self, x: float, y: float, vx: float, vy: float) -> dict:
        return {"x": x, "y": y, "vx": vx, "vy": vy, "r": 7.5, "trail": []}

    def _spawn_particles(self, x: float, y: float, color: str, count: int = 8):
        for _ in range(count):
            ang = random.uniform(0, math.tau)
            spd = random.uniform(60.0, 210.0)
            self.particles.append(_Particle(
                x, y, math.cos(ang) * spd, math.sin(ang) * spd,
                random.uniform(2.2, 4.5), color, random.uniform(0.25, 0.55)
            ))

    def handle_input(self, action: str):
        with self._lock:
            now = time.perf_counter()
            if action == "reset":
                self._init_level(1, reset_score=True)
                self.manual_until = 0.0
                return
            if action == "left":
                self.manual_until = now + 8.0
                self.paddle_x = max(self.paddle_w / 2.0 + 8.0, self.paddle_x - 42.0)
            elif action == "right":
                self.manual_until = now + 8.0
                self.paddle_x = min(self.W - self.paddle_w / 2.0 - 8.0, self.paddle_x + 42.0)
            elif action == "up":
                self.manual_until = now + 8.0
                self.paddle_x = max(self.paddle_w / 2.0 + 8.0, self.paddle_x - 32.0)
            elif action == "down":
                self.manual_until = now + 8.0
                self.paddle_x = min(self.W - self.paddle_w / 2.0 - 8.0, self.paddle_x + 32.0)
            elif action == "ok":
                if now < self.manual_until:
                    self.manual_until = 0.0
                else:
                    # Spawn a bonus ball for fun!
                    if len(self.balls) < 3:
                        self.balls.append(self._make_ball(
                            self.paddle_x, self.H - 92.0,
                            random.uniform(-190.0, 190.0), -320.0
                        ))

    def step_and_render(self) -> list:
        with self._lock:
            now = time.perf_counter()
            dt = min(0.05, max(0.005, now - self.last_t))
            self.last_t = now

            target_pw = 136.0 if now < self.wide_until else 96.0
            self.paddle_w += (target_pw - self.paddle_w) * min(1.0, dt * 8.0)
            paddle_y = self.H - 64.0
            paddle_h = 14.0

            # AI paddle control when user isn't steering manually
            if now >= self.manual_until and self.balls:
                # Track lowest descending ball, or lowest ball overall
                descending = [b for b in self.balls if b["vy"] > 0]
                target_b = max(descending, key=lambda b: b["y"]) if descending else max(self.balls, key=lambda b: b["y"])
                if random.random() < 0.04:
                    self.ai_bias = random.uniform(-22.0, 22.0)
                tx = target_b["x"] + self.ai_bias
                diff = tx - self.paddle_x
                max_step = 430.0 * dt
                if abs(diff) > max_step:
                    self.paddle_x += math.copysign(max_step, diff)
                else:
                    self.paddle_x = tx
            self.paddle_x = max(self.paddle_w / 2.0 + 8.0, min(self.W - self.paddle_w / 2.0 - 8.0, self.paddle_x))

            # Update balls
            speed_scale = 1.0 + min(0.45, (self.level - 1) * 0.08)
            alive_balls = []
            for b in self.balls:
                b["trail"].append((b["x"], b["y"]))
                if len(b["trail"]) > 5:
                    b["trail"].pop(0)
                b["x"] += b["vx"] * dt * speed_scale
                b["y"] += b["vy"] * dt * speed_scale

                # Wall collisions
                if b["x"] - b["r"] < 6.0:
                    b["x"] = 6.0 + b["r"]
                    b["vx"] = abs(b["vx"])
                elif b["x"] + b["r"] > self.W - 6.0:
                    b["x"] = self.W - 6.0 - b["r"]
                    b["vx"] = -abs(b["vx"])
                if b["y"] - b["r"] < self.HUD_H + 4.0:
                    b["y"] = self.HUD_H + 4.0 + b["r"]
                    b["vy"] = abs(b["vy"])

                # Paddle collision
                px1 = self.paddle_x - self.paddle_w / 2.0
                px2 = self.paddle_x + self.paddle_w / 2.0
                if (
                    b["vy"] > 0
                    and paddle_y - b["r"] <= b["y"] <= paddle_y + paddle_h
                    and px1 - b["r"] <= b["x"] <= px2 + b["r"]
                ):
                    offset = (b["x"] - self.paddle_x) / (self.paddle_w / 2.0)
                    offset = max(-1.0, min(1.0, offset))
                    spd = max(320.0, math.hypot(b["vx"], b["vy"]))
                    ang = offset * 1.05
                    b["vx"] = spd * math.sin(ang)
                    b["vy"] = -abs(spd * math.cos(ang))
                    b["y"] = paddle_y - b["r"] - 1.0
                    self.combo = 0
                    self._spawn_particles(b["x"], paddle_y, "#00E5FF", 5)

                # Brick collisions
                hit_brick = None
                for br in self.bricks:
                    if (
                        br["x"] - b["r"] <= b["x"] <= br["x"] + br["w"] + b["r"]
                        and br["y"] - b["r"] <= b["y"] <= br["y"] + br["h"] + b["r"]
                    ):
                        hit_brick = br
                        break
                if hit_brick is not None:
                    cx = hit_brick["x"] + hit_brick["w"] / 2.0
                    cy = hit_brick["y"] + hit_brick["h"] / 2.0
                    dx = (b["x"] - cx) / max(1.0, hit_brick["w"] / 2.0)
                    dy = (b["y"] - cy) / max(1.0, hit_brick["h"] / 2.0)
                    if abs(dx) > abs(dy):
                        b["vx"] = -b["vx"]
                    else:
                        b["vy"] = -b["vy"]
                    hit_brick["hp"] -= 1
                    hit_brick["flash"] = 0.12
                    self.combo += 1
                    self.score += 10 * min(8, self.combo)
                    if self.score > self.best:
                        self.best = self.score
                    self._spawn_particles(cx, cy, hit_brick["color"], 9 if hit_brick["hp"] <= 0 else 4)
                    if hit_brick["hp"] <= 0:
                        self.bricks.remove(hit_brick)
                        if random.random() < 0.16 and len(self.powerups) < 3:
                            kind = random.choice(["W", "M"])
                            self.powerups.append({
                                "x": cx, "y": cy, "vy": 135.0,
                                "kind": kind,
                                "color": "#30D158" if kind == "W" else "#BF5AF2",
                            })

                if b["y"] - b["r"] <= self.H:
                    alive_balls.append(b)
            self.balls = alive_balls

            if not self.balls:
                # Lost ball: gentle respawn
                self.combo = 0
                self.score = max(0, self.score - 50)
                self.balls = [self._make_ball(self.paddle_x, paddle_y - 24.0, random.choice([-175.0, 175.0]), -310.0)]

            if not self.bricks:
                self._init_level(self.level + 1, reset_score=False)

            # Update powerups
            kept_pu = []
            px1 = self.paddle_x - self.paddle_w / 2.0
            px2 = self.paddle_x + self.paddle_w / 2.0
            for pu in self.powerups:
                pu["y"] += pu["vy"] * dt
                if paddle_y - 14 <= pu["y"] <= paddle_y + paddle_h + 10 and px1 - 12 <= pu["x"] <= px2 + 12:
                    if pu["kind"] == "W":
                        self.wide_until = now + 9.0
                    elif pu["kind"] == "M" and len(self.balls) < 3:
                        src = self.balls[0]
                        self.balls.append(self._make_ball(src["x"], src["y"], -src["vx"] * 0.9, -abs(src["vy"])))
                    self._spawn_particles(pu["x"], paddle_y, pu["color"], 10)
                elif pu["y"] < self.H + 20:
                    kept_pu.append(pu)
            self.powerups = kept_pu

            # Update particles
            kept_pt = []
            for pt in self.particles:
                pt.x += pt.vx * dt
                pt.y += pt.vy * dt
                pt.life -= dt
                if pt.life > 0:
                    kept_pt.append(pt)
            self.particles = kept_pt[-48:]

            # Build ultra-compact vector draw command buffer
            cmds = [
                ["bg", "#060A13"],
                ["g", 0, int(self.HUD_H), int(self.W), int(self.H - self.HUD_H), 28, "#0E1728"],
                ["r", 0, 0, int(self.W), int(self.HUD_H), "#0B1222"],
                ["l", 0, int(self.HUD_H), int(self.W), int(self.HUD_H), 2, "#1F3557"],
                ["t", 14, 24, 15, "#00E5FF", "L", f"SCORE {self.score}"],
                ["t", 14, 44, 12, "#8B9BB8", "L", f"BEST {self.best}  LV {self.level}"],
                ["t", int(self.W - 14), 24, 14, "#FFD60A" if self.combo >= 3 else "#30D158", "R",
                 f"COMBO x{self.combo}" if self.combo >= 2 else ("MANUAL" if now < self.manual_until else "PY AI")],
                ["t", int(self.W - 14), 44, 11, "#6C83A8", "R", "PYTHON STREAM 30FPS"],
            ]

            for br in self.bricks:
                if br["flash"] > 0:
                    br["flash"] = max(0.0, br["flash"] - dt)
                fill = "#FFFFFF" if br["flash"] > 0 else br["color"]
                stroke = "#F4F7FF" if br["hp"] > 1 else ""
                cmds.append(["rr", round(br["x"], 1), round(br["y"], 1), round(br["w"], 1), round(br["h"], 1), 5, fill, stroke])

            for pu in self.powerups:
                cmds.append(["rr", round(pu["x"] - 14, 1), round(pu["y"] - 9, 1), 28, 18, 8, pu["color"], "#FFFFFF"])
                cmds.append(["t", round(pu["x"], 1), round(pu["y"] + 5, 1), 12, "#060910", "C", pu["kind"]])

            # Paddle
            p_col = "#30D158" if now < self.wide_until else "#00E5FF"
            cmds.append(["rr", round(px1, 1), round(paddle_y, 1), round(self.paddle_w, 1), int(paddle_h), 7, p_col, "#F4F7FF"])

            # Ball trails & balls
            for b in self.balls:
                tr = b["trail"]
                for idx, (tx, ty) in enumerate(tr):
                    rad = max(2.0, b["r"] * (idx + 1) / (len(tr) + 2))
                    cmds.append(["c", round(tx, 1), round(ty, 1), round(rad, 1), "#1D5E7A"])
                cmds.append(["c", round(b["x"], 1), round(b["y"], 1), round(b["r"], 1), "#F4F7FF"])
                cmds.append(["c", round(b["x"], 1), round(b["y"], 1), round(b["r"] * 0.55, 1), "#00E5FF"])

            # Particles
            for pt in self.particles:
                cmds.append(["c", round(pt.x, 1), round(pt.y, 1), round(max(1.5, pt.r * pt.life * 2.0), 1), pt.color])

            # Bottom hint
            cmds.append(["t", int(self.W / 2), int(self.H - 14), 12, "#5E7396", "C", "F1/F2 移动挡板 · OK 加球/切换AI · F3 重置"])
            return cmds


class PySnakeGame:
    """Cyber Quantum Snake — Python BFS pathfinding AI, pulsing energy orbs & particles."""

    W = 456.0
    H = 720.0
    HUD_H = 54.0
    COLS = 21
    ROWS = 30
    CELL = 20.0
    OX = 18.0
    OY = 68.0
    DIRS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}

    def __init__(self):
        self._lock = threading.Lock()
        self.best = 0
        self.manual_until = 0.0
        self.pending_dir: str | None = None
        self.last_t = time.perf_counter()
        self.step_accum = 0.0
        self.particles: list[_Particle] = []
        self._reset()

    def _reset(self):
        cx, cy = self.COLS // 2, self.ROWS // 2
        self.snake: list[tuple[int, int]] = [(cx, cy), (cx - 1, cy), (cx - 2, cy), (cx - 3, cy), (cx - 4, cy)]
        self.dir = (1, 0)
        self.score = 0
        self.bonus: tuple[int, int] | None = None
        self.bonus_until = 0.0
        self.food = self._spawn_cell()
        self.flash_until = 0.0

    def _spawn_cell(self) -> tuple[int, int]:
        occupied = set(self.snake)
        if self.bonus:
            occupied.add(self.bonus)
        free = [(x, y) for x in range(self.COLS) for y in range(self.ROWS) if (x, y) not in occupied]
        return random.choice(free) if free else (0, 0)

    def _spawn_particles(self, gx: int, gy: int, color: str, count: int = 10):
        px = self.OX + gx * self.CELL + self.CELL / 2.0
        py = self.OY + gy * self.CELL + self.CELL / 2.0
        for _ in range(count):
            ang = random.uniform(0, math.tau)
            spd = random.uniform(55.0, 190.0)
            self.particles.append(_Particle(
                px, py, math.cos(ang) * spd, math.sin(ang) * spd,
                random.uniform(2.5, 4.8), color, random.uniform(0.25, 0.55)
            ))

    def handle_input(self, action: str):
        with self._lock:
            now = time.perf_counter()
            if action == "reset":
                self._reset()
                self.manual_until = 0.0
                return
            if action == "ok":
                if now < self.manual_until:
                    self.manual_until = 0.0
                else:
                    self._reset()
                return
            if action in self.DIRS:
                self.manual_until = now + 8.0
                self.pending_dir = action

    def _choose_ai_dir(self) -> tuple[int, int]:
        head = self.snake[0]
        target = self.bonus if self.bonus is not None else self.food
        body = set(self.snake[:-1])

        # 1. BFS shortest path to target
        q = collections.deque([(head, None)])
        visited = {head}
        while q:
            (cx, cy), first_move = q.popleft()
            if (cx, cy) == target and first_move is not None:
                return first_move
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = cx + dx, cy + dy
                if 0 <= nx < self.COLS and 0 <= ny < self.ROWS and (nx, ny) not in body and (nx, ny) not in visited:
                    visited.add((nx, ny))
                    q.append(((nx, ny), first_move if first_move is not None else (dx, dy)))

        # 2. Fallback: pick safe neighbor with largest reachable open area (flood-fill)
        best_dir = self.dir
        best_area = -1
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = head[0] + dx, head[1] + dy
            if not (0 <= nx < self.COLS and 0 <= ny < self.ROWS) or (nx, ny) in body:
                continue
            seen = {(nx, ny)}
            fq = collections.deque([(nx, ny)])
            while fq and len(seen) < 90:
                fx, fy = fq.popleft()
                for sdx, sdy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    sx, sy = fx + sdx, fy + sdy
                    if 0 <= sx < self.COLS and 0 <= sy < self.ROWS and (sx, sy) not in body and (sx, sy) not in seen:
                        seen.add((sx, sy))
                        fq.append((sx, sy))
            if len(seen) > best_area:
                best_area = len(seen)
                best_dir = (dx, dy)
        return best_dir

    def _tick_logic(self, now: float):
        if now < self.manual_until and self.pending_dir:
            nd = self.DIRS[self.pending_dir]
            if (nd[0] + self.dir[0], nd[1] + self.dir[1]) != (0, 0):
                self.dir = nd
            self.pending_dir = None
        elif now >= self.manual_until:
            self.dir = self._choose_ai_dir()

        hx, hy = self.snake[0]
        nx, ny = hx + self.dir[0], hy + self.dir[1]
        body_check = set(self.snake[:-1])
        if not (0 <= nx < self.COLS and 0 <= ny < self.ROWS) or (nx, ny) in body_check:
            self._spawn_particles(hx, hy, "#FF453A", 16)
            self._reset()
            return

        self.snake.insert(0, (nx, ny))
        if (nx, ny) == self.food:
            self.score += 10
            if self.score > self.best:
                self.best = self.score
            self._spawn_particles(nx, ny, "#30D158", 12)
            self.food = self._spawn_cell()
            if self.bonus is None and random.random() < 0.25:
                self.bonus = self._spawn_cell()
                self.bonus_until = now + 7.5
        elif self.bonus is not None and (nx, ny) == self.bonus:
            self.score += 50
            if self.score > self.best:
                self.best = self.score
            self._spawn_particles(nx, ny, "#FFD60A", 16)
            self.bonus = None
        else:
            self.snake.pop()

        if self.bonus is not None and now >= self.bonus_until:
            self.bonus = None

    def step_and_render(self) -> list:
        with self._lock:
            now = time.perf_counter()
            dt = min(0.05, max(0.005, now - self.last_t))
            self.last_t = now

            # Smooth speed scaling with length
            step_interval = max(0.055, 0.095 - len(self.snake) * 0.0005)
            self.step_accum += dt
            while self.step_accum >= step_interval:
                self.step_accum -= step_interval
                self._tick_logic(now)

            # Update particles
            kept = []
            for pt in self.particles:
                pt.x += pt.vx * dt
                pt.y += pt.vy * dt
                pt.life -= dt
                if pt.life > 0:
                    kept.append(pt)
            self.particles = kept[-44:]

            fw = int(self.COLS * self.CELL)
            fh = int(self.ROWS * self.CELL)
            cmds = [
                ["bg", "#060A13"],
                ["r", 0, 0, int(self.W), int(self.HUD_H), "#0B1222"],
                ["l", 0, int(self.HUD_H), int(self.W), int(self.HUD_H), 2, "#1F3557"],
                ["t", 14, 24, 15, "#30D158", "L", f"SCORE {self.score}  LEN {len(self.snake)}"],
                ["t", 14, 44, 12, "#8B9BB8", "L", f"BEST {self.best}"],
                ["t", int(self.W - 14), 24, 14, "#00E5FF" if now >= self.manual_until else "#FFD60A", "R",
                 "MANUAL" if now < self.manual_until else "PY BFS AI"],
                ["t", int(self.W - 14), 44, 11, "#6C83A8", "R", "PYTHON STREAM 30FPS"],
                ["rr", int(self.OX - 3), int(self.OY - 3), fw + 6, fh + 6, 10, "#080E1A", "#21365A"],
                ["g", int(self.OX), int(self.OY), fw, fh, int(self.CELL), "#0E182B"],
            ]

            # Pulsing energy food
            pulse = 1.0 + 0.18 * math.sin(now * 7.0)
            fx = self.OX + self.food[0] * self.CELL + self.CELL / 2.0
            fy = self.OY + self.food[1] * self.CELL + self.CELL / 2.0
            cmds.append(["c", round(fx, 1), round(fy, 1), round(9.5 * pulse, 1), "#124229"])
            cmds.append(["c", round(fx, 1), round(fy, 1), round(6.5 * pulse, 1), "#30D158"])

            # Bonus golden orb
            if self.bonus is not None:
                bx = self.OX + self.bonus[0] * self.CELL + self.CELL / 2.0
                by = self.OY + self.bonus[1] * self.CELL + self.CELL / 2.0
                bp = 1.0 + 0.22 * math.sin(now * 11.0)
                cmds.append(["c", round(bx, 1), round(by, 1), round(10.5 * bp, 1), "#4A3A09"])
                cmds.append(["c", round(bx, 1), round(by, 1), round(7.0 * bp, 1), "#FFD60A"])

            # Snake segments (gradient cyan -> green -> purple)
            palette = ["#00E5FF", "#16DCBE", "#2AD47D", "#5EBCFA", "#987CF8", "#BF5AF2"]
            n_seg = len(self.snake)
            for idx in range(n_seg - 1, -1, -1):
                sx, sy = self.snake[idx]
                px = self.OX + sx * self.CELL + 1.5
                py = self.OY + sy * self.CELL + 1.5
                sz = self.CELL - 3.0
                if idx == 0:
                    cmds.append(["rr", round(px - 0.5, 1), round(py - 0.5, 1), round(sz + 1.0, 1), round(sz + 1.0, 1), 6, "#00E5FF", "#F4F7FF"])
                    # Directional eyes
                    ex1, ey1 = px + sz * 0.3, py + sz * 0.3
                    ex2, ey2 = px + sz * 0.7, py + sz * 0.3
                    if self.dir == (1, 0):
                        ex1, ey1, ex2, ey2 = px + sz * 0.72, py + sz * 0.28, px + sz * 0.72, py + sz * 0.72
                    elif self.dir == (-1, 0):
                        ex1, ey1, ex2, ey2 = px + sz * 0.28, py + sz * 0.28, px + sz * 0.28, py + sz * 0.72
                    elif self.dir == (0, 1):
                        ex1, ey1, ex2, ey2 = px + sz * 0.28, py + sz * 0.72, px + sz * 0.72, py + sz * 0.72
                    cmds.append(["c", round(ex1, 1), round(ey1, 1), 2.1, "#060910"])
                    cmds.append(["c", round(ex2, 1), round(ey2, 1), 2.1, "#060910"])
                else:
                    cidx = min(len(palette) - 1, int(idx * len(palette) / max(1, n_seg)))
                    cmds.append(["rr", round(px, 1), round(py, 1), round(sz, 1), round(sz, 1), 5, palette[cidx], ""])

            # Particles
            for pt in self.particles:
                cmds.append(["c", round(pt.x, 1), round(pt.y, 1), round(max(1.5, pt.r * pt.life * 2.0), 1), pt.color])

            cmds.append(["t", int(self.W / 2), int(self.H - 14), 12, "#5E7396", "C", "UP/DN/F1/F2 控制方向 · OK 切换AI/重开"])
            return cmds


class _FuncCanvasAdapter:
    """Adapter if an AI script defines top-level step_and_render() instead of a class."""

    def __init__(self, render_fn, input_fn=None):
        self._render_fn = render_fn
        self._input_fn = input_fn

    def step_and_render(self) -> list:
        return self._render_fn()

    def handle_input(self, action: str):
        if callable(self._input_fn):
            self._input_fn(action)


class CanvasGameHub:
    """Registry of built-in + dynamically hot-loaded Python remote_canvas apps."""

    def __init__(self, plugins_dir: str | None = None):
        self._lock = threading.RLock()
        self._builtins = {"py_breakout", "py_snake"}
        self._apps: dict[str, object] = {
            "py_breakout": PyBreakoutGame(),
            "py_snake": PySnakeGame(),
        }
        self._plugins_dir = plugins_dir or os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "canvas_apps"
        )
        os.makedirs(self._plugins_dir, exist_ok=True)
        self.load_all_plugins()

    @staticmethod
    def sanitize_app_name(name: str) -> str:
        s = re.sub(r"[^a-zA-Z0-9_]+", "_", str(name or "").strip().lower()).strip("_")
        if s and s[0].isdigit():
            s = "app_" + s
        return s[:40]

    def load_all_plugins(self):
        if not os.path.isdir(self._plugins_dir):
            return
        for fn in sorted(os.listdir(self._plugins_dir)):
            if not fn.lower().endswith(".py") or fn.startswith("_"):
                continue
            app_name = self.sanitize_app_name(os.path.splitext(fn)[0])
            if not app_name or app_name in self._builtins:
                continue
            fp = os.path.join(self._plugins_dir, fn)
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    code = f.read()
                ok, msg, _ = self.load_plugin_code(app_name, code, save_to_disk=False)
                if ok:
                    print(f"[CANVAS] Loaded plugin: {app_name} ({fn})", flush=True)
                else:
                    print(f"[CANVAS] Skip invalid plugin {fn}: {msg}", flush=True)
            except Exception as e:
                print(f"[CANVAS] Error reading {fn}: {e}", flush=True)

    def load_plugin_code(self, app_name: str, code: str, save_to_disk: bool = True) -> tuple[bool, str, int]:
        clean = self.sanitize_app_name(app_name)
        if not clean:
            return False, "应用 ID 无效（仅支持字母、数字、下划线）", 0
        if clean in self._builtins:
            return False, f"{clean} 为内置应用名，请换一个自定义名称", 0
        if not code or not code.strip():
            return False, "Python 代码为空", 0

        ns: dict = {"__name__": f"canvas_app_{clean}"}
        try:
            compiled = compile(code, f"<canvas_app:{clean}>", "exec")
            exec(compiled, ns, ns)
        except Exception as e:
            tb = traceback.format_exc().splitlines()[-3:]
            return False, f"语法/加载错误: {e}\n" + "\n".join(tb), 0

        # Instantiate CanvasApp or first class with step_and_render, or wrap top-level function
        instance = None
        if "CanvasApp" in ns and isinstance(ns["CanvasApp"], type):
            cls = ns["CanvasApp"]
            try:
                instance = cls()
            except Exception as e:
                return False, f"CanvasApp() 初始化失败: {e}", 0
        else:
            for obj in ns.values():
                if isinstance(obj, type) and hasattr(obj, "step_and_render"):
                    try:
                        instance = obj()
                        break
                    except Exception as e:
                        return False, f"{obj.__name__}() 初始化失败: {e}", 0
        if instance is None and callable(ns.get("step_and_render")):
            instance = _FuncCanvasAdapter(ns["step_and_render"], ns.get("handle_input"))
        if instance is None or not callable(getattr(instance, "step_and_render", None)):
            return False, "未找到 CanvasApp 类或 step_and_render() 函数", 0

        # Smoke-test 1 frame & verify JSON serializability
        try:
            sample = instance.step_and_render()
            if not isinstance(sample, list):
                return False, f"step_and_render() 必须返回 list，当前返回 {type(sample).__name__}", 0
            json.dumps(sample, ensure_ascii=False, separators=(",", ":"))
        except Exception as e:
            tb = traceback.format_exc().splitlines()[-3:]
            return False, f"首帧渲染试运行失败: {e}\n" + "\n".join(tb), 0

        if save_to_disk:
            os.makedirs(self._plugins_dir, exist_ok=True)
            fp = os.path.join(self._plugins_dir, f"{clean}.py")
            with open(fp, "w", encoding="utf-8") as f:
                f.write(code)

        with self._lock:
            self._apps[clean] = instance
        return True, "ok", len(sample)

    def get_plugin_source(self, app_name: str) -> str | None:
        clean = self.sanitize_app_name(app_name)
        fp = os.path.join(self._plugins_dir, f"{clean}.py")
        if os.path.isfile(fp):
            with open(fp, "r", encoding="utf-8") as f:
                return f.read()
        return None

    def delete_plugin(self, app_name: str) -> tuple[bool, str]:
        clean = self.sanitize_app_name(app_name)
        if clean in self._builtins:
            return False, "内置演示不可删除"
        with self._lock:
            self._apps.pop(clean, None)
        fp = os.path.join(self._plugins_dir, f"{clean}.py")
        if os.path.isfile(fp):
            try:
                os.remove(fp)
            except Exception as e:
                return False, str(e)
        return True, "已删除"

    def list_apps(self) -> list[str]:
        with self._lock:
            return list(self._apps.keys())

    def list_apps_detail(self) -> list[dict]:
        with self._lock:
            out = []
            for k in self._apps.keys():
                is_bi = k in self._builtins
                out.append({
                    "app": k,
                    "builtin": is_bi,
                    "file": "" if is_bi else f"canvas_apps/{k}.py",
                })
            return out

    def get_frame(self, app: str) -> list:
        with self._lock:
            eng = self._apps.get(app)
        if eng is None:
            return [
                ["bg", "#060A13"],
                ["t", 228, 340, 20, "#FF453A", "C", f"UNKNOWN APP: {app}"],
                ["t", 228, 372, 14, "#8B9BB8", "C", "Available: " + ", ".join(self.list_apps())],
            ]
        try:
            cmds = eng.step_and_render()
            return cmds if isinstance(cmds, list) else []
        except Exception as e:
            return [
                ["bg", "#14080C"],
                ["t", 228, 320, 18, "#FF453A", "C", f"RUNTIME ERROR ({app})"],
                ["t", 228, 355, 13, "#F4F7FF", "C", str(e)[:46]],
            ]

    def handle_input(self, app: str, action: str) -> bool:
        with self._lock:
            eng = self._apps.get(app)
        if eng is None:
            return False
        fn = getattr(eng, "handle_input", None)
        if callable(fn):
            try:
                fn(action)
            except Exception:
                pass
        return True
