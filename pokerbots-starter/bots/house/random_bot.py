"""House bot: picks a random legal action. Useful as a baseline."""
import random

from pokerbots import Bot, Call, Check, Fold, Raise


class RandomBot(Bot):
    def get_action(self, state):
        choice = random.choice(state.legal)
        if choice == "raise":
            hi = min(state.max_raise_to, state.min_raise_to * 3)
            return Raise(random.randint(state.min_raise_to, max(state.min_raise_to, hi)))
        return {"fold": Fold(), "check": Check(), "call": Call()}[choice]
