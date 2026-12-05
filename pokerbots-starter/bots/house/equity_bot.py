"""House bot: plays by Monte Carlo equity against the players still in the hand.

A reasonable but exploitable opponent: it never bluffs and sizes bets the
same way every time.
"""
from pokerbots import Bot, Call, Check, Fold, Raise
from pokerbots.helpers import equity, pot_odds


class EquityBot(Bot):
    def __init__(self):
        self.hands = 0

    def on_hand_start(self, state):
        self.hands += 1

    def get_action(self, state):
        opps = max(1, len(state.active_opponents))
        iters = 120 if state.rules["key"] in ("plo",) else 250
        eq = equity(state.hole, state.board, opps, state.variant, iterations=iters)
        need = pot_odds(state.to_call, state.pot)
        if state.can_raise and eq > 0.5 + 0.08 * (opps - 1):
            target = state.current_bet + int(state.pot * 0.75)
            return Raise(max(state.min_raise_to, min(target, state.max_raise_to)))
        if state.can_check:
            return Check()
        if eq >= need:
            return Call()
        return Fold()
