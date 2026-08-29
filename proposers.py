"""
proposers.py — the PROPOSE step of the tick loop, behind one interface.

The whole point of the architecture is that agents are small, interchangeable, and
replaceable. This file is where that claim gets tested: swapping a `random.choice`
for a frontier LLM should be a one-flag change, and *nothing else in the loop moves*.
The validation gate, the decay, the inhibition, and the audit stay exactly as they were.

Three implementations:

  RandomProposer    the seed's dumb proposer (zero dependencies, the control arm)
  LLMProposer       a real Claude call, one region at a time
  ScriptedProposer  replays canned responses so the plumbing is testable with no API key

Two invariants hold for every proposer, and they are enforced here rather than
requested politely in a prompt:

  LOCALITY   a proposer is handed a view of ONE region and never sees any other
             region's contents. Not "is told not to look" -- structurally cannot.
             (test_proposers.py asserts this against the rendered prompt.)

  NO TRUST   whatever comes back is treated as an untrusted suggestion. It is shape-
             checked here and then still has to survive validate-on-fork in the tick
             loop, same as a random guess. A proposer cannot write to the medium.

That second one is the reason a stronger proposer is safe to drop in at all -- and
also the reason it is worth measuring whether a stronger proposer games a broken
signal *harder*. See the roadmap in README.md.
"""

import json
import os
import random

import pressure_field as pf

# A patch clears a cell or places a meeting in it. 0 means "clear" -- using a
# sentinel integer instead of null keeps the JSON schema in the boring, uniformly
# supported subset (no nullable unions to negotiate with the structured-output
# validator, no None/null spelling mismatch).
CLEAR = 0

# Credentials are read from here if the environment does not already carry them.
# Gitignored; see load_local_env below.
ENV_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")

def patch_schema():
    """Built per call, not at import: the legal meeting ids depend on the loaded
    problem instance, and problems.py can swap that at runtime."""
    return {
        "type": "object",
        "properties": {
            "patches": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "room": {"type": "string", "enum": list(pf.ROOMS)},
                        "meeting": {
                            "type": "integer",
                            "enum": [CLEAR] + list(pf.MEETINGS),
                        },
                        "why": {"type": "string"},
                    },
                    "required": ["room", "meeting", "why"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["patches"],
        "additionalProperties": False,
    }

SYSTEM = """\
You propose single-cell edits to one time block of a shared meeting schedule.

You are one of several independent agents. You cannot see the other blocks, you
cannot see what the other agents are doing, and you cannot talk to them. That is
deliberate: coordination is carried by the shared schedule and by an acceptance
gate, not by planning together.

Every edit you propose is applied to a throwaway copy first and kept only if it
measurably lowers this block's pressure. Proposing a bad edit costs nothing and
is not punished -- so propose genuinely different candidates rather than the same
safe idea rephrased. Diversity is worth more here than confidence.

Pressure is a weighted sum of the signals shown to you. Lower is better; zero
means this block is done."""


def build_region_view(schedule, slot, signals, weights, caste=None):
    """The complete local state a proposer is allowed to see.

    Note what is NOT here: any other slot's occupancy. The signal *readings* are
    included because those are this region's trace in the medium -- reading your own
    region's trace is the whole mechanism. Under the coverage signal those readings
    summarise global facts ("2 meetings are still unplaced anywhere"), which is
    exactly the bounded coupling the separability probe in harness.py measures the
    cost of. The raw board stays hidden either way.

    Under a caste the view narrows again -- to the axes that caste can sense and the
    moves it can perform -- because a caste is a smaller animal, not a briefed one.
    """
    sensed = dict(signals) if caste is None else {
        axis: value for axis, value in signals.items() if axis in caste.axes}
    return {
        "slot": slot,
        "cells": {room: schedule[(room, slot)] for room in pf.ROOMS},
        "signals": sensed,
        "weights": {k: weights[k] for k in sensed},
        "pressure": sum(weights[axis] * v for axis, v in sensed.items()),
        "roster": {mid: sorted(who) for mid, who in pf.MEETINGS.items()},
        "caste": None if caste is None else {
            "name": caste.name, "moves": list(caste.moves)},
    }


def render_prompt(view, k):
    cells = "\n".join(
        f"  room {room}: {'empty' if mid is None else f'meeting {mid}'}"
        for room, mid in view["cells"].items()
    )
    signals = "\n".join(
        f"  {axis} = {value:g}  (weight {view['weights'][axis]:g}"
        f" -> contributes {view['weights'][axis] * value:g})"
        for axis, value in view["signals"].items()
    )
    roster = "\n".join(
        f"  meeting {mid}: {', '.join(who)}" for mid, who in view["roster"].items()
    )
    role = ""
    if view.get("caste"):
        c = view["caste"]
        legal = {"place": "place a meeting into an EMPTY room",
                 "evict": "empty a room that currently holds a meeting",
                 "swap": "replace the meeting in an occupied room with a different one",
                 "any": "set any room to any meeting, or empty it"}
        role = ("\nYOUR ROLE: {name}. You perceive only the signals listed below —\n"
                "other agents perceive signals you do not, and will handle those.\n"
                "The only edits you can make:\n{moves}\n").format(
                    name=c["name"],
                    moves="\n".join(f"  - {legal[m]}" for m in c["moves"]))
    return f"""\
{role}TIME BLOCK {view['slot']} — current contents
{cells}

SIGNAL READINGS for this block (total pressure {view['pressure']:g})
{signals}

MEETING ROSTER (who attends what; the same for every block)
{roster}

Propose {k} candidate edits to this block. Each edit sets exactly one room's cell:
give the room, and a meeting id to place there, or {CLEAR} to empty the cell.
Make them meaningfully different from each other. In "why", name the signal you
expect to move, in a few words."""


def _to_patch(raw, slot):
    """Shape-check one model-supplied edit. Returns None if it is not usable."""
    if not isinstance(raw, dict):
        return None
    room, meeting = raw.get("room"), raw.get("meeting")
    if room not in pf.ROOMS:
        return None
    if meeting != CLEAR and meeting not in pf.MEETINGS:
        return None
    return {
        "cell": (room, slot),
        "new_value": None if meeting == CLEAR else meeting,
    }


def load_local_env(path=ENV_FILE):
    """Load KEY=value pairs from a gitignored file into the environment.

    Exists so the credential does not have to live in shell config, where it would be
    exported into every process on the machine for the sake of one experiment. Here it
    is readable only by whatever runs out of this directory, and `.env` is gitignored
    so it cannot be committed by accident.

    A real environment variable always wins (setdefault, not assignment), so this can
    never silently override a credential the caller deliberately set -- including in
    CI, where the file will not exist at all.
    """
    if not os.path.exists(path):
        return False
    mode = os.stat(path).st_mode
    if mode & 0o077:
        print(f"[llm] warning: {path} is readable by other users; chmod 600 it")
    loaded = []
    with open(path) as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key, value = key.strip(), value.strip().strip("'\"")
            if key:
                os.environ.setdefault(key, value)
                loaded.append(key)
    if loaded:
        print(f"[llm] loaded {', '.join(loaded)} from {path}")
    return bool(loaded)


class RandomProposer:
    """The seed's proposer: a uniformly random legal edit. The control arm."""

    name = "random"

    def __init__(self):
        self.stats = {"calls": 0, "patches": 0}

    def propose(self, schedule, slot, k, signals, weights, caste=None):
        """A caste narrows WHICH moves are legal; it does not make the proposer smarter.

        That separation is what makes the caste experiment readable: any change in the
        numbers comes from the sensor/repertoire split, never from a better search.
        """
        self.stats["calls"] += 1
        patches = ([pf.propose_patch(schedule, slot) for _ in range(k)]
                   if caste is None else caste.propose(schedule, slot, k))
        self.stats["patches"] += len(patches)
        return patches


class ScriptedProposer:
    """Replays canned model responses. Lets the whole LLM path -- prompt rendering,
    parsing, shape-checking, caching -- be exercised offline, with no API key."""

    name = "scripted"

    def __init__(self, responses, record=None):
        self._responses = list(responses)
        self._i = 0
        self.prompts = [] if record is None else record
        self.stats = {"calls": 0, "patches": 0, "rejected": 0}

    def propose(self, schedule, slot, k, signals, weights, caste=None):
        self.stats["calls"] += 1
        view = build_region_view(schedule, slot, signals, weights, caste)
        self.prompts.append(render_prompt(view, k))
        raw = self._responses[self._i % len(self._responses)]
        self._i += 1
        patches = []
        for item in raw.get("patches", []):
            patch = _to_patch(item, slot)
            if patch is None:
                self.stats["rejected"] += 1
            else:
                patches.append(patch)
        self.stats["patches"] += len(patches)
        return patches


class LLMProposer:
    """One Claude call per active region per tick.

    Cost control, in order of how much they save:

      * candidate pooling -- one call returns POOL_FACTOR x k candidates, drawn down
        k at a time across repeat visits to the same region state, and only re-called
        once the pool is dry.
      * batching -- k candidates come back from a single call, not k calls.
      * effort=low -- where the model supports it. A small mechanical suggestion task.

    Pooling replaced a plain prompt->response cache, which was a bug rather than an
    optimisation. Serving one frozen answer for a given region state turns a sampler
    into a fixed policy: if the gate rejects those candidates, the region proposes the
    identical rejected moves on every future visit and can never escape, while the
    random arm keeps drawing fresh samples. It measured as a 96% cache hit rate and a
    worse final schedule than random. That is CLAUDE.md non-negotiable #7 (bounded
    exploration) being violated by the cache, not by the proposer.

    Failure is never papered over. A refusal, a transport error, or a malformed patch
    yields *fewer or zero* candidates for that region this tick and increments a
    counter the harness reports. It deliberately does NOT silently fall back to random
    proposals: that would quietly turn a broken LLM arm into a slightly noisy control
    arm and make the comparison meaningless.
    """

    name = "llm"

    # Default to the current flagship. --llm-model claude-haiku-4-5 is the cheap arm
    # if you want to trade capability for cost; the comparison the roadmap cares about
    # (does a stronger proposer game a broken signal harder?) wants the strong one.
    DEFAULT_MODEL = "claude-opus-5"

    # Candidates fetched per call, as a multiple of the k asked for. Higher means
    # fewer calls but staler candidates; 3 keeps three visits' worth in hand.
    POOL_FACTOR = 3

    def __init__(self, model=None, max_calls=None, max_retries=3, client=None):
        self.model = model or self.DEFAULT_MODEL
        self.max_calls = max_calls
        self._cache = {}
        self._caps = None            # probed lazily on the first call
        self.stats = {
            "calls": 0,          # actual API round-trips
            "pool_hits": 0,      # visits served from candidates already in hand
            "patches": 0,
            "rejected": 0,       # returned but malformed
            "refusals": 0,       # stop_reason == "refusal"
            "errors": 0,         # transport / API failures
            "budget_skips": 0,   # regions skipped because max_calls was hit
        }
        self._client = client if client is not None else self._build_client(max_retries)

    @staticmethod
    def _build_client(max_retries):
        try:
            import anthropic
        except ImportError as exc:  # pragma: no cover - environment-dependent
            raise RuntimeError(
                "The llm proposer needs the Anthropic SDK: pip install anthropic"
            ) from exc
        load_local_env()
        if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
            # An `ant auth login` profile also works, so this is a hint, not a hard stop.
            print("[llm] no credential in env or .env; relying on an ant auth profile")
        return anthropic.Anthropic(max_retries=max_retries)

    def propose(self, schedule, slot, k, signals, weights, caste=None):
        view = build_region_view(schedule, slot, signals, weights, caste)
        key = render_prompt(view, k)
        pool = self._cache.setdefault(key, [])

        if len(pool) >= k:
            self.stats["pool_hits"] += 1
        else:
            # Pool is dry (or was never filled): buy a fresh batch of candidates for
            # this region state. Deliberately NOT "return the previous answer again"
            # -- see the class docstring.
            if self.max_calls is not None and self.stats["calls"] >= self.max_calls:
                self.stats["budget_skips"] += 1
                return pool[:k] and [pool.pop(0) for _ in range(min(k, len(pool)))]
            want = k * self.POOL_FACTOR
            raw = self._call(render_prompt(view, want))
            if raw is not None:
                for item in raw.get("patches", [])[:want]:
                    patch = _to_patch(item, slot)
                    if patch is None:
                        self.stats["rejected"] += 1
                    else:
                        pool.append(patch)

        patches = [pool.pop(0) for _ in range(min(k, len(pool)))]
        self.stats["patches"] += len(patches)
        return patches

    def _capabilities(self):
        """Ask the Models API what this model actually supports, rather than carrying
        a hardcoded table that goes stale every release.

        This matters the moment you pass --llm-model: adaptive thinking and the effort
        parameter exist on the current flagships but 400 on older ones (Haiku 4.5
        among them), while structured outputs work on both. Probing costs one cheap
        call at startup and means swapping models stays the one-flag change the
        architecture claims it is.

        Any failure falls back to the minimal request shape, which every model accepts.
        """
        if self._caps is not None:
            return self._caps
        caps = {"adaptive_thinking": False, "effort": False}
        try:
            probed = self._client.models.retrieve(self.model).capabilities
            # The SDK hands back a typed model, not a dict -- normalise before walking
            # it, or every lookup raises and the probe silently reports "supports
            # nothing", which looks like a correct answer for older models and a
            # silent capability downgrade for current ones.
            data = probed.model_dump() if hasattr(probed, "model_dump") else dict(probed)
            thinking = data.get("thinking", {}).get("types", {}).get("adaptive", {})
            caps["adaptive_thinking"] = bool(thinking.get("supported"))
            caps["effort"] = bool(data.get("effort", {}).get("low", {}).get("supported"))
        except Exception as exc:
            print(f"[llm] capability probe failed ({exc}); "
                  f"using the minimal request shape for {self.model}")
        print(f"[llm] {self.model}: adaptive thinking="
              f"{caps['adaptive_thinking']}, effort={caps['effort']}")
        self._caps = caps
        return caps

    def _request_kwargs(self, prompt):
        caps = self._capabilities()
        output_config = {"format": {"type": "json_schema", "schema": patch_schema()}}
        if caps["effort"]:
            # A small mechanical suggestion task, not a reasoning one.
            output_config["effort"] = "low"
        kwargs = {
            "model": self.model,
            "max_tokens": 2048,
            "system": SYSTEM,
            "output_config": output_config,
            "messages": [{"role": "user", "content": prompt}],
        }
        if caps["adaptive_thinking"]:
            kwargs["thinking"] = {"type": "adaptive"}
        return kwargs

    def _call(self, prompt):
        self.stats["calls"] += 1
        try:
            response = self._client.messages.create(**self._request_kwargs(prompt))
        except Exception as exc:                    # transport, rate limit, 5xx after retries
            self.stats["errors"] += 1
            print(f"[llm] call failed, proposing nothing this region: {exc}")
            return None

        # Check stop_reason before touching content: on a refusal `content` is empty
        # (pre-output) or a partial, and indexing it blindly would raise.
        if response.stop_reason == "refusal":
            self.stats["refusals"] += 1
            return None

        text = next((b.text for b in response.content if b.type == "text"), "")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            self.stats["errors"] += 1
            return None


def build(kind, **kwargs):
    if kind == "random":
        return RandomProposer()
    if kind == "llm":
        return LLMProposer(**kwargs)
    raise ValueError(f"unknown proposer: {kind}")
