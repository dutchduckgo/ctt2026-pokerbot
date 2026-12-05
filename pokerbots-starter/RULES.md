# CQG PokerBots: rules and bot API

Your team writes one Python file containing a poker bot. The server runs it
against every other team's bot at six-handed tables for the whole round. You
win by finishing with the most chips.

## 1. The format

| | |
|---|---|
| Tables | up to 6 bots. All tables are reshuffled at random every 50 hands or 3 minutes, so you play the whole field. |
| Blinds | 50 / 100. No antes. |
| Buy-in | 10,000 chips (100 big blinds). |
| Rebuys | If you lose every chip you are automatically rebought for 10,000. You get **50 rebuys per play round**, plus the initial buy-in. If you bust again after using all 50 rebuys, you sit out for the rest of the round. Every rebuy counts against your P&L. |
| Score | **P&L = chips − total buy-ins.** The leaderboard is total P&L across all play rounds. |
| Decision time | **1 second of compute time per decision.** Official games reveal each action after 5–20 seconds while the round clock is running. The last hand can finish at a faster pace after time expires. A late, invalid or crashed answer is replaced by *check* if checking is free, otherwise *fold*. |

### Day 1 schedule

Three 22-minute No-Limit Hold'em tournaments. Each starts with a fresh
stack and rebuy allowance and allows one successful in-play bot upload.
The highest P&L wins each round. All three rounds count toward cumulative P&L.

## 2. Writing a bot

```python
from pokerbots import Bot, Fold, Check, Call, Raise, AllIn
from pokerbots.helpers import equity, pot_odds, hand_name

class MyBot(Bot):
    def __init__(self):
        self.notes = {}                       # persists all round

    def on_round_start(self, info): ...       # once per (re)start
    def on_hand_start(self, state): ...       # dealt into a hand
    def get_action(self, state):              # REQUIRED
        return Check() if state.can_check else Fold()
    def on_hand_end(self, result): ...        # every hand you played
```

Your file must define **exactly one** subclass of `Bot`, or name the one to run `MyBot`.

### Actions

| action | meaning |
|---|---|
| `Fold()` | Give up the hand. If checking is free, a fold is treated as a check. |
| `Check()` | Only when `state.to_call == 0`. |
| `Call()` | Match the current bet (or go all-in for less). |
| `Raise(to)` | Raise so your **total bet this street is `to`**. It must be between `state.min_raise_to` and `state.max_raise_to`; values outside are clamped. Opening bets use this too. |
| `AllIn()` | Raise the maximum allowed. |

Illegal actions never crash the game. They are corrected (for example, a check while facing a bet becomes a fold) and marked as *coerced* in the hand history and your stats.

### What `state` contains

| field | |
|---|---|
| `hole`, `board` | Cards as strings: `"As"`, `"Td"`, `"9h"`, `"2c"` (rank `23456789TJQKA`, suit `cdhs`). |
| `street` | `preflop`, `flop`, `turn`, `river` |
| `variant`, `rules` | Game identifier and rule dictionary |
| `me`, `button`, `position` | seat indexes; `position` 0 = button, 1 = small blind, … |
| `pot` | everything committed this hand, including the current street |
| `current_bet`, `to_call` | |
| `min_raise_to`, `max_raise_to`, `legal` | `legal` is a subset of `fold`, `check`, `call`, `raise` |
| `players` | per seat: `team_id`, `name`, `stack`, `bet` (this street), `committed` (this hand), `folded`, `all_in` |
| `history` | every action this hand: `street`, `seat`, `team_id`, `action`, `amount` |
| `small_blind`, `big_blind`, `hand_number`, `time_limit_ms` | |
| helpers | `state.can_check`, `state.can_raise`, `state.my_stack`, `state.opponents`, `state.active_opponents` |

`team_id`s are stable for the whole event, so you can model specific opponents across tables. `on_hand_end(result)` gives you the full action history, chip changes, and **the cards of every player who reached showdown**.

### Helpers (`pokerbots.helpers`)

* `equity(hole, board, n_opponents, variant, iterations=500)`: Monte Carlo win probability against random hands. On the server, 1,000 heads-up Hold'em iterations take roughly 10–30 ms.
* `hand_value(hole, board, variant)` / `hand_name(...)`: strength of your made hand.
* `pot_odds(to_call, pot)`: the equity you need to break even on a call.

## 3. The sandbox

Each bot runs in its own locked-down container for the whole round:

* Python 3.12 with the **standard library, numpy, and the `pokerbots` package** only. You cannot install anything else.
* **No network access.** No access to other bots, the engine's files, or other teams' data.
* **256 MB of memory** and half a CPU core. Exceeding the memory limit kills your bot.
* The filesystem is read-only except a 16 MB `/tmp`, which is cleared on restart.
* `print()` goes to **your bot log** on the team page. Only the last 64 KB is kept.
* Your bot stays running between hands, so anything stored on `self` persists. It is restarted if it crashes, or if it misses the time limit **three decisions in a row**. A restart loses its memory. Until it is back, your seat checks or folds automatically.
* Time spent in `on_hand_start` or `on_hand_end` delays your next reply, so keep those quick.

## 4. Uploading

1. Enter the organizer’s room code and choose a display name. Have one captain create the team, then join it from the list. You can also sign in with a personal code. Everyone on your team shares one bot and leaderboard entry.
2. Upload a single `.py` file of 200 KB or less.
3. The server checks the syntax, then runs a **smoke test**: hands against simple opponents, in the real sandbox.
4. Your bot goes live only if it starts within 10 seconds, answers at least 90% of decisions in time, and raises no more than 2 exceptions. A failed test **does not use up your update**.
5. A new version joins at your next hand. Your chips and P&L carry over.

Test locally first with the starter kit:

```bash
python local_match.py my_bot.py bots/house/equity_bot.py bots/house/aggro_bot.py --hands 500
```

## 5. Live strategy and data

Declare a top-level dictionary of up to 20 controls in your bot:

```python
LIVE_PARAMETERS = {
    "raise_equity": {"type": "number", "label": "Minimum equity to raise",
                     "min": 0.50, "max": 0.95, "default": 0.65},
    "use_reads": {"type": "boolean", "default": True},
    "preset": {"type": "choice", "options": ["tight", "wide"], "default": "tight"},
}
```

Numeric controls can use `number` or `integer`. In your bot, read settings from
`state.parameters`, with a fallback to your declared defaults for local matches.
During a play round, use **Live strategy** to apply a setting change at your
bot's next hand. Everyone on your team can make changes. Each uploaded version
starts with its own defaults, and tuning carries across rounds for that version.

Open **Round results and data** to download a summary CSV or a ZIP with hands,
actions, showdowns, settings history and a data dictionary. Use **Refresh** in
your recent hands to compare the latest results by bot version and revision.

## 6. Prediction market

Open **Prediction market** from your team dashboard. Each participant starts
with 1,000 play credits, separate from tournament chips. Each table number
offers a YES/NO market on whether its last completed hand of the round reaches
a contested pot of at least 20 big blinds. Uncalled wagers are excluded.
Table numbers persist across reseats.

Create or return a complete YES/NO pair for 100 credits. You can offer one
share for 1–99 credits or buy another participant's offer. Trading closes
two minutes before the round ends (earlier relative to short rehearsal rounds).
Winning shares pay 100 credits each, and losing shares pay zero. If the
table completes no hands, both sides pay 50 credits.

## 7. Fair play

One bot per team. Bots must make their own decisions. Teams can tune declared settings through the dashboard between hands. Any attempt to attack the sandbox, the server, or other teams' bots disqualifies the team. Organizers may disable a bot that harms the event.
