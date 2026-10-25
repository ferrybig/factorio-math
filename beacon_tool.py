#!/usr/bin/env python3
"""
Beacon layout calculator: for a given machine footprint, finds how many beacons
cover each machine in a repeating "row of beacons / machines / beacons" layout
(and a "fully surrounded" layout), and the resulting speed multiplier, including
the beacons-per-machine cost (the real diminishing-return trade-off for space).

Beacon mechanics (Factorio 2.0 Quality): a beacon's effect on a machine is
  per_beacon_strength = distribution_effectivity / sqrt(n)
where n = number of beacons affecting that machine. Effects from multiple
beacons simply add, so if n beacons (each holding modules summing to
module_effect_sum) affect one machine:
  total_bonus = n * (distribution_effectivity / sqrt(n)) * module_effect_sum
              = distribution_effectivity * sqrt(n) * module_effect_sum
-- diminishing returns per extra beacon (sqrt, not linear), which is exactly
why "more beacons" stops being worth the space at some point.

A beacon's supply area is a (footprint + 2*supply_area_distance) square
centered on it: beacon footprint 3x3, supply_area_distance 3 -> 9x9, matching
the wiki's "9x9 square" text directly.

Usage: python3 beacon_tool.py
"""

BEACON_SIZE = 3           # beacon collision box -> 3x3 tile footprint
SUPPLY_DISTANCE = 3        # tiles beyond the beacon's own footprint
BEACON_RANGE = BEACON_SIZE + 2 * SUPPLY_DISTANCE   # 9x9, matches the wiki

DIST_EFFECTIVITY_LEGENDARY = 2.5
MODULE_EFFECT_SUM_PER_BEACON = 2 * 1.25  # 2 legendary speed-module-3, +125% each


def beacon_covers_machine(beacon_x, beacon_y, machine_x, machine_y, machine_size):
    """True if the beacon's BEACON_RANGE x BEACON_RANGE supply square (centered on
    the beacon's own footprint) overlaps the machine's machine_size x machine_size
    footprint at (machine_x, machine_y). All coordinates are the top-left tile."""
    half = BEACON_RANGE / 2.0
    beacon_center_x = beacon_x + BEACON_SIZE / 2.0
    beacon_center_y = beacon_y + BEACON_SIZE / 2.0
    b_lo_x, b_hi_x = beacon_center_x - half, beacon_center_x + half
    b_lo_y, b_hi_y = beacon_center_y - half, beacon_center_y + half
    m_lo_x, m_hi_x = machine_x, machine_x + machine_size
    m_lo_y, m_hi_y = machine_y, machine_y + machine_size
    overlap_x = b_lo_x < m_hi_x and m_lo_x < b_hi_x
    overlap_y = b_lo_y < m_hi_y and m_lo_y < b_hi_y
    return overlap_x and overlap_y


def row_layout(machine_size, machine_gap, beacon_gap, row_spacing, n_machines=9, n_beacons=60):
    """One row of machines, flanked above and below by one row of beacons.
    machine_gap: tiles between adjacent machines in the row.
    beacon_gap: tiles between adjacent beacons in a beacon row.
    row_spacing: tiles between the machine row and each beacon row (belt/pipe access).
    Returns (beacons_affecting_center_machine, machines_per_period, beacons_per_period,
    beacons_per_machine) for the repeating unit, measured on a middle machine to avoid
    edge effects."""
    period = machine_size + machine_gap
    machine_positions = [(k * period, 0) for k in range(-n_machines, n_machines + 1)]
    beacon_period = BEACON_SIZE + beacon_gap
    beacon_y_top = -(row_spacing + BEACON_SIZE)
    beacon_y_bot = machine_size + row_spacing
    beacon_positions = []
    for k in range(-n_beacons, n_beacons + 1):
        beacon_positions.append((k * beacon_period, beacon_y_top))
        beacon_positions.append((k * beacon_period, beacon_y_bot))

    mx, my = machine_positions[len(machine_positions) // 2]  # a middle machine, no edge effects
    n_covering = sum(1 for bx, by in beacon_positions if beacon_covers_machine(bx, by, mx, my, machine_size))
    beacons_per_machine = len(beacon_positions) / len(machine_positions) if beacon_gap == machine_gap_equiv(period, beacon_period) else None
    return n_covering, period, beacon_period


def machine_gap_equiv(period, beacon_period):
    return beacon_period == period


def row_layout_ratio(machine_size, machine_gap, beacon_gap, row_spacing, n=12):
    """Beacons-affecting-one-machine AND the true beacons-per-machine ratio (shared
    beacons divided fairly), by simulating a long strip and counting totals per period."""
    period = machine_size + machine_gap
    beacon_period = BEACON_SIZE + beacon_gap
    machine_positions = [(k * period, 0) for k in range(-n, n + 1)]
    beacon_y_top = -(row_spacing + BEACON_SIZE)
    beacon_y_bot = machine_size + row_spacing
    beacon_positions = []
    for k in range(-n * 3, n * 3 + 1):
        beacon_positions.append((k * beacon_period, beacon_y_top))
        beacon_positions.append((k * beacon_period, beacon_y_bot))

    mx, my = machine_positions[len(machine_positions) // 2]
    n_covering = sum(1 for bx, by in beacon_positions if beacon_covers_machine(bx, by, mx, my, machine_size))

    # true beacons-per-machine: count, over one period of machine spacing, how many
    # DISTINCT beacons are used across all machines, divided by how many machines --
    # equivalent to (beacons per unit length) / (machines per unit length) since both
    # patterns are periodic strips.
    beacons_per_unit_length = 2.0 / beacon_period   # 2 rows of beacons
    machines_per_unit_length = 1.0 / period
    beacons_per_machine = beacons_per_unit_length / machines_per_unit_length
    return n_covering, beacons_per_machine


def one_sided_row_layout(machine_size, beacon_gap, row_spacing, n=12):
    """<empty row for belts/inserters> <machines> <row_spacing gap> <beacons>, beacons on
    ONE side only -- the other side stays clear for item routing. This is the realistic
    layout (vs the sandwiched row_layout_ratio, which assumes both sides are beacon-only
    and item routing happens some other way)."""
    period = machine_size  # machine_gap=0: tightly packed, routing handled on the empty side
    beacon_period = BEACON_SIZE + beacon_gap
    machine_positions = [(k * period, 0) for k in range(-n, n + 1)]
    beacon_y = machine_size + row_spacing
    beacon_positions = [(k * beacon_period, beacon_y) for k in range(-n * 3, n * 3 + 1)]

    mx, my = machine_positions[len(machine_positions) // 2]
    n_covering = sum(1 for bx, by in beacon_positions if beacon_covers_machine(bx, by, mx, my, machine_size))
    beacons_per_unit_length = 1.0 / beacon_period   # one row of beacons only
    machines_per_unit_length = 1.0 / period
    beacons_per_machine = beacons_per_unit_length / machines_per_unit_length
    return n_covering, beacons_per_machine


def surround_layout(machine_size, gap=1):
    """Fully surrounded: a ring of beacons touching all 4 sides of one machine, with
    'gap' tiles clearance. Returns (beacons_touching, beacons_per_machine) -- here
    each beacon is NOT shared with another machine (isolated single-machine cell),
    matching the user's 'fully surrounded, max possible' case for a single building."""
    size = machine_size
    beacons = []
    # place beacons around all 4 sides, packed edge-to-edge, 'gap' tiles out
    span = size + 2 * gap
    n_per_side = -(-span // BEACON_SIZE)  # ceil
    start = -gap - (n_per_side * BEACON_SIZE - span) / 2  # center the row of beacons on the machine
    for i in range(n_per_side):
        x = start + i * BEACON_SIZE
        beacons.append((x, -gap - BEACON_SIZE))              # top
        beacons.append((x, size + gap))                       # bottom
    for i in range(n_per_side):
        y = start + i * BEACON_SIZE
        beacons.append((-gap - BEACON_SIZE, y))               # left
        beacons.append((size + gap, y))                       # right
    covering = [1 for bx, by in beacons if beacon_covers_machine(bx, by, 0, 0, machine_size)]
    return len(covering), len(beacons)  # beacons_per_machine == len(beacons) since none shared


def speed_bonus(n_beacons, dist_eff=DIST_EFFECTIVITY_LEGENDARY, module_sum=MODULE_EFFECT_SUM_PER_BEACON):
    return dist_eff * (n_beacons ** 0.5) * module_sum


def report(machine_size, label):
    print(f"\n=== {label} ({machine_size}x{machine_size}) ===")
    best = None
    for machine_gap in (0, 1):
        for beacon_gap in (0, 1):
            for row_spacing in (1, 2, 3):
                n_covering, beacons_per_machine = row_layout_ratio(machine_size, machine_gap, beacon_gap, row_spacing)
                bonus = speed_bonus(n_covering)
                efficiency = bonus / beacons_per_machine if beacons_per_machine > 0 else 0
                print(f"  row layout: machine_gap={machine_gap} beacon_gap={beacon_gap} row_spacing={row_spacing} "
                      f"-> {n_covering} beacons cover each machine, {beacons_per_machine:.3f} beacons/machine, "
                      f"speed bonus=+{bonus*100:.0f}%, bonus-per-beacon={efficiency:.3f}")
                if best is None or efficiency > best[0]:
                    best = (efficiency, machine_gap, beacon_gap, row_spacing, n_covering, beacons_per_machine, bonus)
    eff, mg, bg, rs, ncov, bpm, bonus = best
    print(f"  --> best row-layout space efficiency: machine_gap={mg} beacon_gap={bg} row_spacing={rs}: "
          f"{ncov} beacons/machine, {bpm:.3f} beacons-per-machine, +{bonus*100:.0f}% speed")

    print("  one-sided layout (<empty row for belts><machines><gap><beacons>), the practical option:")
    best_one = None
    for beacon_gap in (0, 1):
        for row_spacing in (1, 2, 3):
            n_covering, bpm = one_sided_row_layout(machine_size, beacon_gap, row_spacing)
            bonus = speed_bonus(n_covering)
            efficiency = bonus / bpm if bpm > 0 else 0
            note = "  <- note: gap0/2 only fits ~2 item-input belts worth of routing" if beacon_gap == 0 and row_spacing == 2 else ""
            print(f"    beacon_gap={beacon_gap} row_spacing={row_spacing} -> {n_covering} beacons cover each "
                  f"machine, {bpm:.3f} beacons/machine, +{bonus*100:.0f}% speed, bonus-per-beacon={efficiency:.3f}{note}")
            if best_one is None or efficiency > best_one[0]:
                best_one = (efficiency, beacon_gap, row_spacing, n_covering, bpm, bonus)
    eff, bg, rs, ncov, bpm, bonus = best_one
    print(f"    --> best one-sided: beacon_gap={bg} row_spacing={rs}: {ncov} beacons/machine, "
          f"{bpm:.3f} beacons-per-machine, +{bonus*100:.0f}% speed")

    for gap in (0, 1, 2):
        n_touch, n_total = surround_layout(machine_size, gap)
        bonus_s = speed_bonus(n_touch)
        print(f"  fully-surrounded layout: gap={gap} -> {n_touch} beacons actually in range "
              f"(of {n_total} placed around it), +{bonus_s*100:.0f}% speed, "
              f"{n_total} beacons/machine (none shared)")


if __name__ == "__main__":
    report(3, "assembler/biochamber")
    report(4, "electromagnetic-plant")
    report(5, "foundry/cryogenic-plant")
