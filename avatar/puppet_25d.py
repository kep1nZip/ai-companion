"""Pure-Python 2.5D puppet physics, expression choreography, touch impulses, and emote particles."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import random
from typing import Dict, List


@dataclass(frozen=True)
class ExpressionChoreography:
    """Target posture and idle rhythm parameters for an expression."""

    offset_x: float = 0.0
    offset_y: float = 0.0
    rotation_deg: float = 0.0
    scale_x: float = 1.0
    scale_y: float = 1.0
    breath_speed: float = 1.9
    breath_amp: float = 0.012
    sway_amp_deg: float = 0.8


CHOREOGRAPHY_MAP: Dict[str, ExpressionChoreography] = {
    "neutral": ExpressionChoreography(
        offset_x=0.0, offset_y=0.0, rotation_deg=0.0,
        scale_x=1.00, scale_y=1.00, breath_speed=1.9, breath_amp=0.012, sway_amp_deg=0.8,
    ),
    "angry": ExpressionChoreography(
        offset_x=-7.0, offset_y=-2.0, rotation_deg=-3.8,
        scale_x=1.02, scale_y=0.99, breath_speed=3.8, breath_amp=0.020, sway_amp_deg=0.5,
    ),
    "happy": ExpressionChoreography(
        offset_x=0.0, offset_y=-3.0, rotation_deg=2.0,
        scale_x=1.00, scale_y=1.01, breath_speed=2.4, breath_amp=0.015, sway_amp_deg=2.1,
    ),
    "excited": ExpressionChoreography(
        offset_x=0.0, offset_y=-5.0, rotation_deg=0.0,
        scale_x=1.01, scale_y=1.02, breath_speed=3.4, breath_amp=0.022, sway_amp_deg=2.8,
    ),
    "embarrassed": ExpressionChoreography(
        offset_x=4.0, offset_y=7.0, rotation_deg=-2.8,
        scale_x=0.98, scale_y=0.98, breath_speed=2.8, breath_amp=0.014, sway_amp_deg=1.4,
    ),
    "thinking": ExpressionChoreography(
        offset_x=5.0, offset_y=0.0, rotation_deg=5.2,
        scale_x=1.00, scale_y=1.00, breath_speed=1.5, breath_amp=0.010, sway_amp_deg=0.9,
    ),
    "sad": ExpressionChoreography(
        offset_x=-2.0, offset_y=10.0, rotation_deg=-2.2,
        scale_x=0.99, scale_y=0.97, breath_speed=1.2, breath_amp=0.016, sway_amp_deg=0.6,
    ),
    "sleepy": ExpressionChoreography(
        offset_x=2.0, offset_y=9.0, rotation_deg=4.2,
        scale_x=1.00, scale_y=0.98, breath_speed=0.95, breath_amp=0.018, sway_amp_deg=1.8,
    ),
    "worried": ExpressionChoreography(
        offset_x=-3.0, offset_y=5.0, rotation_deg=-2.6,
        scale_x=0.99, scale_y=0.99, breath_speed=2.9, breath_amp=0.015, sway_amp_deg=1.1,
    ),
    "naughty": ExpressionChoreography(
        offset_x=3.0, offset_y=-2.0, rotation_deg=4.0,
        scale_x=1.01, scale_y=1.00, breath_speed=2.3, breath_amp=0.015, sway_amp_deg=2.5,
    ),
}


@dataclass
class EmoteParticle:
    """Lightweight particle state rendered in head-anchored coordinates."""

    kind: str  # "steam" | "sparkle" | "heart" | "zzz"
    x: float
    y: float
    vx: float = 0.0
    vy: float = 0.0
    size: float = 8.0
    life: float = 0.0
    max_life: float = 0.85

    @property
    def progress(self) -> float:
        if self.max_life <= 0:
            return 1.0
        return min(1.0, max(0.0, self.life / self.max_life))


@dataclass
class PuppetPoseSnapshot:
    """Computed per-frame transform and VFX data ready for rendering."""

    expression: str
    elapsed: float
    translate_x: float
    translate_y: float
    rotation_deg: float
    scale_x: float
    scale_y: float
    shear_x: float
    anger_pulse: float
    mouth_level: float
    particles: List[EmoteParticle] = field(default_factory=list)


class Puppet25DEngine:
    """60 FPS damped-spring 2.5D rig controller for 2D character sprites."""

    def __init__(self, initial_expression: str = "neutral") -> None:
        self._expression: str = "neutral"
        self._elapsed: float = 0.0
        self._mouth_level: float = 0.0

        self._x: float = 0.0
        self._vx: float = 0.0
        self._y: float = 0.0
        self._vy: float = 0.0
        self._rot: float = 0.0
        self._vrot: float = 0.0
        self._sx: float = 1.0
        self._vsx: float = 0.0
        self._sy: float = 1.0
        self._vsy: float = 0.0

        self._shake_timer: float = 0.0
        self._shake_duration: float = 0.42
        self._shake_amp: float = 0.0
        self._shake_freq: float = 42.0
        self._pat_sway_timer: float = 0.0
        self._hop_queue: int = 0
        self._hop_cooldown: float = 0.0
        self._huff_cooldown: float = 2.2
        self._ambient_spawn_timer: float = 0.3

        self._target_mx: float = 0.0
        self._target_my: float = 0.0
        self._smooth_mx: float = 0.0
        self._smooth_my: float = 0.0

        self._particles: List[EmoteParticle] = []
        self.set_expression(initial_expression, trigger_impulse=False)

    @property
    def expression(self) -> str:
        return self._expression

    def set_mouth_level(self, level: float) -> None:
        self._mouth_level = max(0.0, min(1.0, float(level)))

    def set_pointer_normalized(self, nx: float, ny: float) -> None:
        self._target_mx = max(-1.0, min(1.0, float(nx)))
        self._target_my = max(-1.0, min(1.0, float(ny)))

    def set_expression(self, expression: str, trigger_impulse: bool = True) -> None:
        normalized = (expression or "neutral").strip().lower()
        if normalized not in CHOREOGRAPHY_MAP:
            normalized = "neutral"

        changed = normalized != self._expression
        self._expression = normalized

        if not trigger_impulse or not changed:
            return

        self._particles.clear()

        if normalized == "angry":
            self._vy = -210.0
            self._vsx = 0.55
            self._vsy = -0.40
            self._trigger_shake(duration=0.44, amplitude=7.5)
            self._huff_cooldown = 1.9
            self._spawn_steam_burst(count=2)
        elif normalized == "excited":
            self._vy = -285.0
            self._hop_queue = 1
            self._hop_cooldown = 0.22
            self._spawn_sparkle()
        elif normalized == "happy":
            self._vy = -165.0
            self._vsx = -0.20
            self._vsy = 0.26
        elif normalized == "embarrassed":
            self._vy = 115.0
            self._trigger_shake(duration=0.35, amplitude=4.0)
        elif normalized == "thinking":
            self._vrot = 26.0
        elif normalized == "sad":
            self._vy = 90.0
        elif normalized == "sleepy":
            self._vy = 70.0
            self._vrot = 14.0
            self._spawn_zzz()
        elif normalized == "worried":
            self._vy = 60.0
            self._trigger_shake(duration=0.28, amplitude=3.0)
        elif normalized == "naughty":
            self._vy = -125.0
            self._vrot = 24.0
            self._spawn_heart()
        else:
            self._vy = -65.0

    def trigger_talk_bounce(self) -> None:
        if abs(self._vy) < 45.0:
            self._vy -= 38.0

    # ---------- V4.15 Interactive Touch Impulses ----------

    def trigger_headpat(self) -> None:
        """Cushioned pat squash + warm rhythmic head-sway + burst of hearts & sparkles."""
        self._vy = 95.0
        self._vsx = 0.28
        self._vsy = -0.24
        self._pat_sway_timer = 1.55
        for _ in range(4):
            self._spawn_heart(spread_x=(-54.0, 64.0))
        for _ in range(2):
            self._spawn_sparkle()

    def trigger_poke(self) -> None:
        """Startled sideways/upward bounce + cute micro-shake + sparkles."""
        self._vy = -175.0
        self._vx = random.choice((-95.0, 95.0))
        self._vsx = -0.22
        self._vsy = 0.26
        self._trigger_shake(duration=0.28, amplitude=5.2)
        for _ in range(2):
            self._spawn_sparkle()

    def trigger_multi_poke(self) -> None:
        """Indignant ngambek huff-jump + intense anger shake + triple steam burst."""
        self._vy = -245.0
        self._vsx = 0.65
        self._vsy = -0.45
        self._trigger_shake(duration=0.52, amplitude=8.8)
        self._huff_cooldown = 1.6
        self._spawn_steam_burst(count=3)

    # ------------------------------------------------------

    def step(self, dt: float) -> PuppetPoseSnapshot:
        dt = max(0.001, min(0.05, float(dt)))
        self._elapsed += dt
        t = self._elapsed
        choreo = CHOREOGRAPHY_MAP[self._expression]

        if self._hop_queue > 0:
            self._hop_cooldown -= dt
            if self._hop_cooldown <= 0.0:
                self._vy = -235.0
                self._hop_queue -= 1

        if self._expression == "angry":
            self._huff_cooldown -= dt
            if self._huff_cooldown <= 0.0:
                self._vy = -95.0
                self._trigger_shake(duration=0.22, amplitude=4.2)
                self._huff_cooldown = 2.4 + random.random() * 1.4
                self._spawn_steam_burst(count=1)
        elif self._expression in ("excited", "happy"):
            self._ambient_spawn_timer -= dt
            if self._ambient_spawn_timer <= 0.0:
                self._spawn_sparkle()
                self._ambient_spawn_timer = 0.30 if self._expression == "excited" else 0.78
        elif self._expression == "naughty":
            self._ambient_spawn_timer -= dt
            if self._ambient_spawn_timer <= 0.0:
                self._spawn_heart()
                self._ambient_spawn_timer = 0.85
        elif self._expression == "sleepy":
            self._ambient_spawn_timer -= dt
            if self._ambient_spawn_timer <= 0.0:
                self._spawn_zzz()
                self._ambient_spawn_timer = 1.15

        k_pos, d_pos = 150.0, 15.0
        self._vx += ((choreo.offset_x - self._x) * k_pos - self._vx * d_pos) * dt
        self._vy += ((choreo.offset_y - self._y) * k_pos - self._vy * d_pos) * dt
        self._vrot += ((choreo.rotation_deg - self._rot) * 120.0 - self._vrot * 13.0) * dt
        self._vsx += ((choreo.scale_x - self._sx) * 160.0 - self._vsx * 14.0) * dt
        self._vsy += ((choreo.scale_y - self._sy) * 160.0 - self._vsy * 14.0) * dt

        self._x += self._vx * dt
        self._y += self._vy * dt
        self._rot += self._vrot * dt
        self._sx += self._vsx * dt
        self._sy += self._vsy * dt

        shake_offset = 0.0
        if self._shake_timer > 0.0:
            self._shake_timer = max(0.0, self._shake_timer - dt)
            decay = self._shake_timer / max(0.01, self._shake_duration)
            shake_offset = math.sin(t * self._shake_freq) * self._shake_amp * decay

        pat_sway_rot = 0.0
        if self._pat_sway_timer > 0.0:
            self._pat_sway_timer = max(0.0, self._pat_sway_timer - dt)
            envelope = min(1.0, self._pat_sway_timer / 0.5)
            pat_sway_rot = math.sin(t * 7.8) * 4.4 * envelope

        breath = math.sin(t * choreo.breath_speed)
        breath_sy = 1.0 + breath * choreo.breath_amp + self._mouth_level * 0.014
        breath_sx = 1.0 - breath * (choreo.breath_amp * 0.45)
        idle_sway_rot = math.sin(t * 1.35) * choreo.sway_amp_deg

        lerp = min(1.0, dt * 6.0)
        self._smooth_mx += (self._target_mx - self._smooth_mx) * lerp
        self._smooth_my += (self._target_my - self._smooth_my) * lerp

        self._update_particles(dt)

        final_x = self._x + shake_offset + self._smooth_mx * 7.5
        final_y = self._y - breath * 3.0 + self._smooth_my * 3.8
        final_rot = self._rot + idle_sway_rot + pat_sway_rot + self._smooth_mx * 2.0
        final_sx = self._sx * breath_sx
        final_sy = self._sy * breath_sy
        shear_x = -self._smooth_mx * 0.022
        anger_pulse = 1.0 + math.sin(t * 9.5) * 0.16

        return PuppetPoseSnapshot(
            expression=self._expression,
            elapsed=t,
            translate_x=final_x,
            translate_y=final_y,
            rotation_deg=final_rot,
            scale_x=final_sx,
            scale_y=final_sy,
            shear_x=shear_x,
            anger_pulse=anger_pulse,
            mouth_level=self._mouth_level,
            particles=list(self._particles),
        )

    def _trigger_shake(self, duration: float, amplitude: float) -> None:
        self._shake_duration = duration
        self._shake_timer = duration
        self._shake_amp = amplitude

    def _spawn_steam_burst(self, count: int = 1) -> None:
        for _ in range(count):
            self._particles.append(
                EmoteParticle(
                    kind="steam",
                    x=52.0 + random.uniform(-12.0, 12.0),
                    y=-6.0 + random.uniform(-8.0, 6.0),
                    vx=random.uniform(-10.0, 16.0),
                    vy=random.uniform(-52.0, -28.0),
                    size=random.uniform(6.5, 11.5),
                    max_life=0.88,
                )
            )

    def _spawn_sparkle(self) -> None:
        angle = random.uniform(0.0, math.tau)
        dist = random.uniform(44.0, 82.0)
        self._particles.append(
            EmoteParticle(
                kind="sparkle",
                x=math.cos(angle) * dist,
                y=math.sin(angle) * dist * 0.72,
                size=random.uniform(7.0, 12.5),
                max_life=0.75,
            )
        )

    def _spawn_heart(self, spread_x: tuple[float, float] = (38.0, 66.0)) -> None:
        self._particles.append(
            EmoteParticle(
                kind="heart",
                x=random.uniform(spread_x[0], spread_x[1]),
                y=random.uniform(-14.0, 16.0),
                vx=random.uniform(-8.0, 10.0),
                vy=random.uniform(-34.0, -18.0),
                size=random.uniform(8.5, 13.0),
                max_life=1.10,
            )
        )

    def _spawn_zzz(self) -> None:
        self._particles.append(
            EmoteParticle(
                kind="zzz",
                x=random.uniform(44.0, 58.0),
                y=random.uniform(4.0, 14.0),
                vx=random.uniform(8.0, 15.0),
                vy=random.uniform(-26.0, -18.0),
                size=random.uniform(11.0, 16.0),
                max_life=1.55,
            )
        )

    def _update_particles(self, dt: float) -> None:
        alive: List[EmoteParticle] = []
        for p in self._particles:
            p.life += dt
            if p.life >= p.max_life:
                continue
            p.x += p.vx * dt
            p.y += p.vy * dt
            alive.append(p)
        self._particles = alive
