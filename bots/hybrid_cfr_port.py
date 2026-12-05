"""Port of hybrid_cfr from github.com/jeffelin/CFR_pokerbot to the CQG PokerBots kit.

The original (engine-2026/hybrid_cfr/player.py) was written for MIT Pokerbots
2026 Toss Hold'em: heads-up, three hole cards with a face-up discard, 400-chip
stacks and 2-chip blinds. Its decisions, unchanged in logic here:

- Preflop: a lookup in a CFR strategy table, falling back to a hand-strength
  heuristic. The table (cfr_strategy_v2.pkl, 11.7 MB) is keyed on Toss Hold'em
  information sets and can't ship in a 200 KB single-file upload, so this port
  always uses the heuristic.
- Postflop: exploit_random_weak, which values-bets hard, never bluffs and calls
  wide.
- Strength: made-hand category plus a draw bonus (effective_strength).

What changed to fit this kit:
- A small adapter (_Shim) gives the copied functions the pips / raise_bounds()
  interface they expect. pot is the whole pot (state.pot); the original summed
  only the current street's bets.
- Position and SPR are computed for 6-max instead of heads-up.
- The opponent classifier is kept and fed per team_id. The original defines it
  but never calls it from get_action. Set the live parameter use_classifier to
  route postflop decisions to the per-type exploit functions, which is the
  "strategy selector" its README describes. Off by default, so the default
  plays like the original.
- Crazy Pineapple discards use the kit's default.
"""
import random
from itertools import combinations

from pokerbots import Bot, Call, Check, Fold, Raise

LIVE_PARAMETERS = {
    "use_classifier": {"label": "Pick postflop exploit by opponent type", "type": "boolean",
                       "default": False},
}

# Names the copied code uses for actions.
FoldAction, CallAction, CheckAction = Fold, Call, Check


def RaiseAction(amount):
    return Raise(int(amount))


RANK_ORDER = "23456789TJQKA"


# --------------------------------------------------------------- evaluation
# Copied from hybrid_cfr/cfr_trainer.py.
def evaluate_hand(hole_cards, board_cards):
    all_cards = hole_cards + board_cards
    if len(all_cards) < 5:
        ranks = sorted([RANK_ORDER.index(c[0]) for c in all_cards], reverse=True)
        return tuple([0] + ranks)
    best = (-1,)
    for combo in combinations(all_cards, 5):
        val = _eval_5card(combo)
        if val > best:
            best = val
    return best


def _eval_5card(cards):
    ranks = [RANK_ORDER.index(c[0]) for c in cards]
    suits = [c[1] for c in cards]
    rank_counts = {}
    for r in ranks:
        rank_counts[r] = rank_counts.get(r, 0) + 1
    counts = sorted(rank_counts.values(), reverse=True)
    is_flush = len(set(suits)) == 1
    sorted_ranks = sorted(set(ranks), reverse=True)
    is_straight = False
    straight_high = 0
    if len(sorted_ranks) == 5:
        if sorted_ranks[0] - sorted_ranks[4] == 4:
            is_straight, straight_high = True, sorted_ranks[0]
        elif sorted_ranks == [12, 3, 2, 1, 0]:
            is_straight, straight_high = True, 3

    if is_straight and is_flush:
        return (8, straight_high)
    if counts == [4, 1]:
        return (7, [r for r, c in rank_counts.items() if c == 4][0])
    if counts == [3, 2]:
        return (6, [r for r, c in rank_counts.items() if c == 3][0])
    if is_flush:
        return tuple([5] + sorted(ranks, reverse=True))
    if is_straight:
        return (4, straight_high)
    if counts == [3, 1, 1]:
        return tuple([3, [r for r, c in rank_counts.items() if c == 3][0]])
    if counts == [2, 2, 1]:
        pairs = sorted([r for r, c in rank_counts.items() if c == 2], reverse=True)
        return (2, pairs[0], pairs[1])
    if counts == [2, 1, 1, 1]:
        return (1, [r for r, c in rank_counts.items() if c == 2][0])
    return tuple([0] + sorted(ranks, reverse=True))


def get_draw_info(my_cards, board):
    """Draw analysis for semi-bluffing decisions."""
    if not board or not my_cards:
        return "X"

    all_cards = my_cards + board
    my_suits = [c[1] for c in my_cards]
    draw = ""

    suit_counts = {}
    for c in all_cards:
        suit_counts[c[1]] = suit_counts.get(c[1], 0) + 1

    for suit, count in suit_counts.items():
        if count >= 4 and suit in my_suits:
            draw += "F" if count >= 5 else "D"
            break

    all_ranks = sorted(set(RANK_ORDER.index(c[0]) for c in all_cards))
    if len(all_ranks) >= 4:
        for i in range(len(all_ranks) - 3):
            if all_ranks[i+3] - all_ranks[i] <= 4:
                draw += "O"
                break

    return draw if draw else "X"


# --------------------------------------------------------- opponent model
# Copied from hybrid_cfr/player.py (showdown and discard tracking dropped:
# nothing here fed them).
class OpponentStats:
    def __init__(self):
        self.total = self.folds = self.checks = self.calls = self.raises = 0
        self.preflop_raises = self.preflop_calls = self.preflop_folds = 0
        self.preflop_total = 0
        self.fold_to_raise = self.faced_raise = 0

    def update(self, action, street, faced_bet=False):
        self.total += 1
        if action == 'F':
            self.folds += 1
            if faced_bet:
                self.fold_to_raise += 1
        elif action == 'K':
            self.checks += 1
        elif action == 'C':
            self.calls += 1
        elif action == 'R':
            self.raises += 1

        if street == 0:
            self.preflop_total += 1
            if action == 'R':
                self.preflop_raises += 1
            elif action == 'C':
                self.preflop_calls += 1
            elif action == 'F':
                self.preflop_folds += 1

        if faced_bet:
            self.faced_raise += 1

    @property
    def vpip(self):
        return (self.preflop_raises + self.preflop_calls) / max(1, self.preflop_total)

    @property
    def pfr(self):
        return self.preflop_raises / max(1, self.preflop_total)

    @property
    def aggression(self):
        return self.raises / max(1, self.calls + self.checks)

    @property
    def fold_rate(self):
        return self.fold_to_raise / max(1, self.faced_raise)


class OpponentClassifier:
    # (vpip, pfr, aggression, fold_rate)
    PROFILES = {
        "fish": (0.60, 0.10, 0.5, 0.15),
        "nit": (0.15, 0.10, 1.0, 0.50),
        "tag": (0.25, 0.20, 2.5, 0.35),
        "lag": (0.45, 0.35, 3.0, 0.25),
        "maniac": (0.70, 0.50, 5.0, 0.10),
        "gto": (0.30, 0.22, 2.0, 0.33),
        "random_weak": (0.75, 0.40, 1.0, 0.25),
    }

    def __init__(self):
        self.stats = OpponentStats()
        self._cache = None

    def update(self, action, street, faced_bet=False):
        self.stats.update(action, street, faced_bet)
        self._cache = None

    def classify(self):
        if self._cache:
            return self._cache

        if self.stats.total < 5:
            return "unknown", 0.0

        obs = (self.stats.vpip, self.stats.pfr, self.stats.aggression, self.stats.fold_rate)
        best_type, best_dist = "gto", float('inf')

        for t, profile in self.PROFILES.items():
            dist = sum((o - p) ** 2 * w for o, p, w in zip(obs, profile, [2, 1.5, 1, 1]))
            if dist < best_dist:
                best_type, best_dist = t, dist

        confidence = min(1.0, max(0.0, 1.0 - best_dist / 2.0) + self.stats.total * 0.02)
        self._cache = (best_type, confidence)
        return best_type, confidence


# ------------------------------------------------------------ hand strength
# Copied from hybrid_cfr/player.py.
def hand_strength(cards, board):
    """
    Hand strength estimate
    """
    if not cards:
        return 0.5

    cards_str = [str(c) for c in cards]
    board_str = [str(c) for c in board]

    hand_value = evaluate_hand(cards_str, board_str)
    hand_type = hand_value[0]

    # Base strength from made hand
    if hand_type >= 8:  # Straight flush
        return 0.99
    elif hand_type >= 7:  # Quads
        return 0.98
    elif hand_type >= 6:  # Full house
        return 0.95
    elif hand_type >= 5:  # Flush
        high = hand_value[1] if len(hand_value) > 1 else 0
        return 0.85 + (high / 12) * 0.08
    elif hand_type >= 4:  # Straight
        return 0.82
    elif hand_type >= 3:  # Trips
        return 0.75
    elif hand_type >= 2:  # Two pair
        top_pair = hand_value[1] if len(hand_value) > 1 else 0
        return 0.60 + (top_pair / 12) * 0.12
    elif hand_type >= 1:  # One pair
        pair_rank = hand_value[1] if len(hand_value) > 1 else 0
        board_ranks = [RANK_ORDER.index(c[0]) for c in board_str] if board_str else []
        board_top = max(board_ranks) if board_ranks else 0
        # Top pair vs underpair
        if pair_rank >= board_top:
            return 0.45 + (pair_rank / 12) * 0.18
        else:
            return 0.30 + (pair_rank / 12) * 0.12
    else:  # High card
        high = hand_value[1] if len(hand_value) > 1 else 0
        return 0.15 + (high / 12) * 0.15


def has_draw(cards, board):
    """Check if we have flush or straight draw. Returns draw equity bonus."""
    if not board:
        return 0.0

    cards_str = [str(c) for c in cards]
    board_str = [str(c) for c in board]
    draw_info = get_draw_info(cards_str, board_str)

    equity = 0.0
    if 'C' in draw_info:  # Combo draw
        equity = 0.25
    elif 'N' in draw_info:  # Nut flush draw
        equity = 0.18
    elif 'D' in draw_info:  # Flush draw
        equity = 0.15
    elif 'O' in draw_info:  # OESD
        equity = 0.12
    elif 'G' in draw_info:  # Gutshot
        equity = 0.06

    return equity


def effective_strength(cards, board):
    """Combined made hand + draw equity."""
    made = hand_strength(cards, board)
    draw = has_draw(cards, board)
    # Cap at 0.95 to leave room for monsters
    return min(0.95, made + draw * (1 - made))


# --------------------------------------------------------- exploit routines
# Copied from hybrid_cfr/player.py.
def exploit_fish(legal, state, active, strength, pot, is_ip, spr):
    """Value bet relentlessly, size for max value, never bluff."""
    if strength >= 0.55 and RaiseAction in legal:
        mn, mx = state.raise_bounds()
        # Bet bigger against fish
        size_mult = 1.0 if spr > 5 else 1.5  # Bigger when shallow
        bet_size = int(pot * size_mult)
        return RaiseAction(max(mn, min(mx, state.pips[active] + bet_size)))

    if strength >= 0.35:
        return CheckAction() if CheckAction in legal else CallAction()

    # Never bluff fish
    return CheckAction() if CheckAction in legal else FoldAction()


def exploit_nit(legal, state, active, strength, pot, is_ip, spr):
    """Steal aggressively, fold to their aggression unless strong."""
    facing = state.pips[1 - active] > state.pips[active]

    # Nits only bet with strong hands
    if facing:
        if strength >= 0.75:
            return CallAction() if CallAction in legal else CheckAction()
        elif strength >= 0.55 and spr < 3:  # Shallow
            return CallAction() if CallAction in legal else CheckAction()
        return FoldAction() if FoldAction in legal else CheckAction()

    # When not facing a bet, steal aggressively
    if RaiseAction in legal:
        mn, mx = state.raise_bounds()
        # Small steals work against nits
        return RaiseAction(mn)

    return CheckAction() if CheckAction in legal else FoldAction()


def exploit_maniac(legal, state, active, strength, pot, is_ip, spr):
    """Call down wide, trap with monsters, let them bluff."""
    facing = state.pips[1 - active] > state.pips[active]

    if strength >= 0.70:
        return CallAction() if CallAction in legal else CheckAction()

    if strength >= 0.40:
        if facing:
            cost = state.pips[1 - active] - state.pips[active]
            pot_odds = cost / (pot + cost) if pot + cost > 0 else 0.5
            if strength >= pot_odds:
                return CallAction() if CallAction in legal else CheckAction()
        return CheckAction() if CheckAction in legal else CallAction()

    return CheckAction() if CheckAction in legal else FoldAction()


def exploit_lag(legal, state, active, strength, pot, street, is_ip, spr):
    """3-bet light preflop, call wider postflop, use position."""
    facing = state.pips[1 - active] > state.pips[active]

    if street == 0:
        # Preflop: 3-bet wider against LAG opens
        if strength >= 0.35 and RaiseAction in legal:
            mn, mx = state.raise_bounds()
            # 3-bet to punish their wide range
            return RaiseAction(max(mn, min(mx, state.pips[active] + int(pot * 1.2))))

    # Postflop: call wider since they bet too much
    if strength >= 0.40:
        return CallAction() if CallAction in legal else CheckAction()

    # If in position with a draw, can float
    if is_ip and has_draw([str(c) for c in state.hands[active]], [str(c) for c in state.board]) > 0.1:
        return CallAction() if CallAction in legal else CheckAction()

    return CheckAction() if CheckAction in legal else FoldAction()


def exploit_random_weak(legal, state, active, strength, pot, is_ip, spr):
    """

    OFFENSE:
    1. VALUE BET RELENTLESSLY
    2. NEVER BLUFF
    3. SIZE BIG FOR VALUE

    DEFENSE:
    1. Call wide
    2. Raise back with monsters for max value
    3. Only fold very weak hands to big bets
    """
    my_pip = state.pips[active]
    opp_pip = state.pips[1 - active]
    facing = opp_pip > my_pip
    cost = opp_pip - my_pip

    # =========== DEFENSE (when facing a bet) ===========
    if facing:
        total_pot = pot + cost
        pot_odds = cost / total_pot if total_pot > 0 else 0.5
        bet_ratio = cost / pot if pot > 0 else 1.0

        # RAISE BACK with monsters
        if strength >= 0.75 and RaiseAction in legal:
            mn, mx = state.raise_bounds()
            raise_size = int(pot * 2.0)
            return RaiseAction(max(mn, min(mx, my_pip + raise_size)))

        # Strong hands
        if strength >= 0.60:
            if RaiseAction in legal and spr > 2:
                mn, mx = state.raise_bounds()
                raise_size = int(pot * 1.5)
                return RaiseAction(max(mn, min(mx, my_pip + raise_size)))
            return CallAction() if CallAction in legal else CheckAction()

        # Good hands always call
        if strength >= 0.45:
            return CallAction() if CallAction in legal else CheckAction()

        # Medium hands, call unless huge bet
        if strength >= 0.32:
            if bet_ratio <= 1.5:  # Call up to 1.5x pot
                return CallAction() if CallAction in legal else CheckAction()
            # Even fold to huge bets sometimes, their bets are random
            if bet_ratio <= 2.5:
                return CallAction() if CallAction in legal else CheckAction()
            return FoldAction() if FoldAction in legal else CheckAction()

        # Marginal hands: call small-medium bets
        if strength >= 0.22:
            if bet_ratio <= 0.75:
                return CallAction() if CallAction in legal else CheckAction()
            # Pot odds check for larger bets
            if strength >= pot_odds:
                return CallAction() if CallAction in legal else CheckAction()
            return FoldAction() if FoldAction in legal else CheckAction()

        # Weak hands: call tiny bets, fold otherwise
        if strength >= 0.15 and bet_ratio <= 0.4:
            return CallAction() if CallAction in legal else CheckAction()

        return FoldAction() if FoldAction in legal else CheckAction()

    # =========== OFFENSE (when not facing a bet) ===========
    if RaiseAction in legal:
        mn, mx = state.raise_bounds()

        if strength >= 0.75:
            return RaiseAction(mx)  # Just shove

        # Strong hands
        if strength >= 0.55:
            bet_size = int(pot * 1.5)
            return RaiseAction(max(mn, min(mx, my_pip + bet_size)))

        # Good hands, pot-sized bet
        if strength >= 0.45:
            bet_size = int(pot * 1.0)
            return RaiseAction(max(mn, min(mx, my_pip + bet_size)))

        # Medium hands: 2/3 pot
        if strength >= 0.35:
            bet_size = int(pot * 0.7)
            return RaiseAction(max(mn, min(mx, my_pip + bet_size)))

        # Marginal hands: small bet
        if strength >= 0.28:
            bet_size = int(pot * 0.4)
            return RaiseAction(max(mn, min(mx, my_pip + bet_size)))

    # Very weak hands: just check
    return CheckAction() if CheckAction in legal else FoldAction()


def heuristic(legal, state, active, strength, pot, is_ip=True, spr=10):
    """Player._heuristic from hybrid_cfr/player.py: the preflop fallback."""
    my_pip = state.pips[active]
    opp_pip = state.pips[1 - active]
    cost = opp_pip - my_pip
    facing = cost > 0
    total_pot = pot + cost
    pot_odds = cost / total_pot if total_pot > 0 else 0.5
    bet_ratio = cost / pot if pot > 0 else 1.0

    # =========== DEFENSE ===========
    if facing:
        # Premium hands
        if strength >= 0.70 and RaiseAction in legal:
            mn, mx = state.raise_bounds()
            raise_size = int(pot * 1.5)
            return RaiseAction(max(mn, min(mx, my_pip + raise_size)))

        # Strong hands
        if strength >= 0.55:
            if RaiseAction in legal and bet_ratio <= 1.0:
                mn, mx = state.raise_bounds()
                return RaiseAction(max(mn, min(mx, my_pip + int(pot * 0.8))))
            return CallAction() if CallAction in legal else CheckAction()

        # Good hands
        if strength >= 0.45:
            if bet_ratio <= 1.5:
                return CallAction() if CallAction in legal else CheckAction()
            return FoldAction() if FoldAction in legal else CheckAction()

        # Medium hands
        if strength >= 0.35:
            if strength >= pot_odds and bet_ratio <= 1.0:
                return CallAction() if CallAction in legal else CheckAction()
            return FoldAction() if FoldAction in legal else CheckAction()

        # Marginal hands
        if strength >= 0.25:
            if bet_ratio <= 0.5 and strength >= pot_odds:
                return CallAction() if CallAction in legal else CheckAction()
            return FoldAction() if FoldAction in legal else CheckAction()

        # Weak hands
        return FoldAction() if FoldAction in legal else CheckAction()

    # =========== OFFENSE ===========
    # Strong hands, bet/raise BIG
    if strength >= 0.55:
        if RaiseAction in legal:
            mn, mx = state.raise_bounds()
            size_mult = 1.0 if is_ip else 0.75
            if spr < 3:
                size_mult *= 1.4
            return RaiseAction(max(mn, min(mx, my_pip + int(pot * size_mult))))
        return CheckAction()

    # Medium hands
    if strength >= 0.35:
        if RaiseAction in legal:
            mn, mx = state.raise_bounds()
            return RaiseAction(max(mn, min(mx, my_pip + int(pot * 0.6))))
        return CheckAction()

    # Weak hands with some showdown value
    if strength >= 0.25:
        if RaiseAction in legal and random.random() < 0.25:
            mn, mx = state.raise_bounds()
            return RaiseAction(max(mn, min(mx, my_pip + int(pot * 0.4))))
        return CheckAction()

    # Very weak hands
    return CheckAction() if CheckAction in legal else FoldAction()


# ------------------------------------------------------------------ adapter
class _Shim:
    """Gives the copied functions the heads-up round_state view they expect.

    Seat 0 is us; seat 1 stands for the biggest bet anyone has made this street.
    """

    def __init__(self, state):
        self._st = state
        self.pips = [state.players[state.me].bet, state.current_bet]
        self.board = list(state.board)
        self.hands = [list(state.hole), []]

    def raise_bounds(self):
        return self._st.min_raise_to, self._st.max_raise_to


def _legal(state):
    out = set()
    for name, action in (("fold", FoldAction), ("check", CheckAction),
                         ("call", CallAction), ("raise", RaiseAction)):
        if name in state.legal:
            out.add(action)
    return out


def _position_and_spr(state):
    """In position = last to act postflop among players still in. SPR = the
    smaller of our stack and the biggest live opponent stack, over the pot."""
    n = len(state.players)
    live = [p for p in state.players if not p.folded]
    last = max(live, key=lambda p: (p.seat - state.button - 1) % n)
    is_ip = last.seat == state.me
    opp = max((p.stack for p in live if p.seat != state.me), default=0)
    effective = min(state.my_stack, opp)
    pot = max(1, state.pot)
    return is_ip, effective / pot


_STREETS = {"preflop": 0, "flop": 3, "turn": 4, "river": 5, "river2": 6}


class HybridCFRPort(Bot):
    def __init__(self):
        self.classifiers = {}
        self.my_team = None

    def on_round_start(self, info):
        try:
            self.my_team = info.team_id
        except Exception:
            pass

    def on_hand_end(self, result):
        # Feed the classifier: R = bet or raise, C = call, K = check, F = fold.
        try:
            street, facing = None, False
            for rec in result.history:
                if rec["action"] in ("small_blind", "big_blind"):
                    continue
                if rec["street"] != street:
                    street, facing = rec["street"], rec["street"] == "preflop"
                code = {"raise": "R", "call": "C", "check": "K", "fold": "F"}.get(rec["action"])
                if code is None or rec["team_id"] == self.my_team:
                    if code == "R":
                        facing = True
                    continue
                c = self.classifiers.setdefault(rec["team_id"], OpponentClassifier())
                c.update(code, 0 if rec["street"] == "preflop" else 1, facing)
                if code == "R":
                    facing = True
        except Exception:
            pass

    def get_action(self, state):
        try:
            if self.my_team is None:
                self.my_team = state.players[state.me].team_id
            shim = _Shim(state)
            legal = _legal(state)
            strength = effective_strength(list(state.hole), list(state.board))
            is_ip, spr = _position_and_spr(state)
            pot = state.pot
            if state.street == "preflop":
                return heuristic(legal, shim, 0, strength, pot, is_ip, spr)
            if (state.parameters or {}).get("use_classifier", False):
                return self._by_type(state, legal, shim, strength, pot, is_ip, spr)
            return exploit_random_weak(legal, shim, 0, strength, pot, is_ip, spr)
        except Exception as exc:
            print("error:", repr(exc)[:200])
            return Check() if state.can_check else Fold()

    def _by_type(self, state, legal, shim, strength, pot, is_ip, spr):
        """Use the exploit for the most confidently classified opponent in the hand."""
        best = ("unknown", 0.0)
        for p in state.active_opponents:
            c = self.classifiers.get(p.team_id)
            if c:
                t, conf = c.classify()
                if conf > best[1]:
                    best = (t, conf)
        kind = best[0]
        if kind == "fish":
            return exploit_fish(legal, shim, 0, strength, pot, is_ip, spr)
        if kind == "nit":
            return exploit_nit(legal, shim, 0, strength, pot, is_ip, spr)
        if kind == "maniac":
            return exploit_maniac(legal, shim, 0, strength, pot, is_ip, spr)
        if kind == "lag":
            return exploit_lag(legal, shim, 0, strength, pot, _STREETS.get(state.street, 3),
                               is_ip, spr)
        return exploit_random_weak(legal, shim, 0, strength, pot, is_ip, spr)
