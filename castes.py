"""
castes.py — polymorphism for the agents, so a colony can carry more than one job.

Everything in the loop so far assumed ONE kind of agent. Every region collapses its
signal vector into a single scalar with one shared weight vector, every agent reads
that same scalar, and every agent can emit any single-cell edit. A real colony does
not work that way: castes are physically different animals, they are tuned to
different pheromones, and they can only perform the moves their bodies allow.

A caste here is exactly those two restrictions and nothing else:

  SENSE   the subset of signal axes this caste can perceive. Its pressure field is
          the weighted sum over ONLY those axes -- a different scalar, over the same
          medium, than its sibling castes read. Nobody reads "the" pressure.
  ACT     the subset of move kinds it can emit. A forager can drop a meeting into an
          empty cell; it physically cannot clear one.

Two properties fall out, and both are the point of the experiment.

**The fields partition.** If the castes' axis sets partition the axis set, then
sum_c P^c_i == P_i exactly: the monolith's field is the sum of the caste fields. So
the colony is not optimising something different from the single-caste control, it is
optimising the same thing through narrower eyes. That makes the arms comparable.

**One caste's work becomes another's recruitment signal.** A forager fills a cell and
the overlap axis rises -- invisible to the forager, loud to a marshal. No message is
sent and none is needed: the deposit is in the medium and the medium is what the
marshal reads. This is the sematectonic story with a division of labour bolted on,
and it is also where the danger is: under caste-local validation a forager will
happily accept a move that hands its sibling a bill, because the bill is written in
an axis the forager cannot see.

Nothing here introduces a coordinator. Castes never address each other, never see
each other's proposals, and act in a randomised order every tick precisely so that
"forager goes first" cannot harden into a hierarchy.
"""

import random
from dataclasses import dataclass

import pressure_field as pf


# ─────────────────────────────────────────────────────────────────────────────
# ACT: the move repertoires. Every one returns a single-cell patch or None.
#
# `None` is a real answer, not a failure: a forager staring at a full block has no
# legal move. An idle caste is how the colony expresses "this is not my job."
# ─────────────────────────────────────────────────────────────────────────────

def _cells(schedule, slot, filled):
    return [room for room in pf.ROOMS
            if (schedule[(room, slot)] is not None) == filled]


def move_place(schedule, slot):
    """Drop some meeting into an EMPTY cell. Cannot remove anything."""
    rooms = _cells(schedule, slot, filled=False)
    if not rooms:
        return None
    return {"cell": (random.choice(rooms), slot),
            "new_value": random.choice(list(pf.MEETINGS))}


def move_evict(schedule, slot):
    """Empty a FILLED cell. Cannot place anything."""
    rooms = _cells(schedule, slot, filled=True)
    if not rooms:
        return None
    return {"cell": (random.choice(rooms), slot), "new_value": None}


def move_swap(schedule, slot):
    """Replace the meeting in a FILLED cell with a different one. Occupancy-neutral."""
    rooms = _cells(schedule, slot, filled=True)
    if not rooms:
        return None
    room = random.choice(rooms)
    others = [m for m in pf.MEETINGS if m != schedule[(room, slot)]]
    if not others:
        return None
    return {"cell": (room, slot), "new_value": random.choice(others)}


def move_any(schedule, slot):
    """The seed's uniform proposer: any room, any meeting or empty.

    Kept byte-identical to pf.propose_patch so the single-caste control arm draws
    the same random numbers in the same order as every run in learnings.md.
    """
    return pf.propose_patch(schedule, slot)


REPERTOIRE = {"place": move_place, "evict": move_evict,
              "swap": move_swap, "any": move_any}


# ─────────────────────────────────────────────────────────────────────────────
# The caste itself.
# ─────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Caste:
    name: str
    axes: frozenset      # SENSE: which signal axes this caste perceives
    moves: tuple         # ACT: which move kinds it can emit
    threshold: float = None   # None = inherit the global activation threshold

    def field(self, signals, weights):
        """P^c_i: this caste's private read of one region.

        Axes it cannot sense contribute nothing -- not "are weighted low", contribute
        nothing. That is the whole difference between a caste and a preference.
        """
        return sum(weights[axis] * value
                   for axis, value in signals.items() if axis in self.axes)

    def propose(self, schedule, slot, k):
        # A single-move caste picks no random number to choose its move. That is not
        # micro-optimisation: it keeps the one-caste control arm drawing exactly the
        # random sequence every row in learnings.md was measured on.
        pick = (lambda: self.moves[0]) if len(self.moves) == 1 \
            else (lambda: random.choice(self.moves))
        out = []
        for _ in range(k):
            patch = REPERTOIRE[pick()](schedule, slot)
            if patch is not None:
                out.append(patch)
        return out

    def describe(self):
        return f"{self.name}[sees {'+'.join(sorted(self.axes))}; does {'/'.join(self.moves)}]"


# ─────────────────────────────────────────────────────────────────────────────
# How many of each caste show up.
#
# So far every activated caste gets the same number of tries everywhere, which is the
# one thing about this colony that is obviously not colony-like. Real colonies shift
# their *proportions* toward whatever demand is unmet -- more foragers when there is
# food, more nurses when there is brood -- and nothing decides that. Each animal reacts
# to the stimulus it can smell, and the ratio is the sum of those reactions.
#
# Two ways to spend the tries, and the difference between them is architectural:
#
#   share     one fixed pot per region per tick, split between the castes in proportion
#             to their fields. Conserves effort exactly, and is therefore the honest
#             budget control -- but computing a share requires knowing the siblings'
#             fields, which is a whiff of central allocation even though no agent
#             decides anything.
#
#   response  each caste reads ONLY its own field and decides for itself how many to
#             send: demand at the activation threshold buys the baseline, and it scales
#             from there. No caste knows another exists. This is the architecturally
#             clean one and the actual Bonabeau response-threshold story; it does not
#             conserve effort, so it has to be judged on proposals-per-solve, not ticks.
# ─────────────────────────────────────────────────────────────────────────────

def allocate(fields, base, mode, cap):
    """fields: {caste_name: its own field reading}. Returns {caste_name: n tries}.

    Only castes already past their threshold and off cooldown are passed in; this
    decides how loudly each of them answers, never whether it may act at all.
    """
    if mode == "fixed":
        return {name: base for name in fields}

    if mode == "response":
        # Bonabeau's response-threshold function, which is the actual model this is
        # imitating: an individual engages with probability s^2 / (s^2 + theta^2), where
        # s is the stimulus it can smell and theta is its own threshold. A caste holds
        # `base` individuals, each decides independently, so the caste fields
        # base * p(field) of them.
        #
        # Two properties worth stating, because they are what make this measurable.
        # It is **sibling-blind**: nothing in here refers to another caste, so no agent
        # needs to know another exists. And it is **bounded above by `fixed`** -- a caste
        # can only ever send fewer than the flat allocation, never more. Any speed it
        # keeps is therefore free, and it cannot win by outspending the control.
        out = {}
        for name, value in fields.items():
            p = 1.0 if cap <= 0 else (value * value) / (value * value + cap * cap)
            out[name] = max(1, int(round(base * p)))
        return out

    # share: a fixed pot, divided by demand. Largest-remainder so the pot is spent
    # exactly and a caste with any demand at all still gets one try.
    pot = base * len(fields)
    total = sum(fields.values())
    if total <= 0:
        return {name: base for name in fields}
    exact = {name: pot * value / total for name, value in fields.items()}
    out = {name: max(1, int(n)) for name, n in exact.items()}
    left = pot - sum(out.values())
    for name in sorted(exact, key=lambda k: exact[k] - int(exact[k]), reverse=True):
        if left <= 0:
            break
        out[name] += 1
        left -= 1
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Presets. The axis sets partition, so sum_c P^c == P for each of them.
# ─────────────────────────────────────────────────────────────────────────────

WORKER = Caste("worker", frozenset({"gap", "overlap", "dup"}), ("any",))

# Feels only "this block could absorb a meeting that is placed nowhere yet", and can
# only ever add. The pure supply side.
FORAGER = Caste("forager", frozenset({"gap"}), ("place",))

# Feels only double-bookings. Can rearrange or remove, never grow the schedule --
# so its own field is the only one it can lower without help.
MARSHAL = Caste("marshal", frozenset({"overlap"}), ("swap", "evict"))

# Feels only duplicate placements of the same meeting, which is the coverage
# signal's one cross-region term. Removal-only: the janitor.
PRUNER = Caste("pruner", frozenset({"dup"}), ("evict",))

# A deliberately mis-specified colony for the control: same three sensors, but every
# caste keeps the universal repertoire. Isolates SENSE from ACT -- if split beats
# mono, this says which half did the work.
SENSE_ONLY = (Caste("forager", frozenset({"gap"}), ("any",)),
              Caste("marshal", frozenset({"overlap"}), ("any",)),
              Caste("pruner", frozenset({"dup"}), ("any",)))

# And the mirror: one shared field, but split bodies. Isolates ACT from SENSE.
ACT_ONLY = (Caste("placer", WORKER.axes, ("place",)),
            Caste("shifter", WORKER.axes, ("swap",)),
            Caste("clearer", WORKER.axes, ("evict",)))

PRESETS = {
    "mono": (WORKER,),
    "split": (FORAGER, MARSHAL, PRUNER),
    "sense-only": SENSE_ONLY,
    "act-only": ACT_ONLY,
}


def build(preset, axes_present, threshold):
    """Instantiate a colony, dropping castes that are blind under the live signal.

    The occupancy signal has no `dup` axis at all, so a pruner there would read a
    permanently-zero field and never activate. Dropping it is honest -- reporting a
    three-caste colony that is really two would quietly corrupt the per-caste rates.
    """
    if preset not in PRESETS:
        raise ValueError(f"unknown caste preset {preset!r}; have {sorted(PRESETS)}")
    live, dropped = [], []
    for caste in PRESETS[preset]:
        if caste.axes & set(axes_present):
            live.append(caste if caste.threshold is not None
                        else Caste(caste.name, caste.axes, caste.moves, threshold))
        else:
            dropped.append(caste.name)
    if not live:
        raise ValueError(f"preset {preset!r} is blind under axes {sorted(axes_present)}")
    return live, dropped


# ─────────────────────────────────────────────────────────────────────────────
# A trace the acceptance gate cannot see.
#
# Every allocation rule above failed for the same reason: it read the pressure field,
# which the activation threshold already filters on and the gate already scores. Three
# consumers of one scalar is one mechanism billed three times.
#
# So give a caste something nothing else in the loop can observe. The gate compares
# pressure immediately before and immediately after a move; it is structurally incapable
# of knowing whether that move is still there five ticks later. **Durability** is
# invisible to it, and durability is exactly what the thrash counters said was being
# lost -- 37% of accepted writes land on a cell another caste wrote last.
#
# Grounding (non-negotiable #6). A win is not "the gate liked it" and certainly not a
# self-report. It is: `settle` ticks after the write, the cell has NOT been returned to
# the value it held before. That distinction matters and is not pedantry -- a pruner
# clears a duplicate and a forager later drops a *different* meeting into that cell; the
# pruner's work stood, the cell merely moved on. Only a true revert is a loss.
#
# Selection (non-negotiable #7 and the "prefer probabilistic" convention). Counts decay
# on a half-life like every other trace, and the budget is split by **Thompson sampling**
# from each caste's Beta posterior rather than by its mean. A caste with no history has
# a flat posterior and therefore samples wildly, which is the exploration budget arriving
# for free instead of as a tuned epsilon.
# ─────────────────────────────────────────────────────────────────────────────

class Bandit:
    """Decayed win/loss counts per caste, and the pending writes not yet judged.

    Scope is a knob, and it is the experiment: `colony` keeps one reputation per caste
    across the whole board -- a genuinely global trace, and therefore a departure from
    region-locality that has to earn its keep. `region` keeps one per (block, caste),
    which stays strictly local but learns from far fewer samples.
    """

    def __init__(self, scope="colony", half_life=20.0, settle=3, credit="revert"):
        self.scope, self.half_life, self.settle = scope, half_life, settle
        self.credit = credit
        self.counts = {}          # key -> [wins, losses]
        self.pending = []         # (due, key, cell, before, slot, pressure_before, shadow)
        self.stats = {"wins": 0, "losses": 0, "resolved": 0, "excused": 0,
                      "neutral": 0}

    def key(self, slot, caste_name):
        return caste_name if self.scope == "colony" else (slot, caste_name)

    def _bucket(self, key):
        return self.counts.setdefault(key, [0.0, 0.0])

    def propagate(self, cell, new_value):
        """Apply a committed write to every counterfactual world still being tracked.

        Called for EVERY write, including the one about to open its own shadow -- order
        matters, and `record_write` is called after this so a write never lands in its
        own counterfactual.
        """
        for item in self.pending:
            shadow = item[6]
            if shadow is not None:
                shadow[cell] = new_value

    def record_write(self, now, slot, caste_name, cell, value_before,
                     pressure_before=None, shadow=None):
        """Note a committed write. Nothing is credited yet -- the truth is not in yet.

        `pressure_before` is the FULL region pressure an instant before this write, every
        axis included. Under a caste-local gate that number is precisely what the
        proposing caste could not see when it decided this was a good idea.

        `shadow` is the board as it would be if THIS write had not happened -- the
        counterfactual the `difference` credit rule scores against. Every later write is
        replayed into it by `propagate`, so by settle time it is "the same history, minus
        one action", which is Wolpert & Tumer's wonderful-life utility.
        """
        self.pending.append((now + self.settle, self.key(slot, caste_name),
                             cell, value_before, slot, pressure_before, shadow))

    def settle_due(self, now, schedule, region_pressure=None):
        """Judge every write whose waiting period has elapsed.

        Four ways to assign the credit, which is the experiment:

        revert    the cell is back to exactly what it held before -> loss. Simple, and
                  measured to be an inverse of value: when one caste's job is to undo
                  another's, this scores whichever caste supplies the work.

        progress  a revert is only a loss if the region did NOT improve over the window.
                  Being undone by somebody who then made headway is not held against you.
                  This is the literal fix for "reverted" vs "reverted by someone who then
                  made progress".

        marginal  ignore reverts entirely and ask the difference-reward question: is the
                  region better now than it was an instant before I wrote? Judged on the
                  FULL region field, so under a local gate this carries exactly the axes
                  the proposing caste is blind to. The nearest cheap thing to a Wolpert
                  & Tumer difference reward that does not need a counterfactual rollout.

        difference the real thing: keep a shadow board in which this write never happened,
                  replay every later write into it, and score the gap at settle time. This
                  is the only rule that isolates ONE action's contribution -- the others
                  all credit a caste for a block its siblings may have fixed.
        """
        still = []
        for item in self.pending:
            due, key, cell, before, slot, pressure_before, shadow = item
            if due > now:
                still.append(item)
                continue
            bucket = self._bucket(key)
            reverted = schedule[cell] == before
            improved = None
            if region_pressure is not None and pressure_before is not None:
                improved = region_pressure(schedule, slot) < pressure_before

            if self.credit == "difference" and shadow is not None \
                    and region_pressure is not None:
                # G(actual) - G(same history, minus this one action). Strictly better than
                # `marginal` in principle: `marginal` credits every caste in a block for
                # that block's improvement, so a caste that did nothing useful still
                # collects. This asks only what THIS write was worth.
                delta = region_pressure(shadow, slot) - region_pressure(schedule, slot)
                if delta == 0:
                    # The write made no difference at all -- it was undone, or somebody
                    # else would have achieved the same thing. That is not evidence for
                    # or against the caste, so nothing is deposited.
                    self.stats["neutral"] += 1
                    self.stats["resolved"] += 1
                    continue
                win = delta > 0
            elif self.credit == "marginal" and improved is not None:
                win = improved
            elif self.credit == "progress" and improved is not None:
                # Undone, but the block moved forward anyway -> not your fault.
                win = (not reverted) or improved
                if reverted and improved:
                    self.stats["excused"] += 1
            else:
                win = not reverted

            bucket[0 if win else 1] += 1.0
            self.stats["wins" if win else "losses"] += 1
            self.stats["resolved"] += 1
        self.pending = still

    def decay(self):
        """Every trace erodes (non-negotiable #3). Without this a caste that was useful
        during the opening descent keeps drawing a wage through the endgame."""
        if self.half_life <= 0:
            return
        factor = 0.5 ** (1.0 / self.half_life)
        for bucket in self.counts.values():
            bucket[0] *= factor
            bucket[1] *= factor

    def sample(self, slot, caste_name):
        wins, losses = self._bucket(self.key(slot, caste_name))
        return random.betavariate(wins + 1.0, losses + 1.0)

    def rate(self, slot, caste_name):
        """Posterior mean, for reporting only. Never used to choose."""
        wins, losses = self._bucket(self.key(slot, caste_name))
        return (wins + 1.0) / (wins + losses + 2.0)


def allocate_bandit(fields, base, bandit, slot, mode="share"):
    """Spend the tries by Thompson-sampled durability instead of by demand.

    Note what is NOT read here: the field values. They got the castes through the
    activation threshold; past that point demand is spent information, and how hard each
    caste tries is decided by how well its work has been holding up.

    Two modes, and the difference turned out to be the whole result:

      share     a fixed pot, divided in proportion to the sampled rates. Redistributes
                effort between castes and can never change how much is spent in total.
      absolute  each caste independently sends `base * its own sample`. A colony whose
                work is all being undone therefore spends *less*, not merely differently
                -- which is the only way an allocator can express "everybody try less."
    """
    if mode == "absolute":
        return {name: max(1, int(round(base * bandit.sample(slot, name))))
                for name in fields}

    pot = base * len(fields)
    draws = {name: bandit.sample(slot, name) for name in fields}
    total = sum(draws.values())
    if total <= 0:
        return {name: base for name in fields}
    exact = {name: pot * d / total for name, d in draws.items()}
    out = {name: max(1, int(n)) for name, n in exact.items()}
    left = pot - sum(out.values())
    for name in sorted(exact, key=lambda k: exact[k] - int(exact[k]), reverse=True):
        if left <= 0:
            break
        out[name] += 1
        left -= 1
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Pointing the durability trace at the variable that actually moves.
#
# As an allocator the bandit was a measured null, and the reason was structural: how many
# tries a caste makes does not decide how many WRITES land, because the gate keeps the
# best of k and the best of 2 passes about as often as the best of 4. The number that
# governs this system is how many independent (block, caste) pairs commit in one tick.
#
# Inhibition is the primitive that touches that number directly. So instead of asking the
# trace "how hard should this caste try here", ask it "should this caste be here at all".
#
# Two ways, and the honest control for both:
#
#   eligibility  the caste shows up in a block with probability equal to its sampled
#                durability. Unreliable castes are simply absent most ticks.
#   cooldown     the caste always shows up, but after it writes, its cooldown is stretched
#                in proportion to how badly its writes have been reverting.
#   random       the control with the signal REMOVED: skip with a fixed probability,
#                blind to durability. Any rule above must beat this at matched writes per
#                tick, or it is just a throttle wearing a posterior.
# ─────────────────────────────────────────────────────────────────────────────

def admits(bandit, slot, caste_name, mode, fixed_p):
    """Should this caste act in this block this tick? True = yes."""
    if mode == "eligibility":
        return random.random() < bandit.sample(slot, caste_name)
    if mode == "random":
        return random.random() < fixed_p
    return True


def cooldown_for(bandit, slot, caste_name, base, mode):
    """How long to suppress this (block, caste) after it writes."""
    if mode != "cooldown":
        return base
    p = max(bandit.sample(slot, caste_name), 0.05)
    return int(round(base / p))
