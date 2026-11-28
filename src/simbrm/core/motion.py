"""Motion planning: head speed along each segment, and time.

Model (basic version): each segment is travelled with a **trapezoidal** speed profile:
1. start at the start speed ``v0`` (``start_speed`` of the profile);
2. constant acceleration ``a`` up to the cruise speed ``v``;
3. cruise at ``v``;
4. deceleration ``a`` down to ``v0`` at the end of the segment.
If the segment is too short to reach ``v``, the profile becomes **triangular**: the head
accelerates up to a peak speed, then decelerates at once.

Assumed, and a known limit: the head slows down to ``v0`` at **each** segment end. The real
Ruida controller most likely chains the segments of a curve without stopping. On a straight
line the gap is small, but on a curve made of small segments the computed time is too long:
measured on the samples, 30 mm circle ×1.01 at 20 mm/s, ×1.76 at 60 mm/s, ×8.8 at
300 mm/s; "BRM" text ×1.05 at 20 mm/s, ×3.8 at 300 mm/s. A junction speed between segments
(depending on the angle) will fix this later.

- Cruise speed of a cut: that of the layer; of a move with the laser off: the idle speed of
  the profile. In both cases, limited by the maximum speed of each axis along the segment
  direction.
- Acceleration: ``cut_acceleration`` laser on, ``travel_acceleration`` laser off; also
  limited by the maximum acceleration of each axis along the segment direction, if the
  profile gives it, like the speed.
- Manual moves (arrow keys): at the speed set with the Speed key [M p.32-33], limited by the
  axes.
"""

from bisect import bisect_right
from dataclasses import dataclass, field
from math import sqrt

from simbrm.core.job import Job, Segment
from simbrm.core.profile import MachineProfile
from simbrm.texts import tr

# "Layer" number of the moves added by the machine (approach, Frame outline).
NO_LAYER = -1


class MotionError(ValueError):
    """Motion that cannot be planned (for example, zero layer speed)."""


@dataclass(frozen=True)
class SegmentMotion:
    """Motion of a segment: speeds and durations of the three phases (in s, mm/s, mm/s²)."""

    segment: Segment
    start_speed: float
    peak_speed: float
    acceleration: float
    accel_time: float
    cruise_time: float
    layer: int = NO_LAYER

    @property
    def duration(self) -> float:
        """Total duration: acceleration, cruise, deceleration (symmetric)."""
        return 2 * self.accel_time + self.cruise_time

    def distance_at(self, t: float) -> float:
        """Distance travelled (mm) after ``t`` seconds from the start of the segment."""
        t = min(max(t, 0.0), self.duration)
        v0, vp, a = self.start_speed, self.peak_speed, self.acceleration
        ta, tc = self.accel_time, self.cruise_time
        d_acc = v0 * ta + 0.5 * a * ta * ta
        if t <= ta:
            return v0 * t + 0.5 * a * t * t
        if t <= ta + tc:
            return d_acc + vp * (t - ta)
        td = t - ta - tc
        return d_acc + vp * tc + vp * td - 0.5 * a * td * td

    def speed_at(self, t: float) -> float:
        """Speed (mm/s) at time ``t`` from the start of the segment."""
        t = min(max(t, 0.0), self.duration)
        if t <= self.accel_time:
            return self.start_speed + self.acceleration * t
        if t <= self.accel_time + self.cruise_time:
            return self.peak_speed
        return self.peak_speed - self.acceleration * (t - self.accel_time - self.cruise_time)


@dataclass(frozen=True)
class MotionState:
    """Head state at a given time: position (mm), laser, speed (mm/s), segment, layer."""

    x: float
    y: float
    laser_on: bool
    speed: float
    index: int
    layer: int


def axis_limited_speed(segment: Segment, requested: float, max_x: float, max_y: float) -> float:
    """Speed along the segment, limited so that no axis exceeds its maximum speed.

    For a direction (ux, uy) of length 1, the X axis moves at v × |ux|: v × |ux| ≤ max_x is
    required, and the same for Y.
    """
    length = segment.length
    if length == 0:
        return requested
    ux = abs(segment.x1 - segment.x0) / length
    uy = abs(segment.y1 - segment.y0) / length
    limit = requested
    if ux > 0:
        limit = min(limit, max_x / ux)
    if uy > 0:
        limit = min(limit, max_y / uy)
    return limit


def axis_limited_acceleration(
    segment: Segment, requested: float, max_x: float | None, max_y: float | None
) -> float:
    """Acceleration along the segment, limited so that no axis exceeds its maximum
    acceleration (None: no limit for this axis). Same computation as for the speed."""
    return axis_limited_speed(
        segment,
        requested,
        max_x if max_x is not None else float("inf"),
        max_y if max_y is not None else float("inf"),
    )


def plan_segment(
    segment: Segment,
    cruise_speed: float,
    start_speed: float,
    acceleration: float,
    layer: int = NO_LAYER,
) -> SegmentMotion:
    """Trapezoidal (or triangular) profile of a segment."""
    if cruise_speed <= 0:
        raise MotionError(
            tr("vitesse de croisière invalide : {speed:g} mm/s", speed=cruise_speed)
        )
    if acceleration <= 0:
        raise MotionError(
            tr("accélération invalide : {acceleration:g} mm/s²", acceleration=acceleration)
        )
    if start_speed < 0:
        raise MotionError(tr("vitesse de départ invalide : {speed:g} mm/s", speed=start_speed))
    d = segment.length
    v0 = min(start_speed, cruise_speed)
    v = cruise_speed
    if d == 0:
        return SegmentMotion(segment, v0, v0, acceleration, 0.0, 0.0, layer)
    if v <= v0:
        # Requested slower than the start speed: constant speed.
        return SegmentMotion(segment, v, v, acceleration, 0.0, d / v, layer)
    accel_distance = (v * v - v0 * v0) / (2 * acceleration)
    if 2 * accel_distance <= d:
        accel_time = (v - v0) / acceleration
        cruise_time = (d - 2 * accel_distance) / v
        return SegmentMotion(segment, v0, v, acceleration, accel_time, cruise_time, layer)
    # Triangular: the peak speed vp satisfies 2 × (vp² − v0²) / (2a) = d.
    peak = sqrt(v0 * v0 + acceleration * d)
    # (vp − v0) / a = (vp² − v0²) / (a (vp + v0)) = d / (vp + v0): same value, without
    # subtracting two nearly equal numbers (more accurate for tiny segments).
    accel_time = d / (peak + v0)
    return SegmentMotion(segment, v0, peak, acceleration, accel_time, 0.0, layer)


@dataclass
class MotionPlan:
    """Motions of all segments, in execution order."""

    motions: list[SegmentMotion] = field(default_factory=list)
    # Start time of each segment (s), computed once for a fast lookup.
    starts: list[float] = field(default_factory=list)

    def add(self, motion: SegmentMotion) -> None:
        """Append a motion after the previous ones."""
        self.starts.append(self.total_time)
        self.motions.append(motion)

    @property
    def total_time(self) -> float:
        """Estimated total time (s)."""
        if not self.motions:
            return 0.0
        return self.starts[-1] + self.motions[-1].duration

    def remaining(self, t: float) -> float:
        """Remaining time (s) at time ``t``."""
        return max(0.0, self.total_time - t)

    def progress(self, t: float) -> float:
        """Progress in time, from 0 to 1."""
        total = self.total_time
        return 1.0 if total == 0 else min(1.0, max(0.0, t / total))

    def state_at(self, t: float) -> MotionState:
        """Head state at time ``t`` (s).

        Before the start: start of the first segment; after the end: end of the last one;
        the laser is off outside these bounds. Raises ``MotionError`` if the plan is empty.
        """
        if not self.motions:
            raise MotionError(tr("aucun mouvement à suivre"))
        index = max(0, bisect_right(self.starts, t) - 1)
        motion = self.motions[index]
        local = t - self.starts[index]
        seg = motion.segment
        inside = 0.0 <= local <= motion.duration and 0.0 <= t <= self.total_time
        if seg.length == 0:
            x, y = seg.x1, seg.y1
        else:
            ratio = min(1.0, motion.distance_at(local) / seg.length)
            x = seg.x0 + (seg.x1 - seg.x0) * ratio
            y = seg.y0 + (seg.y1 - seg.y0) * ratio
        speed = motion.speed_at(local) if inside else 0.0
        return MotionState(x, y, seg.laser_on and inside, speed, index, motion.layer)


def plan_travel(
    points: list[tuple[float, float]],
    profile: MachineProfile,
    plan: MotionPlan | None = None,
    speed: float | None = None,
) -> MotionPlan:
    """Laser-off moves that link points (approach, Frame outline, arrow keys).

    Speed: ``speed`` if given (arrow keys: speed of the Speed key), otherwise the idle speed
    of the profile. Assumed for the Frame outline: the real machine may have its own framing
    speed (to be recorded on the BRM).
    """
    wanted = speed if speed is not None else profile.idle_speed
    plan = plan if plan is not None else MotionPlan()
    for (x0, y0), (x1, y1) in zip(points, points[1:], strict=False):
        if (x0, y0) == (x1, y1):
            continue
        segment = Segment(x0, y0, x1, y1, False)
        limited = axis_limited_speed(segment, wanted, profile.max_speed_x, profile.max_speed_y)
        accel = axis_limited_acceleration(
            segment, profile.travel_acceleration,
            profile.axis_acceleration_x, profile.axis_acceleration_y,
        )  # fmt: skip
        plan.add(plan_segment(segment, limited, profile.start_speed, accel))
    return plan


def plan_job(
    job: Job, profile: MachineProfile, start: tuple[float, float] | None = None
) -> MotionPlan:
    """Plan all the segments of the job, in real execution order.

    If ``start`` (head position) is given, a laser-off move to the first point of the job is
    planned first.
    """
    plan = MotionPlan()
    segments = job.segments()
    if start is not None and segments:
        plan_travel([start, (segments[0].x0, segments[0].y0)], profile, plan)
    layers = {layer.index: layer for layer in job.layers}
    for stroke in job.strokes:
        layer = layers.get(stroke.layer)
        for segment in stroke.segments:
            if segment.laser_on:
                speed_wanted = layer.speed if layer is not None else 0.0
                if speed_wanted <= 0:
                    raise MotionError(
                        tr(
                            "calque {layer} : vitesse {speed:g} mm/s, impossible de calculer le "
                            "temps de coupe",
                            layer=stroke.layer, speed=speed_wanted,
                        )
                    )  # fmt: skip
                accel = profile.cut_acceleration
            else:
                speed_wanted, accel = profile.idle_speed, profile.travel_acceleration
            speed = axis_limited_speed(
                segment, speed_wanted, profile.max_speed_x, profile.max_speed_y
            )
            accel = axis_limited_acceleration(
                segment, accel, profile.axis_acceleration_x, profile.axis_acceleration_y
            )
            plan.add(plan_segment(segment, speed, profile.start_speed, accel, stroke.layer))
    return plan
