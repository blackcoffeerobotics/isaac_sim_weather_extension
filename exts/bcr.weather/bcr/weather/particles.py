"""Particle pool for one emitter, in numpy: spawn, move and kill. No USD, no mass, no collisions.

Each particle is a position, velocity, age and lifetime. Gravity, wind, gusts and noise are applied here, and a
particle dies after its lifetime or below the ground. The pool has a fixed size (max_particles): dead slots are
parked below the ground and drawn at size 0.
"""

import numpy as np

PARK = (0.0, 0.0, -50.0)  # position of dead slots
FACES = {  # box face -> (axis, sign)
    "+x": (0, 1.0), "-x": (0, -1.0),
    "+y": (1, 1.0), "-y": (1, -1.0),
    "+z": (2, 1.0), "-z": (2, -1.0),
}


def parse_faces(text):
    """'+x -x', 'all' or '' -> list of (axis, sign). Unknown words are ignored."""
    words = str(text or "").replace(",", " ").split()
    if "all" in words:
        return list(FACES.values())
    return [FACES[w] for w in words if w in FACES]


class Particles:
    """Fixed pool of max_particles. step() moves, kills and spawns; the arrays always hold the full pool."""

    def __init__(self, cfg, gravity=(0.0, 0.0, -9.81), ground_z=0.0, seed=0):
        self.cfg, self.ground_z = cfg, float(ground_z)
        self.n = int(cfg["max_particles"])
        self.scene_g = np.asarray(gravity, dtype=np.float64)
        self.refresh()
        self.rng = np.random.default_rng(seed)
        self.pos = np.tile(np.asarray(PARK, dtype=np.float64), (self.n, 1))
        self.vel = np.zeros((self.n, 3))
        self.age = np.zeros(self.n)
        self.life = np.zeros(self.n)
        self.alive = np.zeros(self.n, dtype=bool)
        self.carry = 0.0  # fractional spawn left over, so low rates still emit
        self.t = 0.0  # time since start [s], drives the gusts

    def refresh(self):
        """Re-read the settings cached as arrays (gravity, wind, direction). The rest is read from the config on
        every step; max_particles is fixed for the life of the pool."""
        c = self.cfg
        self.g = float(c.get("gravity", 0.0)) * self.scene_g
        self.wind = np.asarray(c.get("wind", (0.0, 0.0, 0.0)), dtype=np.float64)
        d = np.asarray(c.get("direction", (0.0, 0.0, -1.0)), dtype=np.float64)
        n = np.linalg.norm(d)
        self.dir = d / n if n > 1e-9 else np.array([0.0, 0.0, -1.0])

    def _spawn(self, dt):
        c = self.cfg
        want = float(c["rate"]) * dt + self.carry
        k = int(want)
        self.carry = want - k
        free = np.flatnonzero(~self.alive)[:k]  # when the pool is full, the rest are skipped
        if not len(free):
            return
        m = len(free)
        size, centre = np.asarray(c["size"], dtype=np.float64), np.asarray(c["position"], dtype=np.float64)
        if c.get("type", "box") == "cylinder":  # size = diameter, unused, height
            r = 0.5 * size[0] * np.sqrt(self.rng.uniform(0, 1, m))
            a = self.rng.uniform(0, 2 * np.pi, m)
            off = np.stack([r * np.cos(a), r * np.sin(a), self.rng.uniform(-0.5, 0.5, m) * size[2]], axis=1)
        else:
            off = self.rng.uniform(-0.5, 0.5, (m, 3)) * size
        speed = self.rng.uniform(c["min_velocity"], c["max_velocity"], m)[:, None]
        faces = parse_faces(c.get("faces")) if c.get("type", "box") == "box" else []
        if faces:  # born on a random listed face, moving straight out of it; direction is not used
            pick = self.rng.integers(0, len(faces), m)
            axis = np.array([faces[k][0] for k in pick])
            sign = np.array([faces[k][1] for k in pick])
            off[np.arange(m), axis] = 0.5 * sign * size[axis]
            normal = np.zeros((m, 3))
            normal[np.arange(m), axis] = sign
            self.vel[free] = normal * speed
        else:
            self.vel[free] = self.dir * speed
        self.pos[free] = centre + off
        self.age[free] = 0.0
        self.life[free] = float(c["lifetime"]) * self.rng.uniform(0.9, 1.1, m)  # jitter, so batches don't die at once
        self.alive[free] = True

    def step(self, dt):
        a = self.alive
        noise = float(self.cfg.get("noise", 0.0))
        self.vel[a] += self.g * dt
        if noise:
            self.vel[a] += noise * dt * self.rng.standard_normal((int(a.sum()), 3))
        self.t += dt
        self.pos[a] += (self.vel[a] + self.wind_now()) * dt
        self.age[a] += dt
        dead = a & ((self.age > self.life) | (self.pos[:, 2] < self.ground_z))
        self.alive[dead] = False
        self.pos[dead] = PARK
        self._spawn(dt)

    def wind_now(self):
        """Wind plus gusts: up to `gust` m/s extra along the wind, varying over about `gust_period` seconds."""
        g = float(self.cfg.get("gust", 0.0))
        if not g:
            return self.wind
        period = max(float(self.cfg.get("gust_period", 5.0)), 0.1)
        t = self.t
        level = 0.5 + 0.3 * np.sin(2 * np.pi * t / period) + 0.2 * np.sin(2 * np.pi * t / (0.37 * period) + 1.3)
        n = float(np.linalg.norm(self.wind))
        along = self.wind / n if n > 1e-9 else np.array([1.0, 0.0, 0.0])
        return self.wind + g * float(np.clip(level, 0.0, 1.0)) * along

    def scales(self):
        """(n, 3) instance scales [width, width, length], grown by scale_rate and faded; 0 for dead slots."""
        c = self.cfg
        w, h = (float(v) for v in c["particle_size"])
        grow = float(c.get("scale_rate", 0.0)) * self.age
        s = np.stack([w + grow, w + grow, h + grow], axis=1)
        if c.get("fade", False):  # grow in over the first 10 % of life, shrink out over the last 20 %
            fade_in = self.age / (0.1 * self.life + 1e-9)
            fade_out = (self.life - self.age) / (0.2 * self.life + 1e-9)
            s *= np.clip(np.minimum(fade_in, fade_out), 0.0, 1.0)[:, None]
        s[~self.alive] = 0.0
        return s

    @property
    def live(self):
        return int(self.alive.sum())
