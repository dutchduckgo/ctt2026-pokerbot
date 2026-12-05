PokerBots team export

rounds.csv: one row per round. Rank is by P&L. Buy-ins include the initial
stack, and buyin_chips is their total cost. P&L is stack less buyin_chips.
VPIP and PFR counters use all hands as denominator. Aggression is raises
divided by calls (minimum denominator 1). WTSD is showdowns per hand, and
WSD is wins per showdown. by-variant totals are in variants.csv.

hands.csv: one row per completed hand. Join to actions.csv and showdowns.csv
on hand_id. Seats are zero-based and position_from_button increases in seat
order. Ending stack is before automatic rebuys. P&L is the hand's chip
delta. Cards are space-separated. Times are Unix seconds in UTC.

actions.csv: action_no is the one-based event order including blinds.
Amount is the engine's recorded amount (a raise is the street total).
Decision status and timing are limited to your own bot. Missing telemetry
on older hands and forced blinds is blank.

showdowns.csv: publicly shown cards by hand and seat.
settings.csv: join on version and revision. Revision 0 is the default.
first_hand_id is the first matching hand in this export.
