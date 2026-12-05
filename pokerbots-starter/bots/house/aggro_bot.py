"""House bot: loose-aggressive. Raises a lot with any reasonable hand."""
import random

from pokerbots import Bot, Call, Check, Fold, Raise
from pokerbots.helpers import equity


class AggroBot(Bot):
    def get_action(self, state):
        opps = max(1, len(state.active_opponents))
        eq = equity(state.hole, state.board, opps, state.variant, iterations=100)
        if state.can_raise and (eq > 0.4 or random.random() < 0.15):
            target = state.current_bet + state.pot
            return Raise(max(state.min_raise_to, min(target, state.max_raise_to)))
        if state.can_check:
            return Check()
        if eq > 0.25 or state.to_call <= state.big_blind:
            return Call()
        return Fold()
